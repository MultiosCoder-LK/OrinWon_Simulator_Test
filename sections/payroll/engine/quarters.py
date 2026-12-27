"""Quarterly returns from finished pay runs: Form 941, and each state's wages, withholding and unemployment.

Wages and taxes count in the quarter of the pay day. Nothing is sent from here. Someone files
the forms and figures, and can note when they did, so that a later change shows.
"""

import calendar
import json
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from psycopg import Connection

from orinwon.pages import InputError

from . import numbers, places, posting, runs
from .federal import cents, find_year
from .paycheck import CAFETERIA, adds_hours, kind_of
from .people import STATES, load_employees
from .places import built_in, state_name
from .w2 import Sums, employer

ZERO = Decimal(0)
FEDERAL = ("fit", "ss", "medicare")
NEXT_DAY = Decimal(100_000)
LOOKBACK = Decimal(50_000)
SMALL = Decimal(2500)
LINES = ("2", "3", "5a.1", "5a.2", "5b.1", "5b.2", "5c.1", "5c.2", "5d.1", "5d.2", "5e", "6", "7", "9", "10", "12")


@dataclass(frozen=True, order=True)
class Quarter:
    year: int
    number: int

    @property
    def first(self) -> date:
        return date(self.year, 3 * self.number - 2, 1)

    @property
    def last(self) -> date:
        return date(self.year, 3 * self.number, calendar.monthrange(self.year, 3 * self.number)[1])

    @property
    def months(self) -> list[int]:
        return [3 * self.number - 2, 3 * self.number - 1, 3 * self.number]

    @property
    def name(self) -> str:
        return f"{date(self.year, self.months[0], 1):%B} to {self.last:%B %Y}"

    def before(self, count: int = 1) -> "Quarter":
        place = self.year * 4 + self.number - 1 - count
        return Quarter(place // 4, place % 4 + 1)

    @classmethod
    def of(cls, day: date) -> "Quarter":
        return cls(day.year, (day.month - 1) // 3 + 1)


def _workday(day: date) -> date:
    # No federal holiday is on the 25th, 30th or last day of the months that returns are due in, or on the 10th of the next.
    return day + timedelta(days=(7 - day.weekday()) if day.weekday() >= 5 else 0)


def due(quarter: Quarter, day: int | None = None, fixed: bool = False) -> date:
    """The last day of the next month, or an earlier day of it."""
    start = quarter.last + timedelta(days=1)
    found = start.replace(day=day or calendar.monthrange(start.year, start.month)[1])
    return found if fixed else _workday(found)


def due_if_deposited(quarter: Quarter) -> date:
    """Form 941 has ten more days when every deposit was made in full and on time."""
    return _workday((quarter.last + timedelta(days=40)).replace(day=10))


@dataclass
class Check:
    """One paycheck, with what the returns ask about it."""

    employee_id: int
    run_id: int
    kind: str
    first: date
    last: date
    pay_day: date
    state: str = ""
    lines: list[dict] = field(default_factory=list)

    def sum(self, what: str, part: str, *codes: str) -> Decimal:
        return sum((line[what] or ZERO for line in self.lines if line["part"] == part and line["code"] in codes), ZERO)

    @property
    def gross(self) -> Decimal:
        return sum((line["amount"] for line in self.lines if line["part"] == "pay" and kind_of(line["code"]).taxed), ZERO)

    @property
    def unemployment_wages(self) -> Decimal:
        """Before any limit, and after what health plans take off before tax."""
        return self.sum("base", "tax", "medicare")

    @property
    def minutes(self) -> int:
        # Unpaid leave is on the paycheck too, but nobody reports it.
        return sum(line["minutes"] or 0 for line in self.lines if line["part"] == "pay" and line["amount"] and adds_hours(line["code"]))

    @property
    def federal(self) -> Decimal:
        """What it adds to the taxes of Form 941."""
        return self.sum("amount", "tax", "fit", "ss", "medicare", "medicare_extra") + self.sum(
            "amount", "employer_tax", "ss", "medicare"
        )


def _checks(db: Connection, first: date, last: date) -> list[Check]:
    found: dict[int, Check] = {}
    now = {id: employee["state"] for id, employee in load_employees(db).items()}
    for row in db.execute(
        """
        SELECT pay_check_lines.*, employee_id, run_id, pay_runs.kind AS run_kind, first, last, pay_day,
               pay_plans.kind, on_w2, pay_taxes.name AS tax_name, pay_taxes.state AS tax_state, pay_taxes.base AS tax_base
        FROM pay_check_lines
        JOIN pay_checks ON pay_checks.id = check_id
        JOIN pay_runs ON pay_runs.id = run_id
        LEFT JOIN pay_plans ON code = 'plan:' || pay_plans.id
        LEFT JOIN pay_taxes ON code = 'tax:' || pay_taxes.id
        WHERE status = 'final' AND pay_day BETWEEN %s AND %s ORDER BY pay_day, pay_check_lines.id
        """,
        (first, last),
    ):
        check = found.setdefault(
            row["check_id"],
            Check(row["employee_id"], row["run_id"], row["run_kind"], row["first"], row["last"], row["pay_day"]),
        )
        check.lines.append(row)
        if row["code"].startswith("state:"):
            check.state = row["code"].split(":")[1].upper()
    for check in found.values():
        # A state without an income tax leaves no trace on a paycheck once its limits are reached.
        same = (other.state for other in found.values() if other.employee_id == check.employee_id and other.state)
        check.state = check.state or next(same, "") or now[check.employee_id]
    return list(found.values())


def _on_the_12th(checks: list[Check], year: int, month: int) -> set[int]:
    """Who was paid for the pay period that has the 12th of a month in it."""
    day = date(year, month, 12)
    return {check.employee_id for check in checks if check.kind == "regular" and check.first <= day <= check.last and check.gross > 0}


# Form 941


def _lines_941(db: Connection, quarter: Quarter, checks: list[Check] | None = None) -> tuple[dict[str, Decimal], dict[date, Decimal]]:
    """The amount of each line, 5a in two columns, and the taxes of each pay day."""
    checks = _checks(db, quarter.first, quarter.last) if checks is None else checks
    if not checks:
        return dict.fromkeys(LINES, ZERO), {}
    year, sums = find_year(quarter.year), Sums()
    days: dict[date, Decimal] = {}
    for check in checks:
        sums.add_check(check.lines)
        days[check.pay_day] = days.get(check.pay_day, ZERO) + check.federal

    def base(code: str) -> Decimal:
        return sums.base.get(("tax", code), ZERO)

    wages = {"5a": base("ss") - sums.social_security_tips, "5b": sums.social_security_tips, "5c": base("medicare"), "5d": base("medicare_extra")}
    rates = {"5a": 2 * year.social_security, "5b": 2 * year.social_security, "5c": 2 * year.medicare, "5d": year.extra_medicare}
    tax = {line: cents(wages[line] * rates[line]) for line in wages}
    # Half of 5a to 5c, and all of 5d, comes from employees. What was withheld differs by fractions of cents.
    from_employees = cents((tax["5a"] + tax["5b"] + tax["5c"]) / 2) + tax["5d"]
    uncollected = sums.uncollected("ss") + sums.uncollected("medicare")
    withheld = sums.tax("ss", "medicare", "medicare_extra")
    found = {"2": base("fit"), "3": sums.tax("fit")}
    for line in wages:
        found |= {f"{line}.1": wages[line], f"{line}.2": tax[line]}
    found["5e"] = sum(tax.values(), ZERO)
    found["6"] = found["3"] + found["5e"]
    found["7"] = withheld + uncollected - from_employees
    found["9"] = -uncollected
    found["10"] = found["12"] = found["6"] + found["7"] + found["9"]
    if days:
        # The employer's half was rounded on every paycheck too. The liabilities have to add up to line 12.
        days[max(days)] += found["12"] - sum(days.values(), ZERO)
    return found, days


def _federal_accounts(db: Connection) -> tuple[set[int], bool]:
    """The ledger accounts of the taxes on Form 941, and whether nothing else goes there."""
    rows = db.execute("SELECT key, account_id FROM pay_accounts WHERE split_part(key, ':', 1) IN ('taxpay', 'deduct', 'contrib')").fetchall()
    own = {row["account_id"] for row in rows if row["key"] in {f"taxpay:{code}" for code in FEDERAL}}
    return own, not any(row["account_id"] in own and row["key"].removeprefix("taxpay:") not in FEDERAL for row in rows)


def _deposited(db: Connection, quarter: Quarter, tax: Decimal) -> Decimal | None:
    """Payments that the ledger has, counted against the oldest quarter first. None if they can't be told apart."""
    accounts, alone = _federal_accounts(db)
    if not alone:
        return None
    paid = db.execute(
        """
        SELECT coalesce(sum(amount), 0) AS paid FROM ledger_lines JOIN ledger_transactions ON ledger_transactions.id = transaction_id
        WHERE NOT voided AND source = '' AND account_id = ANY(%s)
        """,
        (list(accounts),),
    ).fetchone()["paid"]
    others = db.execute(
        "SELECT DISTINCT date_trunc('quarter', pay_day)::date AS first FROM pay_runs WHERE status = 'final' ORDER BY first"
    ).fetchall()
    others = [Quarter.of(row["first"]) for row in others]
    before = sum((_lines_941(db, other)[0]["12"] for other in others if other < quarter), ZERO)
    left = max(paid - before, ZERO)
    return left if not any(other > quarter for other in others) else min(left, tax)


def _schedule(db: Connection, quarter: Quarter) -> dict:
    """How often taxes have to be deposited in the quarter, and why."""
    chosen = db.execute("SELECT deposits FROM pay_employer").fetchone()["deposits"]
    # July of the year before last to June of last year
    start = Quarter(quarter.year - 2, 3)
    lookback = sum((_lines_941(db, Quarter(start.year + (n + 2) // 4, (n + 2) % 4 + 1))[0]["12"] for n in range(4)), ZERO)
    reached = None
    months: dict[tuple[int, int], Decimal] = {}
    for check in _checks(db, date(quarter.year - 1, 1, 1), quarter.last):
        month = check.pay_day.year, check.pay_day.month
        months[month] = months.get(month, ZERO) + check.federal
        if months[month] >= NEXT_DAY and not reached:
            reached = check.pay_day
    kind = "semiweekly" if reached else chosen or ("semiweekly" if lookback > LOOKBACK else "monthly")
    return {"kind": kind, "chosen": chosen, "lookback": lookback, "from": start.first, "to": date(quarter.year - 1, 6, 30), "reached": reached}


def _bridge(checks: list[Check], lines: dict[str, Decimal]) -> list[dict]:
    """From the gross pay of the runs to the wages on the return."""
    gross = sum((line["amount"] for check in checks for line in check.lines if line["part"] == "pay"), ZERO)
    untaxed = gross - sum((check.gross for check in checks), ZERO)

    def plans(*kinds: str) -> Decimal:
        return sum((x["amount"] for check in checks for x in check.lines if x["part"] == "deduction" and x["kind"] in kinds), ZERO)

    health, retirement = plans(*CAFETERIA), plans("401k")
    return [
        {"name": "Gross pay of the pay runs", "amount": gross},
        {"name": "Expenses paid back", "amount": -untaxed},
        {"name": "Health plans, FSAs and HSAs before tax", "amount": -health},
        {"name": "Medicare wages and tips, line 5c", "amount": lines["5c.1"], "total": True, "matches": gross - untaxed - health == lines["5c.1"]},
        {"name": "401(k) before tax", "amount": -retirement},
        {"name": "Wages, tips and other pay, line 2", "amount": lines["2"], "total": True, "matches": lines["5c.1"] - retirement == lines["2"]},
    ]


def _ledger(db: Connection, checks: list[Check], wanted) -> list[dict]:
    """The taxes of the runs next to what their journal entries posted, by account."""
    run_ids = sorted({check.run_id for check in checks})
    known = {row["key"]: row["account_id"] for row in db.execute("SELECT * FROM pay_accounts")}
    accounts = {known[key] for key in known if key.startswith("taxpay:") and wanted(key.removeprefix("taxpay:"))}
    expected: dict[int, Decimal] = {}
    for id in run_ids:
        for key, amount in runs.entry(db, runs.saved_checks(db, id)).items():
            if known.get(key) in accounts:
                expected[known[key]] = expected.get(known[key], ZERO) - amount
    rows = db.execute(
        """
        SELECT ledger_accounts.id, number, name, coalesce((
            SELECT -sum(amount) FROM ledger_lines JOIN ledger_transactions ON ledger_transactions.id = transaction_id
            JOIN pay_runs ON pay_runs.transaction_id = ledger_transactions.id
            WHERE account_id = ledger_accounts.id AND NOT voided AND pay_runs.id = ANY(%s)
        ), 0) AS posted
        FROM ledger_accounts WHERE id = ANY(%s) ORDER BY number
        """,
        (run_ids, list(accounts)),
    ).fetchall()
    return [
        {"id": row["id"], "name": f"{row['number']} {row['name']}", "runs": expected.get(row["id"], ZERO), "ledger": row["posted"]}
        for row in rows if row["posted"] or expected.get(row["id"])
    ]  # fmt: skip


def _common_problems(db: Connection, quarter: Quarter, today: date) -> list[str]:
    problems = []
    if today <= quarter.last:
        problems.append(f"The quarter ends on {quarter.last:%B %-d, %Y}, so more pay can still come.")
    for run in db.execute(
        "SELECT number, pay_day FROM pay_runs WHERE status = 'draft' AND pay_day BETWEEN %s AND %s ORDER BY number",
        (quarter.first, quarter.last),
    ):
        problems.append(f"PR{run['number']} with pay day {run['pay_day']:%B %-d} isn't finished, so it isn't in these figures.")
    return problems


def split_address(typed: str) -> dict[str, str] | None:
    """Street, city, state and ZIP code of an address in two lines or with commas."""
    parts = [part.strip() for part in re.split(r"[\n,]+", typed) if part.strip()]
    if len(parts) < 2:
        return None
    end = re.fullmatch(r"(?:(.+?)\s+)?([A-Za-z]{2})\s+(\d{5}(?:-\d{4})?)", parts[-1])
    if not end or end[2].upper() not in STATES:
        return None
    street = parts[:-1]
    city = end[1] or (street.pop() if len(street) > 1 else "")
    return {"street": ", ".join(street), "city": city, "state": end[2].upper(), "zip": end[3]} if city else None


def form_941(db: Connection, quarter: Quarter, today: date) -> dict:
    checks = _checks(db, quarter.first, quarter.last)
    lines, days = _lines_941(db, quarter, checks)
    company, schedule = employer(db), _schedule(db, quarter)
    count = len(_on_the_12th(checks, quarter.year, quarter.months[2]))
    deposited = _deposited(db, quarter, lines["12"])
    before = _lines_941(db, quarter.before())[0]["12"]
    small = not schedule["reached"] and (lines["12"] < SMALL or 0 < before < SMALL and lines["12"] < NEXT_DAY)
    problems = _common_problems(db, quarter, today)
    if not company["ein"]:
        problems.append("The employer identification number is missing. Enter it under Employer details.")
    if not split_address(company["address"]):
        problems.append("Enter the employer's address as a street, and then the city, state and ZIP code on a line of their own.")
    if checks and not count:
        problems.append(f"No finished run pays the period with {date(quarter.year, quarter.months[2], 12):%B %-d} in it, so line 1 is 0.")
    if deposited is None:
        problems.append("Other taxes share a ledger account with the federal ones, so deposits can't be told apart. Enter line 13 yourself.")
    if quarter.year != 2026:
        problems.append(f"The lines are those of the 2026 form. Check them against the form of {quarter.year} before you copy them.")
    if lines["9"]:
        problems.append("Line 9 has Social Security and Medicare on tips that employees' pay didn't cover, or that was withheld later.")
    months = {month: sum((tax for day, tax in days.items() if day.month == month), ZERO) for month in quarter.months}
    return {
        "form": "941",
        "title": "Form 941",
        "for": "Employer's quarterly federal tax return",
        "lines": {"1": count} | lines,
        "deposited": deposited,
        "balance": None if deposited is None else lines["12"] - deposited,
        "small": small,
        "schedule": schedule,
        "months": [{"month": month, "tax": tax} for month, tax in months.items()],
        "days": [{"day": day, "tax": tax} for day, tax in sorted(days.items())],
        "futa": sum((check.sum("amount", "employer_tax", "futa") for check in checks), ZERO),
        "bridge": _bridge(checks, lines),
        "ledger": _ledger(db, checks, lambda code: code in FEDERAL),
        "posted_difference": lines["12"] - sum((check.federal for check in checks), ZERO),
        "due": due(quarter),
        "due_if_deposited": due_if_deposited(quarter),
        "problems": problems,
        "has_pdf": quarter.year == 2026,
        "total": lines["12"],
    }


# States


def _state_figures(db: Connection, quarter: Quarter) -> dict[str, list[Check]]:
    found: dict[str, list[Check]] = {}
    for check in _checks(db, date(quarter.year, 1, 1), quarter.last):
        if check.state:
            found.setdefault(check.state, []).append(check)
    return {state: all for state, all in sorted(found.items()) if any(check.pay_day >= quarter.first for check in all)}


def form_state(db: Connection, quarter: Quarter, state: str, today: date, year_to_date: list[Check]) -> dict:
    employees, company = load_employees(db), employer(db)
    figures = places.Figures(db, quarter.last)
    code, name = state.lower(), state_name(state.lower())
    rates, base_year = figures.find(code, "unemployment")
    percent, rate_year = figures.employer_rate(code)
    cap = rates["base"] if rates else None
    checks = [check for check in year_to_date if check.pay_day >= quarter.first]
    rows = []
    for id in sorted({check.employee_id for check in checks}, key=lambda id: employees[id]["name"]):
        own = [check for check in checks if check.employee_id == id]
        earlier = sum((x.unemployment_wages for x in year_to_date if x.employee_id == id and x.pay_day < quarter.first), ZERO)
        wages = sum((check.unemployment_wages for check in own), ZERO)
        taxable = wages if cap is None else min(wages, max(cap - earlier, ZERO))
        rows.append({
            "employee_id": id, "name": employees[id]["name"], "number": employees[id]["number"],
            "ssn": numbers.masked(employees[id]["ssn_last4"]),
            "hours": (Decimal(sum(check.minutes for check in own)) / 60).quantize(Decimal("0.01")),
            "gross": sum((check.gross for check in own), ZERO),
            "wages": wages, "excess": wages - taxable, "taxable": taxable,
            "income_wages": sum((check.sum("base", "tax", f"state:{code}:income") for check in own), ZERO),
            "income_tax": sum((check.sum("amount", "tax", f"state:{code}:income") for check in own), ZERO),
        })  # fmt: skip
    totals = {key: sum((row[key] for row in rows), ZERO) for key in ("hours", "gross", "wages", "excess", "taxable", "income_wages", "income_tax")}
    unemployment = None if percent is None or cap is None else cents(totals["taxable"] * percent / 100)
    in_runs = sum((check.sum("amount", "employer_tax", f"state:{code}:unemployment") for check in checks), ZERO)
    others: dict[str, dict] = {}
    for check in checks:
        for line in check.lines:
            kind, _, rest = line["code"].partition(":")
            if line["part"] not in ("tax", "employer_tax") or line["code"] in (f"state:{code}:income", f"state:{code}:unemployment"):
                continue
            if kind == "local" and built_in("local")[rest]["state"].upper() != state or kind not in ("state", "local", "tax"):
                continue
            row = others.setdefault(line["code"], {"name": line["name"], "wages": ZERO, "employee": ZERO, "employer": ZERO, "_own": ZERO})
            row["employee" if line["part"] == "tax" else "employer"] += line["amount"]
            row["wages" if line["part"] == "tax" else "_own"] += line["base"] or ZERO
    for row in others.values():
        own = row.pop("_own")
        row["wages"] = row["wages"] or own
    months = [
        {"month": month, "people": len(_on_the_12th(checks, quarter.year, month)),
         "income_tax": sum((c.sum("amount", "tax", f"state:{code}:income") for c in checks if c.pay_day.month == month), ZERO)}
        for month in quarter.months
    ]  # fmt: skip
    about = built_in("filings").get(code)
    day = int(about["day"]) if about and "day" in about else None
    problems = _common_problems(db, quarter, today)
    if not company["states"].get(state):
        problems.append(f"Your {name} employer number is missing. Enter it under Employer details.")
    if cap is None:
        problems.append(f"There is no unemployment wage base of {name} for {quarter.year}, so all wages count as taxable.")
    elif base_year != quarter.year:
        problems.append(f"The unemployment wage base of {name} is the one of {base_year}. Check the one of {quarter.year} under Taxes.")
    if percent is None:
        problems.append(f"Enter the unemployment rate that {name} gave you under Taxes, to work out the tax.")
    elif rate_year != quarter.year:
        problems.append(f"Your {name} unemployment rate is the one of {rate_year}. Enter the one of {quarter.year} under Taxes.")
    if unemployment is not None and abs(unemployment - in_runs) > Decimal("0.01") * max(len(checks), 1):
        problems.append(
            f"The pay runs posted ${in_runs:,.2f} of unemployment tax, but these wages and your rate make ${unemployment:,.2f}. "
            "The rate was probably entered or changed after the runs were finished. Post the difference as a journal entry."
        )
    if names := numbers.without_full(db, [row["employee_id"] for row in rows]):
        problems.append(f"States ask for full Social Security numbers. Only the last four digits, or none, are on file for {', '.join(names)}.")
    return {
        "form": state,
        "title": name,
        "for": about["report"] if about else "Quarterly wages, withholding and unemployment",
        "about": {
            "report": about["report"], "file": about["file"], "note": about.get("note", ""), "source": about["source"],
            "with_withholding": bool(about.get("with_withholding")),
        } if about else None,
        "number": company["states"].get(state, ""),
        "rows": rows,
        "totals": totals,
        "cap": cap,
        "rate": percent,
        "unemployment": unemployment,
        "others": sorted(others.values(), key=lambda row: row["name"]),
        "months": months,
        "has_income_tax": not built_in("law").get(code, {}).get("none"),
        "ledger": _ledger(db, checks, lambda key: key.startswith(f"state:{code}:")
                          or key.startswith("local:") and built_in("local")[key[6:]]["state"].upper() == state),
        "due": due(quarter, day, bool(about and about.get("fixed"))),
        "problems": problems,
        "total": totals["income_tax"] + (unemployment or ZERO) + sum((row["employee"] + row["employer"] for row in others.values()), ZERO),
    }  # fmt: skip


# All of a quarter


def quarters(db: Connection, today: date) -> list[Quarter]:
    """Those with finished pay, and the last two, newest first."""
    rows = db.execute("SELECT DISTINCT date_trunc('quarter', pay_day)::date AS first FROM pay_runs WHERE status = 'final'").fetchall()
    now = Quarter.of(today)
    return sorted({now, now.before(), *(Quarter.of(row["first"]) for row in rows)}, reverse=True)


def newest(db: Connection, today: date) -> Quarter:
    """The last quarter that has ended and isn't filed, if it has pay. Else the current one."""
    now = Quarter.of(today)
    ended = [one for one in quarters(db, today) if one < now and _checks(db, one.first, one.last)]
    if ended:
        filed = db.execute(
            "SELECT 1 FROM pay_filings WHERE year = %s AND quarter = %s AND form = '941' AND NOT withdrawn",
            (ended[0].year, ended[0].number),
        ).fetchone()
        if not filed:
            return ended[0]
    return now


def read(year: int, number: int) -> Quarter:
    find_year(year)
    if number not in range(1, 5):
        raise InputError("Choose a quarter from 1 to 4.")
    return Quarter(year, number)


def _snapshot(form: dict) -> dict:
    """What a return says, without what can change after it was filed for other reasons."""
    names = ("lines", "days") if form["form"] == "941" else ("rows", "totals", "unemployment", "others", "months")
    found = {name: form[name] for name in names}
    if "rows" in found:
        found["rows"] = [{name: value for name, value in row.items() if name != "ssn"} for row in found["rows"]]
    return json.loads(json.dumps(found, default=str))


def _filed(db: Connection, quarter: Quarter, form: dict) -> dict:
    row = db.execute(
        "SELECT * FROM pay_filings WHERE year = %s AND quarter = %s AND form = %s AND NOT withdrawn ORDER BY id DESC LIMIT 1",
        (quarter.year, quarter.number, form["form"]),
    ).fetchone()
    filed = row and {"day": row["filed"], "reference": row["reference"], "changed": row["figures"] != _snapshot(form)}
    return form | {"filed": filed}


def forms(db: Connection, quarter: Quarter, today: date) -> list[dict]:
    found = [form_941(db, quarter, today)] if _checks(db, quarter.first, quarter.last) else []
    if found:
        found += [form_state(db, quarter, state, today, checks) for state, checks in _state_figures(db, quarter).items()]
    return [_filed(db, quarter, form) for form in found]


def find(db: Connection, quarter: Quarter, form: str, today: date) -> dict | None:
    if form == "941":
        found = form_941(db, quarter, today) if _checks(db, quarter.first, quarter.last) else None
    else:
        checks = _state_figures(db, quarter).get(form)
        found = checks and form_state(db, quarter, form, today, checks)
    if not found:
        return None
    return _filed(db, quarter, found) | {
        "year": quarter.year, "quarter": quarter.number, "name": quarter.name, "employer": employer(db),
    }  # fmt: skip


def overview(db: Connection, quarter: Quarter, today: date) -> dict:
    return {
        "year": quarter.year,
        "quarter": quarter.number,
        "name": quarter.name,
        "quarters": [{"year": one.year, "quarter": one.number, "name": one.name} for one in quarters(db, today)],
        "forms": [
            {name: form[name] for name in ("form", "title", "for", "due", "total", "filed", "problems")}
            | {"confirmed": form["form"] == "941" or form["about"] is not None}
            for form in forms(db, quarter, today)
        ],
        "waiting": _common_problems(db, quarter, today),
        "schedule": _schedule(db, quarter),
        "without_state": [
            employee["name"] for employee in load_employees(db).values()
            if any(not check.state and check.employee_id == employee["id"] for check in _checks(db, quarter.first, quarter.last))
        ],
    }  # fmt: skip


def mark_filed(db: Connection, user_id: int, quarter: Quarter, form: str, day: date, reference: str, today: date) -> None:
    found = find(db, quarter, form, today)
    if not found:
        raise InputError("There is no such return for that quarter.")
    if today <= quarter.last:
        raise InputError(f"The quarter ends on {quarter.last:%B %-d, %Y}. File the return after that.")
    if not quarter.last < day <= today:
        raise InputError("Enter the day that it was filed, after the end of the quarter and not after today.")
    db.execute(
        "INSERT INTO pay_filings (year, quarter, form, filed, reference, figures, user_id) VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (quarter.year, quarter.number, form, day, " ".join(reference.split()), json.dumps(_snapshot(found)), user_id),
    )


def withdraw(db: Connection, quarter: Quarter, form: str) -> None:
    db.execute(
        "UPDATE pay_filings SET withdrawn = true WHERE year = %s AND quarter = %s AND form = %s",
        (quarter.year, quarter.number, form),
    )


def table(form: dict, full: dict[int, str]) -> tuple[list[str], list]:
    """The wage list of a state, to copy into its own file. full has numbers to show unmasked."""
    header = ["Employee", "Number", "Social Security number", "Hours", "Gross pay", "Unemployment wages", "Over the limit",
              "Taxable wages", "Income tax wages", "Income tax withheld"]  # fmt: skip
    keys = ("hours", "gross", "wages", "excess", "taxable", "income_wages", "income_tax")
    rows = [([row["name"], str(row["number"]), full.get(row["employee_id"], row["ssn"]), *(row[key] for key in keys)], 0, False)
            for row in form["rows"]]  # fmt: skip
    rows.append((["Total", None, None, *(form["totals"][key] for key in keys)], 0, True))
    return header, rows
