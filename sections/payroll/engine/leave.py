"""Leave: the types that admins set up, what people earn and take of them, and what is left.

A balance isn't stored. It is worked out from the rules, the timecards and what admins
adjusted, so correcting a timecard always corrects the balance too. pay_leave_notes keeps
who changed what.
"""

from calendar import monthrange
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

from psycopg import Connection
from psycopg.errors import ForeignKeyViolation, UniqueViolation
from psycopg.types.json import Jsonb

from orinwon.pages import InputError

from . import paytypes, timecards
from .federal import ZERO
from .paycheck import CODES, order_of
from .people import find_employee, load_employees, rate_on, works_on
from .periods import Settings, calendar_on, days_of, every_settings, load_settings, period_of

CENT = Decimal("0.01")
METHODS = ("hours", "period", "year", "none")
# What a day of leave is for someone with a salary.
SALARY_DAY = 8 * 60
MOST_MONTHS = 720


@dataclass(frozen=True)
class Rule:
    starts: date
    method: str = "none"
    hours: Decimal = ZERO
    per_hours: Decimal = Decimal(30)
    # More after so many months of work: (months, hours), fewest first.
    steps: tuple[tuple[int, Decimal], ...] = ()
    most: Decimal | None = None
    carry: Decimal | None = None
    year_from: str = "calendar"
    prorate: bool = False
    wait_days: int = 0
    below: bool = False

    def earns(self, months: int) -> Decimal:
        """What someone earns after so many months of work."""
        return next((hours for after, hours in reversed(self.steps) if months >= after), self.hours)


@dataclass(frozen=True)
class Event:
    """Something that changed a balance."""

    day: date
    kind: str
    hours: Decimal
    note: str = ""
    user_id: int | None = None
    balance: Decimal = ZERO


# On the same day: what is lost at the end of a leave year, what a new one brings, then use, and what a period earned.
ORDER = ("lost", "granted", "adjusted", "taken", "earned")


# Types and their rules


def load_types(db: Connection) -> dict[str, dict]:
    """Every type by code, each with its rules, oldest first."""
    types = {row["id"]: row | {"rules": []} for row in db.execute("SELECT * FROM pay_leave_types ORDER BY id")}
    for row in db.execute("SELECT * FROM pay_leave_rules ORDER BY type_id, starts"):
        steps = tuple((int(step["months"]), Decimal(str(step["hours"]))) for step in row.pop("steps"))
        type_id, _ = row.pop("type_id"), row.pop("example")
        types[type_id]["rules"].append(Rule(**row, steps=steps))
    return {row["code"]: row for row in types.values()}


def pay_names(db: Connection) -> dict[str, str]:
    """What each kind of pay is called, in the order they are listed. Admins name the kinds of leave."""
    leave = {row["code"]: row["name"] for row in db.execute("SELECT code, name FROM pay_leave_types ORDER BY id")}
    names = {code: leave.get(code, kind.name) for code, kind in CODES.items()}
    everything = names | leave | paytypes.names(db)
    return {code: everything[code] for code in sorted(everything, key=order_of)}


def _number(hours: Decimal) -> str:
    return f"{hours:.2f}".rstrip("0").rstrip(".")


def in_words(rule: Rule | None) -> str:
    if not rule:
        return "No balance is kept"
    amount = _number(rule.hours)
    text = {
        "hours": f"{amount} h for every {_number(rule.per_hours)} h worked",
        "period": f"{amount} h each pay period",
        "year": f"{amount} h each year, on {'January 1' if rule.year_from == 'calendar' else 'the day they were hired'}",
        "none": "Only what an admin adds",
    }[rule.method]
    if rule.method != "none":
        text += "".join(f", {_number(hours)} h after {months} month{'' if months == 1 else 's'}" for months, hours in rule.steps)
    if rule.most is not None:
        text += f". Stops at {_number(rule.most)} h"
    if rule.carry is not None:
        what = f"Up to {_number(rule.carry)} h carries over" if rule.carry else "Nothing carries over"
        text += f". {what} into the next year" + (" of service" if rule.year_from == "hired" else "")
    if rule.wait_days:
        text += f". Can be taken after {rule.wait_days} days"
    if rule.below:
        text += ". Can go below zero"
    return text


def rule_on(rules: list[Rule], day: date) -> Rule | None:
    return next((rule for rule in reversed(rules) if rule.starts <= day), None)


def note(db: Connection, user_id: int | None, employee_id: int | None, action: str) -> None:
    db.execute("INSERT INTO pay_leave_notes (employee_id, user_id, action) VALUES (%s, %s, %s)", (employee_id, user_id, action))


def _find(db: Connection, code: str) -> dict:
    found = load_types(db).get(code)
    if not found:
        raise InputError("That kind of leave doesn't exist any more. Reload the page.")
    return found


def _is_used(db: Connection, code: str) -> bool:
    found = db.execute(
        "SELECT EXISTS (SELECT FROM pay_time_off WHERE code = %(code)s) OR EXISTS (SELECT FROM pay_export_lines WHERE code = %(code)s) "
        "OR EXISTS (SELECT FROM pay_check_lines WHERE part = 'pay' AND code = %(code)s) AS used",
        {"code": code},
    ).fetchone()
    return found["used"]


def save_type(
    db: Connection, user_id: int | None, code: str | None, name: str, paid: bool, active: bool, rule: Rule | None
) -> str:  # fmt: skip
    """Add a kind of leave or change one. Without a rule it has no balance."""
    before = _find(db, code) if code else None
    name = " ".join(name.split())
    if not name or len(name) > 30:
        raise InputError("Give the leave type a name of up to 30 characters.")
    if name.lower() in {kind.name.lower() for other, kind in CODES.items() if other not in ("PTO", "SICK", "HOL")}:
        raise InputError(f"{name} is another kind of pay already. Choose another name.")
    if before and paid != before["paid"] and _is_used(db, code):
        raise InputError(f"{before['name']} is on timecards, so whether it is paid can't change. Add another type instead.")
    if rule:
        _check(rule)
    try:
        with db.transaction():
            if before:
                db.execute("UPDATE pay_leave_types SET name = %s, paid = %s, active = %s WHERE code = %s", (name, paid, active, code))
            else:
                id = db.execute(
                    "INSERT INTO pay_leave_types (code, name, paid, active) VALUES ('', %s, %s, %s) RETURNING id", (name, paid, active)
                ).fetchone()["id"]
                code = f"L{id}"
                db.execute("UPDATE pay_leave_types SET code = %s WHERE id = %s", (code, id))
    except UniqueViolation:
        raise InputError(f"There's already a leave type named {name}.") from None
    if not before:
        note(db, user_id, None, f"Added {name}, {'paid' if paid else 'unpaid'}")
    else:
        if name != before["name"]:
            note(db, user_id, None, f"Renamed {before['name']} to {name}")
        if paid != before["paid"]:
            note(db, user_id, None, f"Made {name} {'paid' if paid else 'unpaid'}")
        if active != before["active"]:
            note(db, user_id, None, f"Made {name} {'active' if active else 'inactive'}")
    save_rule(db, user_id, load_types(db)[code], rule)
    return code


def _check(rule: Rule) -> None:
    if rule.method not in METHODS:
        raise InputError("Choose how the leave is earned.")
    if not date(2000, 1, 1) <= rule.starts <= date(2099, 12, 31):
        raise InputError("Choose a day from 2000 to 2099 for the rules to start.")
    if rule.method != "none" and not 0 < rule.hours <= 2_000:
        raise InputError("Enter how many hours are earned.")
    if rule.method == "hours" and not 0 < rule.per_hours <= 2_000:
        raise InputError("Enter for how many hours worked it is earned, such as 30.")
    months = [after for after, _ in rule.steps]
    if months != sorted(set(months)) or any(not 1 <= after <= MOST_MONTHS for after in months):
        raise InputError("List the months worked from 1 up, each once.")
    if any(not 0 < hours <= 2_000 for _, hours in rule.steps):
        raise InputError("Enter the hours that are earned after each number of months.")
    if rule.most is not None and not 0 < rule.most <= 9_999:
        raise InputError("Leave the most hours empty when there is no limit.")


def save_rule(db: Connection, user_id: int | None, type: dict, rule: Rule | None, example: bool = False) -> None:
    rules, name = type["rules"], type["name"]
    if not rule:
        if not rules:
            return
        if db.execute("SELECT 1 FROM pay_leave_adjustments WHERE type_id = %s LIMIT 1", (type["id"],)).fetchone():
            raise InputError(f"Admins adjusted balances of {name}, so it has to keep them. Make it inactive if nobody gets it any more.")
        db.execute("DELETE FROM pay_leave_rules WHERE type_id = %s", (type["id"],))
        note(db, user_id, None, f"Stopped keeping balances of {name}")
        return
    if rules:
        newest = rules[-1]
        same = replace(newest, starts=rule.starts) == rule
        if rule.starts < newest.starts and len(rules) > 1:
            raise InputError(f"The rules now started on {newest.starts:%B %-d, %Y}. Choose that day or a later one.")
        if same and rule.starts >= newest.starts:
            return
        if rule.starts <= newest.starts:
            db.execute("DELETE FROM pay_leave_rules WHERE type_id = %s AND starts = %s", (type["id"], newest.starts))
    values = {key: getattr(rule, key) for key in Rule.__dataclass_fields__} | {
        "type_id": type["id"], "example": example,
        "steps": Jsonb([{"months": months, "hours": float(hours)} for months, hours in rule.steps]),
    }  # fmt: skip
    db.execute(
        f"INSERT INTO pay_leave_rules ({', '.join(values)}) VALUES ({', '.join(f'%({key})s' for key in values)})", values
    )
    note(db, user_id, None, f"{name} from {rule.starts:%b %-d, %Y}: {in_words(rule)}")


def delete_type(db: Connection, user_id: int, code: str) -> None:
    type = _find(db, code)
    if _is_used(db, code):
        raise InputError(f"{type['name']} is on timecards, so it can't be deleted. Make it inactive instead.")
    try:
        with db.transaction():
            db.execute("DELETE FROM pay_leave_types WHERE id = %s", (type["id"],))
    except ForeignKeyViolation:
        raise InputError(f"Admins adjusted balances of {type['name']}, so it can't be deleted. Make it inactive instead.") from None
    note(db, user_id, None, f"Deleted {type['name']}")


# Working out balances


def months_worked(hired: date, day: date) -> int:
    """Full months from the hire date to a day. Someone hired on the 31st completes a shorter month on its last day."""
    due = min(hired.day, monthrange(day.year, day.month)[1])
    return max((day.year - hired.year) * 12 + day.month - hired.month - (day.day < due), 0)


def month_reached(hired: date, months: int) -> date:
    """The first day on which someone has worked so many months."""
    year, month = divmod(hired.year * 12 + hired.month - 1 + months, 12)
    return date(year, month + 1, min(hired.day, monthrange(year, month + 1)[1]))


def _anniversary(hired: date, year: int) -> date:
    try:
        return hired.replace(year=year)
    except ValueError:
        return date(year, 3, 1)  # Hired on February 29.


def _year_start(rule: Rule, hired: date, year: int) -> date:
    return date(year, 1, 1) if rule.year_from == "calendar" else _anniversary(hired, year)


def _left_of_year(rule: Rule, hired: date, day: date) -> Decimal:
    """The part of a leave year that is left on a day."""
    starts = [_year_start(rule, hired, year) for year in range(day.year - 1, day.year + 2)]
    begin, end = max(start for start in starts if start <= day), min(start for start in starts if start > day)
    return Decimal((end - day).days) / (end - begin).days


def _cents(hours: Decimal) -> Decimal:
    return hours.quantize(CENT, ROUND_HALF_UP)


@dataclass
class Person:
    """What someone's balances come from."""

    employee: dict
    # Minutes worked by day, and minutes of leave by day and code.
    worked: dict[date, int] = field(default_factory=dict)
    off: list[tuple[date, str, int]] = field(default_factory=list)
    adjustments: dict[int, list[Event]] = field(default_factory=dict)
    without: set[int] = field(default_factory=set)
    # By pay period code, for leave that is earned every pay period.
    settings: dict[int | None, Settings] = field(default_factory=dict)

    def worked_in(self, first: date, last: date) -> Decimal:
        """Hours worked. A salary counts as 8 hours each weekday, less the leave on it."""
        minutes = 0
        for day in days_of(first, last):
            if not works_on(self.employee, day):
                continue
            if rate_on(self.employee, day).kind == "salary":
                away = sum(length for when, _, length in self.off if when == day)
                minutes += max(SALARY_DAY - away, 0) if day.weekday() < 5 else 0
            else:
                minutes += self.worked.get(day, 0)
        return Decimal(minutes) / 60


def events_of(settings: Settings, person: Person, type: dict, until: date, earned_until: date | None = None) -> list[Event]:
    """Everything that changed one balance up to a day, in order, each with the balance after it.

    Leave that is on a timecard counts up to `until`, but nothing is earned after `earned_until`.
    """
    rules, employee = type["rules"], person.employee
    if not rules or type["id"] in person.without:
        return []
    hired = employee["hired"]
    start = max(rules[0].starts, hired)
    end = min(until, employee["ended"] or until, earned_until or until)

    def earned(rule: Rule, day: date, text: str) -> tuple[Decimal, str]:
        """The hours that the rule gives someone on a day, and why."""
        months = months_worked(hired, day)
        return rule.earns(months), f"{text}, after {months} month{'' if months == 1 else 's'} of work" if rule.steps else text

    found = [
        Event(day, "taken", -_cents(Decimal(minutes) / 60))
        for day, code, minutes in person.off if code == type["code"] and start <= day <= until
    ] + [event for event in person.adjustments.get(type["id"], []) if start <= event.day <= until]  # fmt: skip

    # Leave years
    begins = set()
    for year in range(start.year, end.year + 1):
        for by in ("calendar", "hired"):
            day = date(year, 1, 1) if by == "calendar" else _anniversary(hired, year)
            rule = rule_on(rules, day)
            if start < day <= end and rule and rule.year_from == by:
                begins.add(day)
                if rule.carry is not None:
                    found.append(Event(day, "lost", ZERO, "Not carried into the new year"))
                if rule.method == "year":
                    found.append(Event(day, "granted", *earned(rule, day, "For the year")))
    for before, rule in zip([None, *rules], rules):
        day = max(rule.starts, hired)
        over = rule_on(rules, day) is not rule
        if rule.method == "year" and not (before and before.method == "year") and start <= day <= end and day not in begins and not over:
            hours, text = earned(rule, day, "For the rest of the year" if rule.prorate else "For the first year")
            if rule.prorate:
                hours = _cents(hours * _left_of_year(rule, hired, day))
            found.append(Event(day, "granted", hours, text))

    # Pay periods
    settings_on = lambda day: person.settings.get(calendar_on(employee, day), settings)  # noqa: E731
    changes = [starts for starts, _ in employee.get("calendars", [])]
    period = period_of(settings_on(start), start)
    while period.first <= end:
        # Another pay period code ends a period early.
        full = min([period.last, *(day - timedelta(days=1) for day in changes if start < day <= period.last and day > period.first)])
        last = min(full, employee["ended"] or full)
        rule = rule_on(rules, last)
        if last <= end and rule and rule.method in ("hours", "period"):
            if rule.method == "hours":
                worked = person.worked_in(max(period.first, start), last)
                hours, text = earned(rule, last, f"For {_number(worked)} h worked")
                hours = (worked * hours / rule.per_hours).quantize(CENT, ROUND_CEILING)
            else:
                hours, text = earned(rule, last, "For the pay period")
                hours = hours if works_on(employee, full) else ZERO
            if hours:
                found.append(Event(last, "earned", hours, text))
        period = period_of(settings_on(full + timedelta(days=1)), full + timedelta(days=1))

    found.sort(key=lambda event: (event.day, ORDER.index(event.kind)))
    balance, events = ZERO, []
    for event in found:
        rule = rule_on(rules, event.day)
        if event.kind == "lost":
            event = replace(event, hours=-max(balance - rule.carry, ZERO))
            if not event.hours:
                continue
        elif event.kind in ("granted", "earned") and rule.most is not None:
            room = max(rule.most - balance, ZERO)
            if event.hours > room:
                event = replace(event, hours=room, note=f"{event.note}, up to the limit of {_number(rule.most)} h")
        balance += event.hours
        events.append(replace(event, balance=balance))
    return events


def load_people(db: Connection, settings: Settings, employees: Iterable[dict], types: dict[str, dict]) -> dict[int, Person]:
    every = every_settings(db)
    people = {employee["id"]: Person(employee, settings=every) for employee in employees}
    starts = [type["rules"][0].starts for type in types.values() if type["rules"]]
    if not people or not starts:
        return people
    values = {"ids": list(people), "from": min(starts)}
    for shift in db.execute(
        "SELECT employee_id, starts, stops FROM pay_shifts WHERE employee_id = ANY(%(ids)s) AND starts >= %(from)s", values
    ):
        worked, day = people[shift["employee_id"]].worked, shift["starts"].date()
        worked[day] = worked.get(day, 0) + timecards.minutes_of(shift, settings)
    for row in db.execute(
        "SELECT employee_id, day, code, minutes FROM pay_time_off WHERE employee_id = ANY(%(ids)s) AND day >= %(from)s ORDER BY day, id",
        values,
    ):
        people[row["employee_id"]].off.append((row["day"], row["code"], row["minutes"]))
    for row in db.execute("SELECT * FROM pay_leave_adjustments WHERE employee_id = ANY(%(ids)s) ORDER BY id", values):
        event = Event(row["day"], "adjusted", row["hours"], row["reason"], row["user_id"])
        people[row["employee_id"]].adjustments.setdefault(row["type_id"], []).append(event)
    for row in db.execute("SELECT * FROM pay_leave_without WHERE employee_id = ANY(%(ids)s)", values):
        people[row["employee_id"]].without.add(row["type_id"])
    return people


def _last_planned(person: Person, *days: date) -> date:
    return max([*days, *(day for day, *_ in person.off)])


def _summary(settings: Settings, person: Person, type: dict, first: date, last: date, today: date) -> dict | None:
    """One balance for a period: what there was, what it earned and used, and what is left."""
    rules, hired = type["rules"], person.employee["hired"]
    if not rules or rules[0].starts > last or type["id"] in person.without:
        return None
    ahead = _last_planned(person, last)
    events = events_of(settings, person, type, ahead, max(today, first - timedelta(days=1)))
    inside = [event for event in events if first <= event.day <= last]

    def add(of: Iterable[Event], *kinds: str) -> Decimal:
        return sum((event.hours for event in of if not kinds or event.kind in kinds), ZERO)

    before = add(event for event in events if event.day < first)
    balance = before + add(inside)
    if not type["active"] and not balance and not inside:
        return None
    usable = hired + timedelta(days=(rule_on(rules, last) or rules[0]).wait_days)
    return {
        "code": type["code"], "name": type["name"], "before": before, "earned": add(inside, "earned", "granted"),
        "taken": -add(inside, "taken"), "adjusted": add(inside, "adjusted", "lost"), "balance": balance,
        # Leave that is entered already for later days.
        "planned": -add((event for event in events if event.day > last), "taken"),
        "usable_from": usable if usable > last else None,
    }  # fmt: skip


def summaries(
    db: Connection, settings: Settings, employees: Iterable[dict], first: date, last: date, today: date
) -> dict[int, list[dict]]:  # fmt: skip
    types = load_types(db)
    found = {}
    for id, person in load_people(db, settings, employees, types).items():
        rows = (_summary(settings, person, type, first, last, today) for type in types.values())
        found[id] = [row for row in rows if row]
    return found


def on_statement(db: Connection, settings: Settings, employees: Iterable[dict], first: date, last: date) -> dict[int, list[dict]]:
    """What pay statements keep of the balances at the end of a pay period."""
    keys = ("name", "earned", "taken", "balance")
    return {
        id: [{key: row[key] if key == "name" else float(row[key]) for key in keys} for row in rows]
        for id, rows in summaries(db, settings, employees, first, last, last).items()
    }


# Changes to a timecard


def standing(db: Connection, settings: Settings, employee: dict, last: date) -> dict[str, Decimal]:
    """Each balance at the end of a day, for comparing before and after a change."""
    return {row["code"]: row["balance"] for row in summaries(db, settings, [employee], last, last, last)[employee["id"]]}


def check_time_off(
    db: Connection, settings: Settings, employee: dict, day: date, before: dict[str, int], after: dict[str, int], today: date
) -> None:  # fmt: skip
    """Refuse leave that someone can't take. The timecard has it already when this is called."""
    types = load_types(db)
    person = load_people(db, settings, [employee], types)[employee["id"]]
    for code, minutes in after.items():
        type = types[code]
        rule = rule_on(type["rules"], day)
        if minutes <= before.get(code, 0):
            continue
        if type["id"] in person.without:
            raise InputError(f"{employee['name']} doesn't get {type['name']}. An admin can change that under Leave.")
        if not rule:
            continue
        usable = employee["hired"] + timedelta(days=rule.wait_days)
        if day < usable:
            raise InputError(f"{employee['name']} can take {type['name']} from {usable:%B %-d, %Y}.")
        if rule.below:
            continue
        events = events_of(settings, person, type, _last_planned(person, day, today))
        least = min((event.balance for event in events if event.day >= day), default=ZERO)
        if least < 0:
            left = max(least + Decimal(minutes - before.get(code, 0)) / 60, ZERO)
            raise InputError(
                f"{employee['name']} has {left:.2f} h of {type['name']} left for {day:%B %-d, %Y}, and this takes more. "
                "Adjust the balance under Leave, or let this type go below zero."
            )


def note_change(
    db: Connection, user_id: int | None, settings: Settings, employee: dict, day: date, last: date, off: tuple[dict, dict],
    old: dict[str, Decimal], reason: str,
) -> None:  # fmt: skip
    """Keep what a change to a timecard did to the balances."""
    names, now = pay_names(db), standing(db, settings, employee, last)
    for code in names:
        before, after = (Decimal(side.get(code, 0)) / 60 for side in off)
        moved = old.get(code, ZERO) != now.get(code, ZERO)
        # Hours of an open timecard come and go. Only once they were exported does their effect on what was earned matter.
        if before == after and not (moved and reason):
            continue
        text = f"{names[code]} on {day:%b %-d, %Y}: "
        text += f"{before:.2f} h to {after:.2f} h" if before != after else "hours worked changed"
        if moved:
            text += f". Balance on {last:%b %-d, %Y} went from {old.get(code, ZERO):.2f} h to {now.get(code, ZERO):.2f} h"
        note(db, user_id, employee["id"], text + (f". Reason: {reason}" if reason else ""))


# What admins do for one person


def adjust(
    db: Connection, user_id: int, employee_id: int, code: str, day: date, how: str, hours: Decimal, reason: str, today: date
) -> None:  # fmt: skip
    """Add to a balance, take off, or set it to what it should be at the end of a day."""
    employee, type, settings = find_employee(db, employee_id), _find(db, code), load_settings(db)
    person = load_people(db, settings, [employee], load_types(db))[employee_id]
    reason = " ".join(reason.split())
    if not type["rules"] or type["id"] in person.without:
        raise InputError(f"{employee['name']} has no balance of {type['name']}.")
    start = max(type["rules"][0].starts, employee["hired"])
    if day < start:
        raise InputError(f"The balance of {type['name']} starts on {start:%B %-d, %Y}. Choose that day or a later one.")
    if day > today:
        raise InputError("Choose today or an earlier day.")
    if not reason:
        raise InputError("Enter a reason, such as Balance from the old system.")
    if how == "set":
        events = [event for event in events_of(settings, person, type, day) if event.day <= day]
        change = hours - (events[-1].balance if events else ZERO)
    else:
        change = hours if how == "add" else -hours
    if not change:
        raise InputError("That is the balance already." if how == "set" else "Enter how many hours.")
    if abs(change) > 9_999:
        raise InputError("That is too many hours.")
    db.execute(
        "INSERT INTO pay_leave_adjustments (employee_id, type_id, day, hours, reason, user_id) VALUES (%s, %s, %s, %s, %s, %s)",
        (employee_id, type["id"], day, change, reason, user_id),
    )
    what = f"{'Added' if change > 0 else 'Took off'} {abs(change):.2f} h of {type['name']} on {day:%b %-d, %Y}"
    what += f", which set the balance to {hours:.2f} h" if how == "set" else ""
    note(db, user_id, employee_id, f"{what}. Reason: {reason}")


def set_gets(db: Connection, user_id: int, employee_id: int, code: str, gets: bool) -> None:
    find_employee(db, employee_id)
    type = _find(db, code)
    if gets:
        done = db.execute("DELETE FROM pay_leave_without WHERE employee_id = %s AND type_id = %s", (employee_id, type["id"]))
    else:
        done = db.execute(
            "INSERT INTO pay_leave_without (employee_id, type_id) VALUES (%s, %s) ON CONFLICT DO NOTHING", (employee_id, type["id"])
        )
    if done.rowcount:
        note(db, user_id, employee_id, f"{'Gets' if gets else 'No longer gets'} {type['name']}")


# What the screens show


def _notes(db: Connection, names: dict[int, str], where: str, values: tuple) -> list[dict]:
    rows = db.execute(f"SELECT at, user_id, action FROM pay_leave_notes WHERE {where} ORDER BY id DESC LIMIT 500", values)
    return [{"at": row["at"], "who": names.get(row["user_id"], "Someone who has left"), "action": row["action"]} for row in rows]


def overview(db: Connection, today: date, names: dict[int, str]) -> dict:
    """The types, and everyone's balances now."""
    settings, types = load_settings(db), load_types(db)
    employees = [employee for employee in load_employees(db).values() if works_on(employee, today) or employee["hired"] > today]
    balances = summaries(db, settings, employees, today, today, today)
    return {
        "types": [
            {key: type[key] for key in ("code", "name", "paid", "active")}
            | {
                "summary": in_words(rule_on(type["rules"], today) or next(iter(type["rules"]), None)),
                "rules": [vars(rule) | {"words": in_words(rule)} for rule in reversed(type["rules"])],
                "is_used": _is_used(db, type["code"]),
            }
            for type in types.values()
        ],
        "people": [
            {"id": employee["id"], "name": employee["name"], "number": employee["number"], "balances": balances[employee["id"]]}
            for employee in employees
        ],
        "notes": _notes(db, names, "employee_id IS NULL", ()),
    }


def of_person(db: Connection, employee: dict, today: date, names: dict[int, str], with_notes: bool = True) -> dict:
    """One person's balances, and how each came about."""
    settings, types = load_settings(db), load_types(db)
    person = load_people(db, settings, [employee], types)[employee["id"]]
    until, found = _last_planned(person, today), []
    months = months_worked(employee["hired"], min(today, employee["ended"] or today))
    for type in types.values():
        now = _summary(settings, person, type, today, today, today)
        if not now:
            continue
        events, rule = events_of(settings, person, type, until, today), rule_on(type["rules"], today)
        step = next((step for step in rule.steps if step[0] > months), None) if rule and rule.method != "none" else None
        found.append(
            {key: now[key] for key in ("code", "name", "balance", "planned", "usable_from")}
            | {
                "words": in_words(rule),
                # What they earn now, and when that goes up.
                "rate": in_words(replace(rule, hours=rule.earns(months), steps=(), most=None, carry=None, wait_days=0, below=False))
                if rule and rule.method != "none" else "",
                "next": step and {"months": step[0], "hours": step[1], "day": month_reached(employee["hired"], step[0])},
                "events": [
                    {key: getattr(event, key) for key in ("day", "kind", "hours", "note", "balance")}
                    | {"who": names.get(event.user_id, "Someone who has left") if event.kind == "adjusted" and with_notes else ""}
                    for event in reversed(events)
                ],
            }
        )
    return {
        "employee": {key: employee[key] for key in ("id", "name", "number", "hired")},
        "months": months,
        "balances": found,
        "types": [
            {"code": type["code"], "name": type["name"], "gets": type["id"] not in person.without}
            for type in types.values() if type["active"]
        ],
        "notes": _notes(db, names, "employee_id = %s", (employee["id"],)) if with_notes else [],
    }  # fmt: skip


def table(db: Connection, today: date) -> tuple[list[str], list]:
    """Everyone's balances, to download."""
    settings = load_settings(db)
    employees = [employee for employee in load_employees(db).values() if works_on(employee, today)]
    rows = []
    for employee in employees:
        for row in summaries(db, settings, [employee], date(today.year, 1, 1), today, today)[employee["id"]]:
            hours = (row[key] for key in ("before", "earned", "taken", "adjusted", "balance", "planned"))
            rows.append(([employee["name"], str(employee["number"]), row["name"], *hours], 0, False))
    return ["Employee", "Number", "Leave", "Start of the year", "Earned", "Taken", "Adjusted", "Balance", "Entered for later"], rows
