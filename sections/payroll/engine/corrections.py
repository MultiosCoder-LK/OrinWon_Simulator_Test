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
from .periods import Period, Settings, check_first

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


def _corrected(db: Connection, settings: Settings, first: date) -> set[int]:
    rows = db.execute(
        """
        SELECT DISTINCT employee_id FROM pay_time_changes
        WHERE first = %(first)s AND export_id IS NULL AND pay_calendar_on(employee_id, first) = %(calendar)s
        """,
        {"first": first, "calendar": settings.calendar_id},
    )
    return {row["employee_id"] for row in rows}


def differences(db: Connection, settings: Settings, period: Period) -> list[timecards.TimeLine]:
    """What the timecards that were corrected come to now, less what was exported for them."""
    who = _corrected(db, settings, period.first)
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
        # A salary's retro pay is in no timecard.
        "WHERE calendar_id = %s AND first = %s AND employee_id = ANY(%s) AND code <> 'SAL'",
        (settings.calendar_id, period.first, list(who)),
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
    who = _corrected(db, settings, period.first)
    if not who or not timecards.find_export(db, settings, period.first):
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


def post(db: Connection, user_id: int, settings: Settings, first: date, today: date) -> dict:
    """Post the differences as a journal entry of today, and hand them to payroll."""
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
    timecards.save_export(db, user_id, settings, period, transaction, lines, correction=True)
    return {"transaction": transaction, "accounts": made}


def take_back_retro(db: Connection, user_id: int, settings: Settings, first: date, what: str) -> None:
    """Undo a period's retro pay for hours or salaries, because the period itself will be done over at the new pay."""
    rows = db.execute(
        f"""
        SELECT pay_exports.id, pay_exports.transaction_id, max(pay_runs.number) AS number
        FROM pay_exports JOIN pay_export_lines ON export_id = pay_exports.id LEFT JOIN pay_runs ON pay_runs.id = run_id
        WHERE retro AND pay_exports.calendar_id = %s AND pay_exports.first = %s
        GROUP BY pay_exports.id HAVING bool_or(code = 'SAL') = {what == "salary"}
        """,
        (settings.calendar_id, first),
    ).fetchall()
    for row in rows:
        if row["number"]:
            raise InputError(f"PR{row['number']} paid retro pay for this period. Void that pay run first.")
        posting.undo(db, user_id, row["transaction_id"], "time")
        db.execute("DELETE FROM pay_exports WHERE id = %s", (row["id"],))


# What was paid next to the hours as they are now


def of_employee(db: Connection, settings: Settings, period: Period, employee_id: int, names: dict[int, str]) -> dict | None:
    """Someone's exported time, each correction of it, and what was paid. None as long as nothing was corrected."""
    changes = _changes(db, names, "pay_time_changes.first = %(first)s AND employee_id = %(id)s", {"first": period.first, "id": employee_id})
    if not changes or not timecards.find_export(db, settings, period.first):
        return None
    rows: dict[tuple, dict] = {}

    def row(line: dict) -> dict:
        key = line["labor_id"], line["code"], line["rate"]
        empty = {name: 0 for name in ("exported", "corrected", "now", "paid", "paid_amount", "left_amount")}
        return rows.setdefault(key, {"labor_id": key[0], "code": key[1], "rate": key[2]} | empty)

    for line in db.execute(
        """
        SELECT pay_export_lines.*, correction FROM pay_export_lines JOIN pay_exports ON pay_exports.id = export_id
        WHERE calendar_id = %s AND first = %s AND employee_id = %s AND code <> 'SAL' ORDER BY pay_export_lines.id
        """,
        (settings.calendar_id, period.first, employee_id),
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


def posted(db: Connection, settings: Settings, first: date, names: dict[int, str]) -> list[dict]:
    """The corrections that were posted for a period, newest first."""
    return [
        {
            "at": row["at"],
            "who": names.get(row["user_id"], "Someone who has left"),
            "entry": posting.entry_of(db, row["transaction_id"]),
        }
        for row in db.execute(
            "SELECT * FROM pay_exports WHERE calendar_id = %s AND first = %s AND correction AND NOT retro ORDER BY id DESC",
            (settings.calendar_id, first),
        ).fetchall()
    ]


def run_notes(db: Connection, run: dict) -> list[str]:
    """What someone who finishes a draft should know about corrections. Someone's are paid with the code they have now."""
    notes = []
    for row in db.execute(
        """
        SELECT DISTINCT pay_employees.name, pay_exports.first, pay_exports.last FROM pay_time_changes
        JOIN pay_employees ON pay_employees.id = employee_id
        JOIN pay_exports ON pay_exports.first = pay_time_changes.first AND NOT correction
            AND calendar_id = pay_calendar_on(employee_id, pay_exports.first)
        WHERE export_id IS NULL AND pay_exports.first <= %(first)s AND pay_calendar_on(employee_id, %(first)s) = %(calendar_id)s
        ORDER BY first, name
        """,
        run,
    ):
        span = posting.span(row["first"], row["last"])
        notes.append(f"{row['name']}'s time of {span} was corrected, but that isn't posted yet, so the difference isn't in this run.")
    for row in db.execute(
        """
        SELECT pay_employees.name, extract(year FROM paid.pay_day)::int AS year
        FROM pay_export_lines AS line JOIN pay_exports ON pay_exports.id = export_id
        JOIN pay_employees ON pay_employees.id = employee_id
        JOIN pay_runs AS paid ON paid.first = pay_exports.first AND paid.calendar_id = pay_exports.calendar_id
            AND paid.kind = 'regular' AND paid.status = 'final'
        WHERE correction AND line.run_id IS NULL AND pay_exports.first < %(first)s
              AND pay_calendar_on(employee_id, %(first)s) = %(calendar_id)s
              AND extract(year FROM paid.pay_day) < extract(year FROM %(pay_day)s::date)
        GROUP BY employee_id, pay_employees.name, extract(year FROM paid.pay_day) HAVING sum(line.amount) < 0 ORDER BY name
        """,
        run,
    ):
        notes.append(
            f"{row['name']} was paid too much in {row['year']}. Taking it off this year's pay doesn't correct the taxes and the "
            f"W-2 of {row['year']}. Ask your accountant, and leave them out of this run until then."
        )
    return notes
