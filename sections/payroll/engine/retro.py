"""Retro pay: what a change of pay that dates back makes to time that was exported or paid already.

What was paid never changes. For each pay period since the new pay started, the difference is
posted as wages that are still owed, and kept like a correction of that period's time. The next
regular pay run then pays it on a line of its own, or an extra pay run does if an admin chose
a separate check.
"""

from collections.abc import Iterable
from datetime import date
from decimal import Decimal

from psycopg import Connection

from orinwon.pages import InputError

from . import corrections, posting, runs, timecards
from .paycheck import CODES, Line
from .people import load_employees, load_labor
from .periods import Period, Settings, every_settings, load_settings

ZERO = Decimal(0)
WAYS = {"next": "next regular paycheck", "separate": "separate check"}
Difference = tuple[Settings, Period, list[timecards.TimeLine]]


def differences(db: Connection, employee: dict, starts: date) -> list[Difference]:
    """What each finished pay period comes to at the pay as it is now, less what was exported and paid for it."""
    every, found = every_settings(db), []
    done = db.execute(
        """
        SELECT DISTINCT calendar_id, first, last FROM (
            SELECT calendar_id, first, last FROM pay_exports WHERE NOT correction
            UNION ALL SELECT calendar_id, first, last FROM pay_runs WHERE kind = 'regular' AND status = 'final'
        ) AS done WHERE last >= %s AND pay_calendar_on(%s, last) = calendar_id ORDER BY first
        """,
        (starts, employee["id"]),
    ).fetchall()
    for row in done:
        settings, period = every[row["calendar_id"]], Period(row["first"], row["last"], row["last"])
        lines = _hours(db, settings, period, employee) + _salary(db, settings, period, employee)
        if any(line.amount for line in lines):
            found.append((settings, period, lines))
    return found


def _hours(db: Connection, settings: Settings, period: Period, employee: dict) -> list[timecards.TimeLine]:
    if not timecards.find_export(db, settings, period.first):
        return []
    if corrections.is_open(db, period.first, employee["id"]):
        raise InputError(
            f"{employee['name']}'s time of {posting.span(period.first, period.last)} was corrected, but that isn't posted yet. "
            "Post it in Timekeeping first."
        )
    left: dict[tuple, list] = {}

    def add(line: dict, sign: int) -> None:
        sums = left.setdefault((line["labor_id"], line["code"], line["rate"]), [0, ZERO, 0, ZERO])
        for place, name in enumerate(("minutes", "amount", "flsa_minutes", "premium")):
            sums[place] += sign * line[name]

    card = timecards.load_card(db, settings, period.first, period.last, employee["id"]).get(employee["id"])
    for line in timecards.lines_for(employee, load_labor(db), card) if card else []:
        add(vars(line), 1)
    for row in _exported(db, settings, period, employee["id"], "code <> 'SAL'"):
        add(row, -1)
    return [
        timecards.TimeLine(employee["id"], labor, code, minutes, rate, amount, federal, premium)
        for (labor, code, rate), (minutes, amount, federal, premium) in sorted(left.items())
        if minutes or amount or federal or premium
    ]


def _salary(db: Connection, settings: Settings, period: Period, employee: dict) -> list[timecards.TimeLine]:
    paid = db.execute(
        """
        SELECT sum(amount) AS amount FROM pay_check_lines
        JOIN pay_checks ON pay_checks.id = check_id JOIN pay_runs ON pay_runs.id = run_id
        WHERE kind = 'regular' AND status = 'final' AND calendar_id = %s AND first = %s AND employee_id = %s
              AND part = 'pay' AND code = 'SAL'
        """,
        (settings.calendar_id, period.first, employee["id"]),
    ).fetchone()["amount"]
    if paid is None:
        return []
    run = vars(period)
    now = runs.salary_line(settings, employee, run, runs.unpaid_leave(db, run))
    since = sum((row["amount"] for row in _exported(db, settings, period, employee["id"], "code = 'SAL'")), ZERO)
    amount = (now.amount if now else ZERO) - paid - since
    if not amount:
        return []
    return [timecards.TimeLine(employee["id"], employee["labor_id"], "SAL", 0, now.rate if now else ZERO, amount)]


def _exported(db: Connection, settings: Settings, period: Period, employee_id: int, which: str) -> list[dict]:
    return db.execute(
        f"""
        SELECT pay_export_lines.* FROM pay_export_lines JOIN pay_exports ON pay_exports.id = export_id
        WHERE calendar_id = %s AND first = %s AND employee_id = %s AND {which}
        """,
        (settings.calendar_id, period.first, employee_id),
    ).fetchall()


def total_of(lines: Iterable[timecards.TimeLine]) -> Decimal:
    return sum((line.amount for line in lines), ZERO)


def summary(found: list[Difference]) -> dict:
    return {
        "periods": [{"first": period.first, "last": period.last, "amount": total_of(lines)} for _, period, lines in found],
        "total": sum((total_of(lines) for _, _, lines in found), ZERO),
    }


def post(db: Connection, user_id: int | None, employee: dict, starts: date, how: str, today: date) -> Decimal:
    """Post what someone is owed since a day, and hand it to payroll."""
    if how not in WAYS:
        raise InputError("Choose the next paycheck or a separate check.")
    found, labor = differences(db, employee, starts), load_labor(db)
    for settings, period, lines in found:
        memo = f"Retro pay, {employee['name']}, {posting.span(period.first, period.last)}"
        amounts = timecards.entry(lines, labor)
        transaction = posting.post(db, user_id, "time", today, memo, amounts, []) if any(amounts.values()) else None
        timecards.save_export(db, user_id, settings, period, transaction, lines, correction=True, retro=True)
    if found:
        choose(db, user_id, employee["id"], how, today)
    return summary(found)["total"]


def choose(db: Connection, user_id: int | None, employee_id: int, how: str, today: date) -> int | None:
    """Put all retro pay that someone is still owed on the next regular paycheck, or in an extra pay run."""
    waiting = [row for row in pending(db) if row["employee_id"] == employee_id]
    if not waiting:
        raise InputError("There is no retro pay to pay them.")
    run_id = None
    if how == "separate":
        if waiting[0]["amount"] <= 0:
            raise InputError("They were paid too much, so there is nothing to pay on a separate check. The next paycheck takes it off.")
        # One extra run for everyone's, as long as it isn't finished.
        open_run = db.execute(
            """
            SELECT pay_runs.id FROM pay_runs JOIN pay_exports ON separate_run = pay_runs.id
            WHERE status = 'draft' ORDER BY pay_runs.id DESC LIMIT 1
            """
        ).fetchone()
        run_id = open_run["id"] if open_run else runs.start(db, user_id, "extra", None, today)
    db.execute(
        """
        UPDATE pay_exports SET separate_run = %s WHERE retro AND id IN (
            SELECT export_id FROM pay_export_lines WHERE employee_id = %s AND run_id IS NULL
        )
        """,
        (run_id, employee_id),
    )
    return run_id


def pending(db: Connection) -> list[dict]:
    """Retro pay that no finished run has paid yet, by employee."""
    return db.execute(
        """
        SELECT employee_id, pay_employees.name, min(pay_exports.first) AS first, max(pay_exports.last) AS last,
               count(DISTINCT pay_exports.id) AS periods, sum(amount) AS amount,
               max(separate_run) AS run_id, max(pay_runs.number) AS number
        FROM pay_export_lines JOIN pay_exports ON pay_exports.id = export_id
        JOIN pay_employees ON pay_employees.id = employee_id LEFT JOIN pay_runs ON pay_runs.id = separate_run
        WHERE retro AND run_id IS NULL GROUP BY employee_id, pay_employees.name ORDER BY pay_employees.name
        """
    ).fetchall()


def lines_of(rows: Iterable[dict]) -> list[tuple[int, Line]]:
    """The lines of a paycheck: one for each pay period and labor account, however many rates are in it."""
    sums: dict[tuple, list[Decimal]] = {}
    for row in rows:
        both = sums.setdefault((row["employee_id"], row["first"], row["last"], row["labor_id"]), [ZERO, ZERO])
        both[0] += row["amount"]
        both[1] += row["premium"]
    found = []
    for (employee_id, first, last, labor_id), (amount, premium) in sums.items():
        if amount or premium:
            code = "RETRO" if amount >= 0 else "BACK"
            name = f"{CODES[code].name}, {posting.span(first, last)}"
            found.append((employee_id, Line("pay", code, name, amount, labor_id=labor_id, accrued=True, premium=premium)))
    return found


def preview(db: Connection, employee_id: int, starts: date) -> dict:
    """For someone whose pay was changed in a transaction that is taken back afterwards."""
    return summary(differences(db, load_employees(db)[employee_id], starts))
