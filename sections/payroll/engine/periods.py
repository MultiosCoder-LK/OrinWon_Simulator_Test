"""Pay periods, and the rules that time is counted by."""

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from psycopg import Connection

from orinwon.pages import InputError

PER_YEAR = {"weekly": 52, "biweekly": 26, "semimonthly": 24, "monthly": 12}


@dataclass(frozen=True)
class Settings:
    frequency: str = "biweekly"
    anchor: date = date(2026, 1, 5)
    pay_delay: int = 5
    week_start: int = 0
    rounding: int = 0
    weekly_overtime: Decimal = Decimal(40)
    daily_overtime: Decimal | None = None
    daily_double: Decimal | None = None
    seventh_day: bool = False
    bank_account_id: int | None = None

    @property
    def per_year(self) -> int:
        return PER_YEAR[self.frequency]


@dataclass(frozen=True)
class Period:
    first: date
    last: date
    pay_day: date


def load_settings(db: Connection) -> Settings:
    row = db.execute("SELECT * FROM pay_settings").fetchone()
    del row["id"]
    return Settings(**row)


def save_settings(db: Connection, new: Settings) -> None:
    old = load_settings(db)
    used = db.execute(
        "SELECT EXISTS (SELECT FROM pay_exports) OR EXISTS (SELECT FROM pay_runs WHERE status <> 'voided') AS used"
    ).fetchone()["used"]
    if used and (new.frequency, period_of(new, new.anchor).first) != (
        old.frequency,
        # The same periods can be counted from any of them.
        period_of(old, new.anchor).first,
    ):
        raise InputError("There are pay runs or exported time already, so the pay periods can't change.")
    if new.daily_double and new.daily_double <= (new.daily_overtime or 0):
        raise InputError("Double time has to start after overtime.")
    if new.bank_account_id is not None and not db.execute(
        "SELECT 1 FROM ledger_accounts WHERE id = %s AND type = 'bank' AND active", (new.bank_account_id,)
    ).fetchone():
        raise InputError("Choose a bank account that paychecks are paid from.")
    values = vars(new)
    db.execute(f"UPDATE pay_settings SET {', '.join(f'{name} = %({name})s' for name in values)}", values)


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
    return Period(first, last, last + timedelta(days=settings.pay_delay))


def periods_around(settings: Settings, day: date, before: int = 12, after: int = 1) -> list[Period]:
    """Newest first."""
    found = [period_of(settings, day)]
    for _ in range(after):
        found.insert(0, period_of(settings, found[0].last + timedelta(days=1)))
    for _ in range(before):
        found.append(period_of(settings, found[-1].first - timedelta(days=1)))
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
