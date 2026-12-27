"""Corrections of time that was exported, and maybe paid, already.

What was exported and paid never changes. The timecard does, and the difference between
the two is posted as a journal entry of its own. The next pay run then pays, or takes
off, only that difference.
"""

from datetime import date
from decimal import Decimal

from psycopg import Connection

from orinwon.pages import InputError

from . import posting, timecards
from .paycheck import order_of
from .people import load_employees, load_labor
from .periods import Period, Settings, check_first, load_settings

ZERO = Decimal(0)


def note(
    db: Connection, user_id: int | None, employee_id: int, first: date, day: date, before: str, after: str, reason: str
) -> None:  # fmt: skip
    db.execute(
        """
        INSERT INTO pay_time_changes (employee_id, first, day, before, after, reason, user_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (employee_id, first, day, before, after, reason, user_id),
    )


def is_open(db: Connection, first: date, employee_id: int) -> bool:
    """Whether someone's exported time was changed since."""
    return bool(
        db.execute(
            "SELECT 1 FROM pay_time_changes WHERE first = %s AND employee_id = %s AND export_id IS NULL LIMIT 1",
            (first, employee_id),
        ).fetchone()
    )


def _corrected(db: Connection, first: date) -> set[int]:
    rows = db.execute("SELECT DISTINCT employee_id FROM pay_time_changes WHERE first = %s AND export_id IS NULL", (first,))
    return {row["employee_id"] for row in rows}


def differences(db: Connection, settings: Settings, period: Period) -> list[timecards.TimeLine]:
    """What the timecards that were corrected come to now, less what was exported for them."""
    who = _corrected(db, period.first)
    if not who:
        return []
    left: dict[tuple, list] = {}

    def add(line, sign: int) -> None:
        sums = left.setdefault((line["employee_id"], line["labor_id"], line["code"], line["rate"]), [0, ZERO, 0, ZERO])
        for place, name in enumerate(("minutes", "amount", "flsa_minutes", "premium")):
            sums[place] += sign * line[name]

    for line in timecards.time_lines(db, settings, period):
        if line.employee_id in who:
            add(vars(line), 1)
    for row in db.execute(
        "SELECT pay_export_lines.* FROM pay_export_lines JOIN pay_exports ON pay_exports.id = export_id "
        "WHERE first = %s AND employee_id = ANY(%s)",
        (period.first, list(who)),
    ):
        add(row, -1)
    return [
        timecards.TimeLine(employee, labor, code, minutes, rate, amount, federal, premium)
        for (employee, labor, code, rate), (minutes, amount, federal, premium) in sorted(
            left.items(), key=lambda item: (item[0][0], item[0][1], order_of(item[0][2]), item[0][3])
        )
        if minutes or federal or amount or premium
    ]


def waiting(db: Connection, settings: Settings, period: Period) -> dict | None:
    """The corrections of a period that aren't posted yet, and what stands in the way."""
    who = _corrected(db, period.first)
    if not who or not timecards.find_export(db, period.first):
        return None
    lines, labor, employees = differences(db, settings, period), load_labor(db), load_employees(db)
    problems, people = [], []
    for row in timecards.overview(db, settings, period):
        if row["id"] in who:
            people.append({"id": row["id"], "name": row["name"], "approved": row["manager_approved"]})
            if row["problems"]:
                problems.append(f"{row['name']}: {row['problems'][0].lower()}.")
            elif not row["manager_approved"]:
                problems.append(f"{row['name']}'s corrected timecard isn't approved.")
    for id in who - {person["id"] for person in people}:
        # All of someone's time was taken off, so they aren't on the list of timecards.
        approved = db.execute(
            "SELECT 1 FROM pay_approvals WHERE first = %s AND employee_id = %s AND role = 'manager'", (period.first, id)
        ).fetchone()
        people.append({"id": id, "name": employees[id]["name"], "approved": bool(approved)})
        if not approved:
            problems.append(f"{employees[id]['name']}'s corrected timecard isn't approved.")
    return {
        "people": people,
        "lines": [vars(line) | {"name": employees[line.employee_id]["name"]} for line in lines],
        "problems": problems,
        "preview": posting.preview(db, timecards.entry(lines, labor)) if lines else [],
    }


def post(db: Connection, user_id: int, first: date, today: date) -> dict:
    """Post the differences as a journal entry of today, and hand them to payroll."""
    settings = load_settings(db)
    period = check_first(settings, first)
    found = waiting(db, settings, period)
    if not found:
        raise InputError("There are no corrections to post in this pay period.")
    if found["problems"]:
        raise InputError(found["problems"][0])
    lines, made, transaction = differences(db, settings, period), [], None
    amounts = timecards.entry(lines, load_labor(db))
    if any(amounts.values()):
        memo = f"Time corrected, {posting.span(period.first, period.last)}"
        transaction = posting.post(db, user_id, "time", today, memo, amounts, made)
    timecards.save_export(db, user_id, period, transaction, lines, correction=True)
    return {"transaction": transaction, "accounts": made}


# What was paid next to the hours as they are now


def of_employee(db: Connection, settings: Settings, period: Period, employee_id: int, names: dict[int, str]) -> dict | None:
    """Someone's exported time, each correction of it, and what was paid. None as long as nothing was corrected."""
    changes = _changes(db, names, "pay_time_changes.first = %(first)s AND employee_id = %(id)s", {"first": period.first, "id": employee_id})
    if not changes or not timecards.find_export(db, period.first):
        return None
    rows: dict[tuple, dict] = {}

    def row(line: dict) -> dict:
        key = line["labor_id"], line["code"], line["rate"]
        empty = {name: 0 for name in ("exported", "corrected", "now", "paid", "paid_amount", "left_amount")}
        return rows.setdefault(key, {"labor_id": key[0], "code": key[1], "rate": key[2]} | empty)

    for line in db.execute(
        """
        SELECT pay_export_lines.*, correction FROM pay_export_lines JOIN pay_exports ON pay_exports.id = export_id
        WHERE first = %s AND employee_id = %s ORDER BY pay_export_lines.id
        """,
        (period.first, employee_id),
    ):
        found = row(line)
        found["corrected" if line["correction"] else "exported"] += line["minutes"]
        if line["run_id"]:
            found["paid"] += line["minutes"]
            found["paid_amount"] += line["amount"]
    for line in timecards.time_lines(db, settings, period):
        if line.employee_id == employee_id:
            found = row(vars(line))
            found["now"] += line.minutes
            found["left_amount"] += line.amount
    for found in rows.values():
        found["left_amount"] -= found["paid_amount"]
    return {
        "open": any(not change["posted"] for change in changes),
        "rows": sorted(rows.values(), key=lambda found: (found["labor_id"], order_of(found["code"]), found["rate"])),
        "changes": changes,
    }


def _changes(db: Connection, names: dict[int, str], where: str, values: dict) -> list[dict]:
    """Every change of exported time, newest first, with where its difference went."""
    found = []
    for row in db.execute(
        f"""
        SELECT pay_time_changes.*, pay_employees.name, pay_employees.number, pay_exports.transaction_id,
               pay_exports.last, pay_exports.correction,
               (SELECT sum(amount) FROM pay_export_lines
                WHERE export_id = pay_time_changes.export_id AND employee_id = pay_time_changes.employee_id) AS amount,
               (SELECT array_agg(DISTINCT 'PR' || pay_runs.number) FROM pay_export_lines JOIN pay_runs ON pay_runs.id = run_id
                WHERE export_id = pay_time_changes.export_id AND employee_id = pay_time_changes.employee_id) AS runs
        FROM pay_time_changes JOIN pay_employees ON pay_employees.id = employee_id
        LEFT JOIN pay_exports ON pay_exports.id = export_id
        WHERE {where} ORDER BY pay_time_changes.id DESC LIMIT 1000
        """,
        values,
    ).fetchall():
        found.append(
            {name: row[name] for name in ("id", "employee_id", "name", "number", "first", "day", "before", "after", "reason", "at")}
            | {
                "who": names.get(row["user_id"], "Someone who has left"),
                "posted": row["export_id"] is not None,
                "entry": posting.entry_of(db, row["transaction_id"]),
                "export_id": row["export_id"],
                # Corrections that were posted together share this. It is all of an employee's.
                "amount": row["amount"],
                "runs": row["runs"] or [],
            }
        )
    return found


def everything(db: Connection, names: dict[int, str]) -> list[dict]:
    return _changes(db, names, "true", {})


def posted(db: Connection, first: date, names: dict[int, str]) -> list[dict]:
    """The corrections that were posted for a period, newest first."""
    return [
        {
            "at": row["at"],
            "who": names.get(row["user_id"], "Someone who has left"),
            "entry": posting.entry_of(db, row["transaction_id"]),
        }
        for row in db.execute("SELECT * FROM pay_exports WHERE first = %s AND correction ORDER BY id DESC", (first,)).fetchall()
    ]


def run_notes(db: Connection, run: dict) -> list[str]:
    """What someone who finishes a draft should know about corrections."""
    notes = []
    for row in db.execute(
        """
        SELECT DISTINCT pay_employees.name, pay_exports.first, pay_exports.last FROM pay_time_changes
        JOIN pay_employees ON pay_employees.id = employee_id
        JOIN pay_exports ON pay_exports.first = pay_time_changes.first AND NOT correction
        WHERE export_id IS NULL AND pay_exports.first <= %s ORDER BY first, name
        """,
        (run["first"],),
    ):
        span = posting.span(row["first"], row["last"])
        notes.append(f"{row['name']}'s time of {span} was corrected, but that isn't posted yet, so the difference isn't in this run.")
    for row in db.execute(
        """
        SELECT pay_employees.name, extract(year FROM paid.pay_day)::int AS year
        FROM pay_export_lines AS line JOIN pay_exports ON pay_exports.id = export_id
        JOIN pay_employees ON pay_employees.id = employee_id
        JOIN pay_runs AS paid ON paid.first = pay_exports.first AND paid.kind = 'regular' AND paid.status = 'final'
        WHERE correction AND line.run_id IS NULL AND pay_exports.first < %s
              AND extract(year FROM paid.pay_day) < extract(year FROM %s::date)
        GROUP BY employee_id, pay_employees.name, extract(year FROM paid.pay_day) HAVING sum(line.amount) < 0 ORDER BY name
        """,
        (run["first"], run["pay_day"]),
    ):
        notes.append(
            f"{row['name']} was paid too much in {row['year']}. Taking it off this year's pay doesn't correct the taxes and the "
            f"W-2 of {row['year']}. Ask your accountant, and leave them out of this run until then."
        )
    return notes
