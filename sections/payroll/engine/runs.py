"""Pay runs: a draft that is worked out each time it is looked at, and paychecks once it is finished."""

from datetime import date
from decimal import Decimal

from psycopg import Connection
from psycopg.types.json import Jsonb

from orinwon.pages import InputError

from . import corrections, leave, places, posting, retro
from .federal import W4, cents
from .paycheck import ADDITIONS, CODES, TIPS_KEPT, Before, Enrollment, Line, LocalTax, Paycheck, kind_of, work_out
from .people import (
    check_tip_code, find_employee, load_employees, load_enrollments, load_labor, load_taxes, person_of, rate_on, taxes_for, w4_of, works_on,
)  # fmt: skip
from .periods import Period, Settings, calendar_on, check_first, days_of, every_settings, is_on, load_settings
from .timecards import find_export, is_hourly, is_paid_in, time_lines

ZERO = Decimal(0)
FIRST_NUMBER = 1001


def label(run: dict) -> str:
    return f"PR{run['number']}"


def find(db: Connection, id: int) -> dict:
    run = db.execute("SELECT * FROM pay_runs WHERE id = %s", (id,)).fetchone()
    if not run:
        raise InputError("That pay run doesn't exist any more.")
    return run


def _find_draft(db: Connection, id: int) -> dict:
    run = find(db, id)
    if run["status"] != "draft":
        raise InputError(f"{label(run)} is finished, so it can't change. Void it to start over.")
    return run


def start(
    db: Connection, user_id: int | None, kind: str, first: date | None, pay_day: date, calendar_id: int | None = None
) -> int:  # fmt: skip
    places.find_year(db, pay_day.year)
    last = first
    if kind == "regular":
        if not first:
            raise InputError("Choose a pay period.")
        settings = load_settings(db, calendar_id)
        calendar_id, last = settings.calendar_id, check_first(settings, first).last
        same = db.execute(
            "SELECT number FROM pay_runs WHERE kind = 'regular' AND calendar_id = %s AND first = %s AND status <> 'voided'",
            (calendar_id, first),
        ).fetchone()
        if same:
            raise InputError(f"PR{same['number']} is for that pay period already.")
        if pay_day < first:
            raise InputError("The pay day can't be before the pay period.")
    else:
        first, last, calendar_id = pay_day, pay_day, None
    return db.execute(
        """
        INSERT INTO pay_runs (number, kind, first, last, pay_day, user_id, calendar_id)
        VALUES ((SELECT coalesce(max(number) + 1, %s) FROM pay_runs), %s, %s, %s, %s, %s, %s) RETURNING id
        """,
        (FIRST_NUMBER, kind, first, last, pay_day, user_id, calendar_id),
    ).fetchone()["id"]


def set_pay_day(db: Connection, id: int, pay_day: date) -> None:
    run = _find_draft(db, id)
    places.find_year(db, pay_day.year)
    if run["kind"] == "extra":
        db.execute("UPDATE pay_runs SET pay_day = %s, first = %s, last = %s WHERE id = %s", (pay_day, pay_day, pay_day, id))
    elif pay_day < run["first"]:
        raise InputError("The pay day can't be before the pay period.")
    else:
        db.execute("UPDATE pay_runs SET pay_day = %s WHERE id = %s", (pay_day, id))


def delete(db: Connection, id: int) -> None:
    _find_draft(db, id)
    db.execute("DELETE FROM pay_runs WHERE id = %s", (id,))


def add(db: Connection, id: int, employee_id: int, code: str, amount: Decimal, memo: str, tip_code: str = "") -> None:
    run = _find_draft(db, id)
    employee = find_employee(db, employee_id)
    if code not in ADDITIONS:
        raise InputError("Choose what to add.")
    if not 0 < amount <= 10_000_000:
        raise InputError("Enter an amount above zero.")
    tip_code = check_tip_code(tip_code or employee["tip_code"]) if CODES[code].tip else ""
    if CODES[code].tip and not tip_code:
        raise InputError(f"Choose the occupation that {employee['name']} got the tips in.")
    db.execute(
        "INSERT INTO pay_additions (run_id, employee_id, code, amount, memo, tip_code) VALUES (%s, %s, %s, %s, %s, %s)",
        (id, employee_id, code, amount, memo, tip_code),
    )


def remove_addition(db: Connection, id: int, addition: int) -> None:
    _find_draft(db, id)
    db.execute("DELETE FROM pay_additions WHERE id = %s AND run_id = %s", (addition, id))


def leave_out(db: Connection, id: int, employee_id: int, out: bool) -> None:
    _find_draft(db, id)
    if out:
        db.execute("INSERT INTO pay_left_out (run_id, employee_id) VALUES (%s, %s) ON CONFLICT DO NOTHING", (id, employee_id))
    else:
        db.execute("DELETE FROM pay_left_out WHERE run_id = %s AND employee_id = %s", (id, employee_id))


# Working it out


def unpaid_leave(db: Connection, run: dict) -> dict[tuple[int, date], int]:
    """Minutes of unpaid leave by employee and day."""
    rows = db.execute(
        """
        SELECT employee_id, day, sum(minutes)::int AS minutes FROM pay_time_off JOIN pay_leave_types USING (code)
        WHERE NOT paid AND day BETWEEN %s AND %s GROUP BY employee_id, day
        """,
        (run["first"], run["last"]),
    )
    return {(row["employee_id"], row["day"]): row["minutes"] for row in rows}


def salary_line(settings: Settings, employee: dict, run: dict, unpaid: dict[tuple[int, date], int]) -> Line | None:
    """A period's share of a year's salary. Someone who starts or leaves halfway gets their weekdays.

    A day of unpaid leave is 8 hours.
    """
    weekdays = [day for day in days_of(run["first"], run["last"]) if day.weekday() < 5]
    yearly, away = [], 0
    earned = ZERO
    for day in weekdays:
        rate = rate_on(employee, day)
        if works_on(employee, day) and is_on(employee, settings, day) and rate.kind == "salary":
            off = min(unpaid.get((employee["id"], day), 0), leave.SALARY_DAY)
            yearly.append(rate.rate)
            earned += rate.rate * (leave.SALARY_DAY - off) / leave.SALARY_DAY
            away += off
    if not yearly:
        return None
    amount, name = cents(earned / len(weekdays) / settings.per_year), CODES["SAL"].name
    if away:
        name = f"{name}, less {Decimal(away) / 60:.2f} h of unpaid leave"
    return Line("pay", "SAL", name, amount, labor_id=employee["labor_id"], rate=yearly[-1])


def totals_before(
    db: Connection, year: int, until: dict | None = None, paid_before: date | None = None
) -> dict[int, dict[tuple[str, str], tuple[Decimal, Decimal]]]:
    """What each employee's finished paychecks of a year add up to, or those up to and with one run, or paid before a day."""
    rows = db.execute(
        f"""
        SELECT employee_id, part, code, coalesce(sum(base), 0) AS base, sum(amount) AS amount
        FROM pay_check_lines JOIN pay_checks ON pay_checks.id = check_id JOIN pay_runs ON pay_runs.id = run_id
        WHERE status = 'final' AND extract(year FROM pay_day) = %(year)s
              {"AND finished <= %(until)s" if until else ""} {"AND pay_day < %(day)s" if paid_before else ""}
        GROUP BY employee_id, part, code
        """,
        {"year": year, "until": until and until["finished"], "day": paid_before},
    )
    found: dict[int, dict] = {}
    for row in rows:
        found.setdefault(row["employee_id"], {})[row["part"], row["code"]] = (row["base"], row["amount"])
    return found


def months_before(db: Connection, pay_day: date, only_earlier: bool = False) -> dict[int, places.Month]:
    """What finished runs of the same month paid already, for taxes of a fixed amount per month."""
    found: dict[int, places.Month] = {}
    for row in db.execute(
        f"""
        SELECT employee_id, part, code, amount FROM pay_check_lines
        JOIN pay_checks ON pay_checks.id = check_id JOIN pay_runs ON pay_runs.id = run_id
        WHERE status = 'final' AND date_trunc('month', pay_day) = date_trunc('month', %(day)s::date)
              {"AND pay_day < %(day)s" if only_earlier else ""}
        """,
        {"day": pay_day},
    ):
        month = found.setdefault(row["employee_id"], places.Month())
        month.codes.add(row["code"])
        if row["part"] == "pay" and kind_of(row["code"]).taxed:
            month.wages += row["amount"]
    return found


def work_out_check(
    figures: places.Figures, per_year: int, w4: W4, person: places.Person, pay: list[Line], enrollments: list[Enrollment],
    taxes: list[LocalTax], before: Before, month: places.Month, regular: bool = True,
) -> Paycheck:  # fmt: skip
    """One paycheck with every tax. Pay runs and the paycheck calculator both use this, so they agree."""

    def local(**wages: Decimal) -> tuple[list[Line], list[str]]:
        return places.work_out(figures, person, per_year, places.Wages(**wages), before, month, regular)

    return work_out(figures.federal, per_year, w4, pay, enrollments, taxes, before, regular, local)


def draft_checks(db: Connection, run: dict) -> tuple[dict[int, Paycheck], list[int]]:
    """Everyone's paycheck as it would be now, and the exported time that they pay."""
    every, settings = every_settings(db), load_settings(db, run["calendar_id"])
    employees, taxes = load_employees(db), load_taxes(db)
    names, unpaid = leave.pay_names(db), unpaid_leave(db, run)
    before = totals_before(db, run["pay_day"].year)
    out = {row["employee_id"] for row in db.execute("SELECT employee_id FROM pay_left_out WHERE run_id = %s", (run["id"],))}
    pay: dict[int, list[Line]] = {}
    time_ids = []
    late: list[dict] = []
    if run["kind"] == "extra":
        late = db.execute(
            """
            SELECT pay_export_lines.*, first, last FROM pay_export_lines JOIN pay_exports ON pay_exports.id = export_id
            WHERE run_id IS NULL AND separate_run = %s ORDER BY first, pay_export_lines.id
            """,
            (run["id"],),
        ).fetchall()
    else:
        for row in db.execute(
            """
            SELECT pay_export_lines.*, first, last, correction, retro
            FROM pay_export_lines JOIN pay_exports ON pay_exports.id = export_id
            -- Time of an earlier period belongs to that period's own run. Once that is finished, what it left out comes here.
            WHERE run_id IS NULL AND separate_run IS NULL AND (
                calendar_id = %(calendar_id)s AND first = %(first)s
                OR first < %(first)s AND pay_calendar_on(employee_id, %(first)s) = %(calendar_id)s AND EXISTS (
                    SELECT FROM pay_runs WHERE kind = 'regular' AND status = 'final'
                    AND pay_runs.first = pay_exports.first AND pay_runs.calendar_id = pay_exports.calendar_id
                )
            ) ORDER BY first, pay_export_lines.id
            """,
            run,
        ):
            if row["employee_id"] in out:
                continue
            if row["retro"]:
                late.append(row)
                continue
            time_ids.append(row["id"])
            code, name = kind_of(row["code"]), names.get(row["code"], "Leave")
            if row["correction"]:
                name = f"{name}, corrected {posting.span(row['first'], row['last'])}"
            line = Line(
                "pay", row["code"], name, row["amount"], labor_id=row["labor_id"], minutes=row["minutes"],
                rate=row["rate"] * code.times, accrued=True,
                premium=row["premium"],
            )  # fmt: skip
            pay.setdefault(row["employee_id"], []).append(line)
        for employee in employees.values():
            if employee["id"] not in out:
                line = salary_line(settings, employee, run, unpaid)
                if line:
                    pay.setdefault(employee["id"], []).append(line)
    late = [row for row in late if row["employee_id"] not in out]
    time_ids += [row["id"] for row in late]
    for id, line in retro.lines_of(late):
        pay.setdefault(id, []).append(line)
    for row in db.execute("SELECT * FROM pay_additions WHERE run_id = %s ORDER BY id", (run["id"],)):
        if row["employee_id"] in out:
            continue
        name = CODES[row["code"]].name
        line = Line(
            "pay", row["code"], name, row["amount"], labor_id=employees[row["employee_id"]]["labor_id"], memo=row["memo"],
            tip_code=row["tip_code"],
        )  # fmt: skip
        pay.setdefault(row["employee_id"], []).append(line)
    pay_day, regular = run["pay_day"], run["kind"] == "regular"
    figures = places.Figures(db, pay_day, sum(works_on(employee, pay_day) for employee in employees.values()))
    months = months_before(db, pay_day)

    # How often someone is paid decides their taxes and what benefits cost, so it comes from their own pay period code.
    per_year = {id: (every[calendar_on(employees[id], pay_day)] if run["kind"] == "extra" else settings).per_year for id in pay}
    enrolled = {times: load_enrollments(db, pay_day, times) for times in set(per_year.values())}

    def check_of(id: int) -> Paycheck:
        employee = employees[id]
        return work_out_check(
            figures, per_year[id], w4_of(employee), person_of(employee, pay_day), pay[id], enrolled[per_year[id]].get(id, []),
            taxes_for(taxes, employee["state"], pay_day.year), before.get(id, {}), months.get(id, places.Month()), regular,
        )  # fmt: skip

    checks = {id: check_of(id) for id in employees if id in pay}
    return checks, time_ids


def saved_checks(db: Connection, run_id: int) -> dict[int, Paycheck]:
    checks: dict[int, Paycheck] = {}
    for row in db.execute(
        """
        SELECT employee_id, pay_check_lines.* FROM pay_check_lines JOIN pay_checks ON pay_checks.id = check_id
        WHERE run_id = %s ORDER BY pay_check_lines.id
        """,
        (run_id,),
    ):
        fields = ("part", "code", "name", "amount", "base", "labor_id", "minutes", "rate", "accrued", "premium", "tip_code")
        checks.setdefault(row["employee_id"], Paycheck()).lines.append(Line(**{field: row[field] for field in fields}))
    return checks


def checks_of(db: Connection, run: dict) -> dict[int, Paycheck]:
    return draft_checks(db, run)[0] if run["status"] == "draft" else saved_checks(db, run["id"])


def problems_of(db: Connection, run: dict, checks: dict[int, Paycheck]) -> list[str]:
    """What has to be fixed before a draft can be finished."""
    problems = []
    employees = load_employees(db)
    if not checks:
        problems.append("There is nobody to pay yet.")
    settings = load_settings(db, run["calendar_id"])
    if run["kind"] == "regular" and not find_export(db, settings, run["first"]):
        lines = time_lines(db, settings, Period(run["first"], run["last"], run["pay_day"]))
        if any(line.amount for line in lines):
            problems.append("The time of this pay period isn't exported yet. Do that in Timekeeping first.")
    for id, check in checks.items():
        problems += [f"{employees[id]['name']}: {problem}" for problem in check.problems]
    return problems


def time_notes(db: Connection, run: dict) -> list[str]:
    """Hours that someone could expect in a draft, but that aren't in it."""
    if run["kind"] != "regular":
        return []
    notes = []
    settings = load_settings(db, run["calendar_id"])
    export = find_export(db, settings, run["first"])
    span, period = (run["first"], run["last"]), Period(run["first"], run["last"], run["pay_day"])
    if not export and any(is_paid_in(employee, settings, period) and is_hourly(employee, *span) for employee in load_employees(db).values()):
        notes.append("No hours are exported for this pay period, so only salaries, corrections and what you add are paid.")
    for other in db.execute(
        """
        SELECT DISTINCT number FROM pay_export_lines JOIN pay_exports ON pay_exports.id = export_id
        JOIN pay_runs ON pay_runs.id = run_id
        WHERE pay_exports.calendar_id = %(calendar_id)s AND pay_exports.first = %(first)s AND NOT retro ORDER BY number
        """,
        run,
    ):
        notes.append(f"Hours of this pay period were paid with PR{other['number']}. To pay them here, void that run.")
    for period in db.execute(
        """
        SELECT DISTINCT pay_exports.first, pay_exports.last, number
        FROM pay_export_lines JOIN pay_exports ON pay_exports.id = export_id
        LEFT JOIN pay_runs ON pay_runs.first = pay_exports.first AND pay_runs.calendar_id = pay_exports.calendar_id
            AND kind = 'regular' AND status <> 'voided'
        WHERE run_id IS NULL AND NOT retro AND pay_exports.calendar_id = %(calendar_id)s AND pay_exports.first < %(first)s
              AND status IS DISTINCT FROM 'final' ORDER BY pay_exports.first
        """,
        run,
    ):
        what = f"PR{period['number']} pays them." if period["number"] else "Start payroll for that period to pay them."
        notes.append(f"The hours of {posting.span(period['first'], period['last'])} aren't paid yet. {what}")
    return notes + corrections.run_notes(db, run)


def entry(db: Connection, checks: dict[int, Paycheck]) -> dict[str, Decimal]:
    """What a run posts, by posting key. Debits are above zero."""
    labor = load_labor(db)
    amounts: dict[str, Decimal] = {}

    def post(key: str, amount: Decimal) -> None:
        amounts[key] = amounts.get(key, ZERO) + amount

    for check in checks.values():
        for line in check.lines:
            plan = line.code.removeprefix("plan:")
            # Both parts of Medicare are paid together.
            tax = "medicare" if line.code == "medicare_extra" else line.code
            if line.code in ("CTIPS", TIPS_KEPT):
                continue  # Between the customer and the employee, so it isn't in the books.
            if line.code == "TIPS":
                post(posting.TIPS, line.amount)
            elif line.part == "pay" and line.accrued:
                post(posting.ACCRUED, line.amount)
            elif line.part == "pay" and line.code == "REIMB":
                post(posting.REIMBURSED, line.amount)
            elif line.part == "pay":
                post(posting.wages_key(line.code, labor[line.labor_id]), line.amount)
            elif line.part == "deduction":
                post(f"deduct:{plan}", -line.amount)
            elif line.part == "tax":
                post(f"taxpay:{tax}", -line.amount)
            elif line.part == "employer_tax":
                post(f"taxexp:{tax}", line.amount)
                post(f"taxpay:{tax}", -line.amount)
            else:
                post(f"contribexp:{plan}", line.amount)
                post(f"contrib:{plan}", -line.amount)
        post(posting.NET, -check.net)
    return amounts


def finish(db: Connection, user_id: int, id: int) -> dict:
    """Save the paychecks and post them to the ledger."""
    run = _find_draft(db, id)
    checks, time_ids = draft_checks(db, run)
    problems = problems_of(db, run, checks)
    if problems:
        raise InputError(problems[0])
    balances: dict[int, list[dict]] = {}
    if run["kind"] == "regular":
        paid = [employee for employee in load_employees(db).values() if employee["id"] in checks]
        balances = leave.on_statement(db, load_settings(db, run["calendar_id"]), paid, run["first"], run["last"])
    for employee_id, check in checks.items():
        check_id = db.execute(
            "INSERT INTO pay_checks (run_id, employee_id, gross, net, leave) VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (id, employee_id, check.gross, check.net, Jsonb(balances.get(employee_id, []))),
        ).fetchone()["id"]
        with db.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO pay_check_lines
                    (check_id, part, code, name, labor_id, minutes, rate, base, amount, accrued, premium, tip_code)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                [
                    (check_id, line.part, line.code, line.name, line.labor_id, line.minutes, line.rate, line.base,
                     line.amount, line.accrued, line.premium, line.tip_code)
                    for line in check.lines
                ],
            )  # fmt: skip
    db.execute("UPDATE pay_export_lines SET run_id = %s WHERE id = ANY(%s)", (id, time_ids))
    made: list[str] = []
    what = "Payroll" if run["kind"] == "regular" else "Extra pay"
    memo = f"{what}, {posting.span(run['first'], run['last'])}"
    transaction = posting.post(db, user_id, "payroll", run["pay_day"], memo, entry(db, checks), made, label(run))
    db.execute(
        "UPDATE pay_runs SET status = 'final', transaction_id = %s, user_id = %s, finished = clock_timestamp() WHERE id = %s",
        (transaction, user_id, id),
    )
    return {"transaction": transaction, "accounts": made}


def void(db: Connection, user_id: int, id: int) -> None:
    """Take a finished run back. Its paychecks stay on record, and its time can be paid again."""
    run = find(db, id)
    if run["status"] != "final":
        raise InputError("Only a finished pay run can be voided.")
    later = db.execute(
        """
        SELECT number FROM pay_runs WHERE status = 'final' AND finished > %s
        AND extract(year FROM pay_day) = %s ORDER BY finished DESC LIMIT 1
        """,
        (run["finished"], run["pay_day"].year),
    ).fetchone()
    if later:
        raise InputError(f"Taxes of later pay runs build on this one. Void PR{later['number']} first.")
    posting.undo(db, user_id, run["transaction_id"], "payroll")
    db.execute("UPDATE pay_export_lines SET run_id = NULL WHERE run_id = %s", (id,))
    # Retro pay that had its own check goes to the next regular one, unless an admin chooses again.
    db.execute("UPDATE pay_exports SET separate_run = NULL WHERE separate_run = %s", (id,))
    if run["kind"] == "regular":
        # Once this period is paid again, it is at the new salaries.
        corrections.take_back_retro(db, user_id, load_settings(db, run["calendar_id"]), run["first"], "salary")
    db.execute("UPDATE pay_runs SET status = 'voided' WHERE id = %s", (id,))


# What the screens show


PARTS = {
    "gross": ("pay",),
    "deductions": ("deduction",),
    "taxes": ("tax",),
    "employer_taxes": ("employer_tax",),
    "contributions": ("contribution",),
}


def sums(check: Paycheck) -> dict[str, Decimal]:
    return {name: check.total(*parts) for name, parts in PARTS.items()} | {"net": check.net}


def shown(db: Connection, run: dict) -> dict:
    return {
        "id": run["id"], "label": label(run), "kind": run["kind"], "first": run["first"], "last": run["last"],
        "pay_day": run["pay_day"], "status": run["status"], "calendar_id": run["calendar_id"], "entry": posting.entry_of(db, run["transaction_id"]),
    }  # fmt: skip


def all_runs(db: Connection) -> list[dict]:
    rows = db.execute("SELECT * FROM pay_runs ORDER BY number DESC").fetchall()
    found = []
    for run in rows:
        checks = checks_of(db, run)
        each = [sums(check) for check in checks.values()]
        totals = {name: sum((one[name] for one in each), ZERO) for name in (*PARTS, "net")}
        found.append(shown(db, run) | {"people": len(checks), "totals": totals})
    return found


def details(db: Connection, id: int) -> dict:
    run = find(db, id)
    checks = checks_of(db, run)
    employees = load_employees(db)
    saved = {row["employee_id"]: row["id"] for row in db.execute("SELECT id, employee_id FROM pay_checks WHERE run_id = %s", (id,))}
    is_draft = run["status"] == "draft"
    return shown(db, run) | {
        "checks": [
            {
                "id": saved.get(employee_id),
                "employee_id": employee_id,
                "number": employees[employee_id]["number"],
                "name": employees[employee_id]["name"],
                "lines": [vars(line) for line in check.lines],
                "notes": check.notes,
                "problems": check.problems,
            }
            | sums(check)
            for employee_id, check in sorted(checks.items(), key=lambda item: employees[item[0]]["name"])
        ],
        "problems": problems_of(db, run, checks) if is_draft else [],
        "warnings": list(dict.fromkeys(warning for check in checks.values() for warning in check.warnings)) + [
            f"{employees[id]['name']} has no state, so only federal taxes are taken."
            for id in checks if is_draft and not employees[id]["state"]
        ] + (time_notes(db, run) if is_draft else []),
        "posting": posting.preview(db, entry(db, checks)) if is_draft else (
            posting.posted_lines(db, run["transaction_id"]) if run["transaction_id"] else []
        ),
        "additions": db.execute(
            """
            SELECT pay_additions.id, employee_id, name, code, amount, memo, pay_additions.tip_code FROM pay_additions
            JOIN pay_employees ON pay_employees.id = employee_id WHERE run_id = %s ORDER BY pay_additions.id
            """,
            (id,),
        ).fetchall(),
        "left_out": db.execute(
            """
            SELECT id, name FROM pay_left_out JOIN pay_employees ON pay_employees.id = employee_id
            WHERE run_id = %s ORDER BY name
            """,
            (id,),
        ).fetchall(),
    }


def statement(db: Connection, check_id: int) -> dict | None:
    """One pay statement, with the year's totals up to it."""
    row = db.execute(
        """
        SELECT pay_checks.id, employee_id, run_id, pay_employees.name, pay_employees.number, address, user_id AS login,
               coalesce(leave, '[]') AS leave
        FROM pay_checks JOIN pay_employees ON pay_employees.id = employee_id WHERE pay_checks.id = %s
        """,
        (check_id,),
    ).fetchone()
    if not row:
        return None
    run = find(db, row["run_id"])
    check = saved_checks(db, run["id"])[row["employee_id"]]
    year = totals_before(db, run["pay_day"].year, run).get(row["employee_id"], {})

    for_return = db.execute(
        """
        SELECT coalesce(sum(premium), 0) AS premium, coalesce(sum(amount) FILTER (WHERE code IN ('TIPS', 'CTIPS')), 0) AS tips
        FROM pay_check_lines JOIN pay_checks ON pay_checks.id = check_id JOIN pay_runs ON pay_runs.id = run_id
        WHERE part = 'pay' AND employee_id = %s AND status = 'final' AND extract(year FROM pay_day) = %s AND finished <= %s
        """,
        (row["employee_id"], run["pay_day"].year, run["finished"]),
    ).fetchone()

    def so_far(*parts: str) -> Decimal:
        return sum((amount for (part, _), (_, amount) in year.items() if part in parts), ZERO)

    return row | {
        "run": shown(db, run),
        "company": db.execute("SELECT company FROM ledger_settings").fetchone()["company"],
        "lines": [vars(line) | {"year": year.get((line.part, line.code), (ZERO, ZERO))[1]} for line in check.lines],
        "year": {name: so_far(*parts) for name, parts in PARTS.items()}
        | {"net": so_far("pay") - so_far("deduction", "tax")},
        # What the deductions for tips and overtime on Schedule 1-A start from.
        "for_return": for_return,
    } | sums(check)


def checks_for(db: Connection, employee_id: int) -> list[dict]:
    return db.execute(
        """
        SELECT pay_checks.id, number, pay_day, first, last, gross, net FROM pay_checks JOIN pay_runs ON pay_runs.id = run_id
        WHERE employee_id = %s AND status = 'final' ORDER BY pay_day DESC, pay_runs.id DESC
        """,
        (employee_id,),
    ).fetchall()
