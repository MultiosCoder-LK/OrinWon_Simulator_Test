"""Pay periods, and the rules that time is counted by."""

import calendar
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal

from psycopg import Connection

from orinwon.pages import InputError

PER_YEAR = {"weekly": 52, "biweekly": 26, "semimonthly": 24, "monthly": 12}


@dataclass(frozen=True)
class Settings:
    """How time is counted, which is the same for everyone, and the pay periods of one code."""

    week_start: int = 0
    rounding: int = 0
    weekly_overtime: Decimal = Decimal(40)
    daily_overtime: Decimal | None = None
    daily_double: Decimal | None = None
    seventh_day: bool = False
    bank_account_id: int | None = None
    # The pay period code. Its pay days that an admin moved are by the first day of their period.
    calendar_id: int | None = None
    frequency: str = "biweekly"
    anchor: date = date(2026, 1, 5)
    pay_delay: int = 5
    pay_days: Mapping[date, date] = field(default_factory=dict)

    @property
    def per_year(self) -> int:
        return PER_YEAR[self.frequency]


COUNTING = ("week_start", "rounding", "weekly_overtime", "daily_overtime", "daily_double", "seventh_day", "bank_account_id")


@dataclass(frozen=True)
class Period:
    first: date
    last: date
    pay_day: date


def every_settings(db: Connection) -> dict[int, Settings]:
    """The settings with each pay period code, the oldest code first."""
    shared = db.execute("SELECT * FROM pay_settings").fetchone()
    del shared["id"]
    moved: dict[int, dict[date, date]] = {}
    for row in db.execute("SELECT * FROM pay_calendar_days"):
        moved.setdefault(row["calendar_id"], {})[row["first"]] = row["pay_day"]
    return {
        row["id"]: Settings(
            **shared, calendar_id=row["id"], frequency=row["frequency"], anchor=row["anchor"], pay_delay=row["pay_delay"],
            pay_days=moved.get(row["id"], {}),
        )
        for row in db.execute("SELECT * FROM pay_calendars ORDER BY NOT active, id")
    }  # fmt: skip


def load_settings(db: Connection, calendar_id: int | None = None) -> Settings:
    """With one pay period code, or the first one, for what doesn't depend on it."""
    found = every_settings(db)
    if calendar_id is None:
        return next(iter(found.values()))
    if calendar_id not in found:
        raise InputError("That pay period code doesn't exist any more. Reload the page.")
    return found[calendar_id]


def settings_of(db: Connection, employee: dict, day: date) -> Settings:
    """With the pay period code that someone has on a day."""
    return load_settings(db, calendar_on(employee, day))


def calendar_on(employee: dict, day: date) -> int | None:
    """The first code also counts for anything before it. The same as the function pay_calendar_on in the database."""
    calendars = employee.get("calendars") or [(day, None)]
    return next((id for starts, id in calendars if starts <= day), calendars[-1][1])


def is_on(employee: dict, settings: Settings, day: date) -> bool:
    """Whether a day of someone's belongs to the pay periods of this code."""
    return settings.calendar_id is None or calendar_on(employee, day) == settings.calendar_id


def save_settings(db: Connection, new: dict) -> None:
    if new["daily_double"] and new["daily_double"] <= (new["daily_overtime"] or 0):
        raise InputError("Double time has to start after overtime.")
    if new["bank_account_id"] is not None and not db.execute(
        "SELECT 1 FROM ledger_accounts WHERE id = %s AND type = 'bank' AND active", (new["bank_account_id"],)
    ).fetchone():
        raise InputError("Choose a bank account that paychecks are paid from.")
    db.execute(f"UPDATE pay_settings SET {', '.join(f'{name} = %({name})s' for name in COUNTING)}", new)


def period_of(settings: Settings, day: date) -> Period:
    """The pay period that a day is in."""
    if not 2000 <= day.year <= 2099:
        raise InputError("Choose a date from 2000 to 2099.")
    if settings.frequency in ("weekly", "biweekly"):
        length = 7 if settings.frequency == "weekly" else 14
        first = day - timedelta(days=(day - settings.anchor).days % length)
        last = first + timedelta(days=length - 1)
    else:
        end = day.replace(day=calendar.monthrange(day.year, day.month)[1])
        first, last = day.replace(day=1), end
        if settings.frequency == "semimonthly":
            first, last = (first, day.replace(day=15)) if day.day <= 15 else (day.replace(day=16), end)
    return Period(first, last, settings.pay_days.get(first, last + timedelta(days=settings.pay_delay)))


def periods_around(settings: Settings, day: date, before: int = 12, after: int = 1) -> list[Period]:
    """Newest first."""
    found = [period_of(settings, day)]
    for _ in range(after):
        found.insert(0, period_of(settings, found[0].last + timedelta(days=1)))
    for _ in range(before):
        found.append(period_of(settings, found[-1].first - timedelta(days=1)))
    return found


def own_periods(every: Mapping[int, Settings], employee: dict, day: date, before: int = 12, after: int = 1) -> list[Period]:
    """Someone's own pay periods, newest first. One ends early where another pay period code starts."""

    def at(when: date) -> Period:
        period = period_of(every[calendar_on(employee, when)], when)
        change = min((starts for starts, _ in employee["calendars"][:-1] if when < starts <= period.last), default=None)
        return replace(period, last=change - timedelta(days=1)) if change else period

    found = [at(day)]
    for _ in range(after):
        found.insert(0, at(found[0].last + timedelta(days=1)))
    for _ in range(before):
        found.append(at(found[-1].first - timedelta(days=1)))
    return found


def check_first(settings: Settings, first: date) -> Period:
    period = period_of(settings, first)
    if period.first != first:
        raise InputError("No pay period starts on that day.")
    return period


def workweek(settings: Settings, day: date) -> date:
    """The first day of the workweek that a day is in."""
    return day - timedelta(days=(day.weekday() - settings.week_start) % 7)


def days_of(first: date, last: date) -> list[date]:
    return [first + timedelta(days=count) for count in range((last - first).days + 1)]
