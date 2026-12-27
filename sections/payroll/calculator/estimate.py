"""One paycheck, and a year of them. Taxes are Payroll's own, and nothing is written to the database."""

import calendar
from copy import copy
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal

from psycopg import Connection

from sections.payroll.engine import leave
from sections.payroll.engine.federal import FILINGS, W4, ZERO, cents, find_year
from sections.payroll.engine.paycheck import CODES, PLAN_KINDS, Before, Enrollment, Line, Paycheck, kind_of
from sections.payroll.engine.people import load_employees, load_enrollments, load_taxes, person_of, rate_on, taxes_for, w4_of, works_on
from sections.payroll.engine.periods import Period, Settings, load_settings, period_of
from sections.payroll.engine.places import Figures, Month, Person
from sections.payroll.engine.runs import months_before, sums, totals_before, work_out_check

HOURLY = ("REG", "OT", "DT")
# Cash tips are left out: they never reach the paycheck.
EXTRA = ("BONUS", "COMM", "TIPS", "REIMB")


@dataclass(frozen=True)
class Hours:
    code: str
    hours: Decimal
    rate: Decimal


@dataclass(frozen=True)
class Case:
    """Everything that decides a paycheck."""

    pay_day: date
    per_year: int
    # A year's salary, or the hours of the pay period.
    salary: Decimal | None
    hours: list[Hours]
    # What comes once, such as a bonus: its code and the amount.
    extra: list[tuple[str, Decimal]]
    w4: W4
    person: Person
    enrollments: list[Enrollment]


@dataclass
class Estimate:
    check: Paycheck
    year: Paycheck
    # What the employee was paid earlier in the year, which this paycheck counts on from.
    earlier: Decimal = ZERO
    warnings: list[str] = field(default_factory=list)


def _regular_pay(case: Case) -> list[Line]:
    if case.salary is not None:
        return [Line("pay", "SAL", CODES["SAL"].name, cents(case.salary / case.per_year), rate=case.salary)] if case.salary else []
    lines = []
    for row in case.hours:
        # Timecards count minutes, and pay for each line is rounded once.
        minutes, rate = round(row.hours * 60), row.rate * CODES[row.code].times
        if amount := cents(rate * minutes / 60):
            lines.append(Line("pay", row.code, CODES[row.code].name, amount, minutes=minutes, rate=rate))
    return lines


def pay_days(year: int, per_year: int) -> list[date]:
    """Pay days spread over a year, for taxes that change during it or are due once a month."""
    if per_year in (52, 26):
        length = 364 // per_year
        return [date(year, 1, 1) + timedelta(days=length * (count + 1) - 1) for count in range(per_year)]
    ends = [date(year, month, calendar.monthrange(year, month)[1]) for month in range(1, 13)]
    return ends if per_year == 12 else [day for end in ends for day in (end.replace(day=15), end)]


def _whole_year(case: Case, figures: Figures, taxes: list, regular: list[Line], extra: list[Line]) -> Paycheck:
    """The same pay from January to December, so that taxes stop at their limits. Extra pay comes once."""
    total: dict[tuple[str, str], Line] = {}
    before: dict[tuple[str, str], tuple[Decimal, Decimal]] = {}
    days, month = pay_days(case.pay_day.year, case.per_year), Month()
    once = min(range(len(days)), key=lambda index: abs(days[index] - case.pay_day))
    for index, day in enumerate(days):
        if index and day.month != days[index - 1].month:
            month = Month()
        then = copy(figures)
        then.day = day
        pay = regular + (extra if index == once else [])
        if not pay:
            continue
        check = work_out_check(then, case.per_year, case.w4, case.person, pay, case.enrollments, taxes, before, month)
        for line in check.lines:
            key = line.part, line.code
            base, amount = before.get(key, (ZERO, ZERO))
            before[key] = base + (line.base or ZERO), amount + line.amount
            total[key] = Line(line.part, line.code, line.name, before[key][1], before[key][0] or None)
            month.codes.add(line.code)
            if line.part == "pay" and kind_of(line.code).taxed:
                month.wages += line.amount
    return Paycheck(list(total.values()))


def work_out(db: Connection, case: Case, employee_id: int | None = None) -> Estimate:
    """With an employee, limits count on from what they were paid earlier in the year, as in a pay run."""
    find_year(case.pay_day.year)
    regular = _regular_pay(case)
    extra = [Line("pay", code, CODES[code].name, amount) for code, amount in case.extra if amount]
    if not regular and not extra:
        return Estimate(Paycheck(), Paycheck())
    before: Before = {}
    month = Month()
    if employee_id:
        before = totals_before(db, case.pay_day.year, paid_before=case.pay_day).get(employee_id, {})
        month = months_before(db, case.pay_day, only_earlier=True).get(employee_id, month)
    headcount = sum(works_on(employee, case.pay_day) for employee in load_employees(db).values())
    figures = Figures(db, case.pay_day, headcount)
    taxes = taxes_for(load_taxes(db), case.person.state, case.pay_day.year)
    check = work_out_check(
        figures, case.per_year, case.w4, case.person, regular + extra, case.enrollments, taxes, before, month
    )  # fmt: skip
    year = _whole_year(case, figures, taxes, regular, extra)
    earlier = sum((amount for (part, _), (_, amount) in before.items() if part == "pay"), ZERO)
    return Estimate(check, year, earlier, check.warnings)


def shown(estimate: Estimate) -> dict:
    """Each line of the paycheck next to the year's. A line can be in only one of them, such as a tax past its limit."""
    check, year = estimate.check, estimate.year
    of_year = {(line.part, line.code): line.amount for line in year.lines}
    rows, seen = [], set()
    now = {(line.part, line.code) for line in check.lines}
    only_later = [replace(line, amount=ZERO) for line in year.lines if (line.part, line.code) not in now]
    for line in check.lines + only_later:
        key = line.part, line.code
        rows.append({
            "part": line.part, "code": line.code, "name": line.name, "amount": line.amount,
            # A kind of pay with several rates has one total for the year.
            "year": None if key in seen else of_year.get(key, ZERO),
            "minutes": line.minutes, "rate": line.rate,
        })  # fmt: skip
        seen.add(key)
    return {
        "check": sums(check), "year": sums(year), "lines": rows, "earlier": estimate.earlier,
        "problems": check.problems, "notes": check.notes, "warnings": estimate.warnings,
    }  # fmt: skip


# What the form starts with


def basics(db: Connection) -> dict:
    settings, today = load_settings(db), date.today()
    names = leave.pay_names(db)
    return {
        "today": today, "pay_day": _next_pay_day(settings, today).pay_day, "frequency": settings.frequency, "filings": FILINGS,
        "hourly": {code: names[code] for code in HOURLY}, "extra": {code: names[code] for code in EXTRA},
        "plan_kinds": {kind: name for kind, (name, *_) in PLAN_KINDS.items()},
    }  # fmt: skip


def _next_pay_day(settings: Settings, today: date) -> Period:
    """The pay period that is paid next."""
    period = period_of(settings, today)
    while (earlier := period_of(settings, period.first - timedelta(days=1))).pay_day >= today:
        period = earlier
    return period


def of_employee(db: Connection, employee: dict) -> dict:
    """Someone's pay, tax forms and benefits as they are on their next pay day, to start from."""
    settings = load_settings(db)
    period = _next_pay_day(settings, date.today())
    rate = rate_on(employee, period.last)
    weekly = db.execute("SELECT weekly_hours FROM hr_people WHERE employee_id = %s", (employee["id"],)).fetchone()["weekly_hours"]
    usual = min(weekly, settings.weekly_overtime)
    hours = [("REG", usual)] + ([("OT", weekly - usual)] if weekly > usual else [])
    w4, person = w4_of(employee), person_of(employee, period.pay_day)
    return {
        "employee": {"id": employee["id"], "name": employee["name"]},
        "pay_day": period.pay_day, "frequency": settings.frequency, "kind": rate.kind,
        "salary": rate.rate if rate.kind == "salary" else None,
        "hours": [] if rate.kind == "salary" else [
            {"code": code, "hours": round(each * 52 / settings.per_year, 2), "rate": rate.rate} for code, each in hours
        ],
        "w4": vars(w4),
        "state": {
            "state": person.state, "state_allowances": person.allowances, "state_extra": person.extra,
            "state_percent": person.percent, "state_exempt": person.exempt,
            "places": [{"place": place, "resident": resident} for place, resident in person.places],
        },
        "benefits": [vars(item) for item in load_enrollments(db, period.pay_day, settings.per_year).get(employee["id"], [])],
    }  # fmt: skip
