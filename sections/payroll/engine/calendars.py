"""Pay period codes: how often people are paid, their pay periods and pay days, and who has which code."""

import re
from datetime import date, timedelta

from psycopg import Connection
from psycopg.errors import ForeignKeyViolation, UniqueViolation

from orinwon.pages import InputError

from . import people
from .periods import PER_YEAR, Period, Settings, calendar_on, check_first, every_settings, load_settings, period_of, periods_around
from .places import find_year

WORDS = {
    "weekly": "Every week", "biweekly": "Every two weeks", "semimonthly": "Twice a month", "monthly": "Every month",
}  # fmt: skip


def rows(db: Connection) -> list[dict]:
    return db.execute("SELECT id, code, name, frequency, anchor, pay_delay, active FROM pay_calendars ORDER BY NOT active, id").fetchall()


def basics(db: Connection, today: date) -> list[dict]:
    """Every code with the periods to choose from."""
    every = every_settings(db)
    return [row | {"periods": [vars(period) for period in periods_around(every[row["id"]], today)]} for row in rows(db)]


def overview(db: Connection, today: date) -> list[dict]:
    """Every code, with the period now and how many people have it."""
    every, employees = every_settings(db), _here(db, today)
    found = []
    for row in rows(db):
        period = period_of(every[row["id"]], today)
        found.append(
            row
            | {
                "words": WORDS[row["frequency"]], "now": vars(period), "next_pay_day": next_pay_day(every[row["id"]], today).pay_day,
                "people": sum(calendar_on(employee, today) == row["id"] for employee in employees),
            }
        )  # fmt: skip
    return found


def _here(db: Connection, today: date) -> list[dict]:
    return [employee for employee in people.load_employees(db).values() if not employee["ended"] or employee["ended"] >= today]


def next_pay_day(settings: Settings, today: date) -> Period:
    """The pay period that is paid next."""
    period = period_of(settings, today)
    while (earlier := period_of(settings, period.first - timedelta(days=1))).pay_day >= today:
        period = earlier
    return period


def find(db: Connection, id: int) -> dict:
    row = next((row for row in rows(db) if row["id"] == id), None)
    if not row:
        raise InputError("That pay period code doesn't exist any more. Reload the page.")
    return row


def is_used(db: Connection, id: int) -> bool:
    return db.execute(
        """
        SELECT EXISTS (SELECT FROM pay_exports WHERE calendar_id = %(id)s)
            OR EXISTS (SELECT FROM pay_runs WHERE calendar_id = %(id)s AND status <> 'voided') AS used
        """,
        {"id": id},
    ).fetchone()["used"]


def details(db: Connection, id: int, year: int, today: date) -> dict:
    """One code: its pay periods of a year by pay day, and everyone who can have it."""
    row, settings = find(db, id), load_settings(db, id)
    if not 2001 <= year <= 2098:
        raise InputError("Choose a year from 2001 to 2098.")
    exported = {found["first"] for found in db.execute("SELECT first FROM pay_exports WHERE calendar_id = %s AND NOT correction", (id,))}
    runs = {
        found["first"]: found
        for found in db.execute(
            "SELECT id, number, first, status, pay_day FROM pay_runs WHERE calendar_id = %s AND kind = 'regular' AND status <> 'voided'", (id,)
        )
    }
    periods, period = [], period_of(settings, date(year, 1, 1) - timedelta(days=62))
    while period.first <= date(year, 12, 31):
        run = runs.get(period.first)
        pay_day = run["pay_day"] if run else period.pay_day
        if pay_day.year == year:
            periods.append({
                "first": period.first, "last": period.last, "pay_day": pay_day, "moved": period.first in settings.pay_days,
                "usual": period.last + timedelta(days=settings.pay_delay),
                "status": run["status"] if run else "exported" if period.first in exported else "open",
                "run": run and {"id": run["id"], "label": f"PR{run['number']}"},
            })  # fmt: skip
        period = period_of(settings, period.last + timedelta(days=1))
    codes = {known["id"]: known["code"] for known in rows(db)}
    return row | {
        "words": WORDS[row["frequency"]], "per_year": PER_YEAR[row["frequency"]], "used": is_used(db, id), "year": year, "periods": periods,
        # Someone who changes later is listed with both.
        "people": [
            {
                "id": employee["id"], "number": employee["number"], "name": employee["name"],
                "now": codes[calendar_on(employee, today)], "has": calendar_on(employee, today) == id,
                "next": next(({"starts": starts, "code": codes[to]} for starts, to in reversed(employee["calendars"]) if starts > today), None),
                "from": _earliest(db, settings, employee, today),
            }
            for employee in _here(db, today)
        ],
    }  # fmt: skip


def _earliest(db: Connection, settings: Settings, employee: dict, today: date) -> date:
    """The first pay period of this code that nothing was exported or paid for yet."""
    paid = people.paid_through(db, employee["id"])
    if not paid:
        return employee["hired"]
    period = period_of(settings, paid + timedelta(days=1))
    return period.first if period.first > paid else period_of(settings, period.last + timedelta(days=1)).first


def save(db: Connection, id: int | None, details: dict) -> int:
    details = details | {"code": details["code"].strip().upper(), "name": " ".join(details["name"].split())}
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9-]{0,9}", details["code"]):
        raise InputError("Give it a code of up to 10 letters and digits, such as BIWEEKLY.")
    if not details["name"] or len(details["name"]) > 60:
        raise InputError("Give it a name of up to 60 characters.")
    if id:
        before = find(db, id)
        old, new = (
            (each["frequency"], period_of(Settings(frequency=each["frequency"], anchor=each["anchor"]), details["anchor"]).first)
            for each in (before, details)
        )
        # The same periods can be counted from any of them.
        if old != new and is_used(db, id):
            raise InputError(
                f"There are pay runs or exported time for {before['code']} already, so its pay periods can't change. "
                "Add another code, and give it to the people."
            )
        if old != new:
            db.execute("DELETE FROM pay_calendar_days WHERE calendar_id = %s", (id,))
        if before["active"] and not details["active"]:
            if db.execute(
                """
                SELECT 1 FROM pay_employees WHERE (ended IS NULL OR ended >= current_date) AND (
                    pay_calendar_on(id, current_date) = %(id)s
                    OR EXISTS (SELECT FROM pay_employee_calendars WHERE employee_id = pay_employees.id AND calendar_id = %(id)s AND starts > current_date)
                ) LIMIT 1
                """,
                {"id": id},
            ).fetchone():
                raise InputError("People have this code. Give them another one first.")
    fields = ("code", "name", "frequency", "anchor", "pay_delay", "active")
    try:
        with db.transaction():
            if id:
                db.execute(f"UPDATE pay_calendars SET {', '.join(f'{name} = %({name})s' for name in fields)} WHERE id = %(id)s", details | {"id": id})
                return id
            return db.execute(
                f"INSERT INTO pay_calendars ({', '.join(fields)}) VALUES ({', '.join(f'%({name})s' for name in fields)}) RETURNING id", details
            ).fetchone()["id"]
    except UniqueViolation:
        raise InputError(f"There's already a code {details['code']}.") from None


def delete(db: Connection, id: int) -> None:
    row = find(db, id)
    if len(rows(db)) == 1:
        raise InputError("Payroll needs at least one pay period code.")
    try:
        with db.transaction():
            db.execute("DELETE FROM pay_calendars WHERE id = %s", (id,))
    except ForeignKeyViolation:
        raise InputError(f"{row['code']} has people or pay runs. Make it inactive instead.") from None


def move_pay_day(db: Connection, id: int, first: date, pay_day: date | None) -> None:
    """Another pay day for one period, or the usual one again. It counts for the pay run that is started next."""
    settings = load_settings(db, id)
    period = check_first(settings, first)
    db.execute("DELETE FROM pay_calendar_days WHERE calendar_id = %s AND first = %s", (id, first))
    if pay_day is None or pay_day == period.last + timedelta(days=settings.pay_delay):
        return
    find_year(db, pay_day.year)
    if not period.first <= pay_day <= period.last + timedelta(days=45):
        raise InputError("Choose a pay day from the start of the period to 45 days after its end.")
    db.execute("INSERT INTO pay_calendar_days (calendar_id, first, pay_day) VALUES (%s, %s, %s)", (id, first, pay_day))


def assign(db: Connection, user_id: int, id: int, employee_ids: list[int], starts: date | None, today: date) -> None:
    """Give people a code from the start of one of its pay periods, or as soon as nothing is paid for."""
    code, settings, everyone = find(db, id), load_settings(db, id), people.load_employees(db)
    if not code["active"]:
        raise InputError(f"{code['code']} isn't active.")
    for employee_id in employee_ids:
        employee = everyone.get(employee_id)
        if not employee:
            raise InputError("Someone you chose isn't here any more. Reload the page.")
        paid, before = people.paid_through(db, employee_id), calendar_on(employee, starts or today)
        from_day = starts or _earliest(db, settings, employee, today)
        if paid and from_day <= paid:
            raise InputError(
                f"{employee['name']} is paid through {paid:%B %-d, %Y}. Choose a pay period that starts after that, "
                f"such as {_earliest(db, settings, employee, today):%B %-d, %Y}."
            )
        if from_day <= employee["hired"]:
            from_day = employee["hired"]
        else:
            check_first(settings, from_day)
        db.execute("DELETE FROM pay_employee_calendars WHERE employee_id = %s AND starts >= %s", (employee_id, from_day))
        now = [row for row in employee["calendars"] if row[0] < from_day]
        if now and now[0][1] == id:
            continue
        db.execute(
            "INSERT INTO pay_employee_calendars (employee_id, starts, calendar_id) VALUES (%s, %s, %s)", (employee_id, from_day, id)
        )
        # Open timecards from then on are other ones now.
        db.execute(
            "DELETE FROM pay_approvals WHERE employee_id = %s AND first >= %s", (employee_id, period_of(settings, from_day).first)
        )
        if before != id:
            old = next((known["code"] for known in rows(db) if known["id"] == before), "")
            people.note(db, user_id, employee_id, "pay", from_day, [["Pay period code", old, code["code"]]])
