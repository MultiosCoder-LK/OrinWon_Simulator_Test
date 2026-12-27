"""Pay types: what admins pay on top of, or instead of, the usual rate for some hours.

There are two ways a type pays, which federal overtime rules treat differently:

- Added pay, such as a night differential or hazard pay. Hours count towards overtime as usual, and the added
  pay raises the rate that overtime is worked out on (29 CFR 778.207).
- A rate of at least time and a half for weekends, holidays or rest days. It counts as overtime pay already, so
  those hours don't lead to more of it, and don't raise the overtime rate of other hours (29 CFR 778.203).
"""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from psycopg import Connection
from psycopg.errors import ForeignKeyViolation, UniqueViolation

from orinwon.pages import InputError

from .paycheck import CODES, ON_ADDED

KINDS = {
    "shift": "Shift differential", "hazard": "Hazard pay", "weekend": "Weekend or rest day", "double": "Double time or holiday",
}  # fmt: skip
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
# Those that federal rules let count as overtime pay, when they pay at least time and a half.
SPECIAL = ("weekend", "double")
ENOUGH = Decimal("1.5")
CENT_PARTS = Decimal("0.0001")
DAY = timedelta(days=1)


@dataclass(frozen=True)
class Rule:
    """How a type pays from a day on."""

    starts: date
    how: str
    value: Decimal
    automatic: bool = False
    weekdays: tuple[int, ...] = ()
    from_time: time | None = None
    to_time: time | None = None
    whole_shift: bool = False
    on_overtime: bool = True
    agreements: tuple[int, ...] = ()
    type_id: int = 0
    kind: str = "shift"

    @property
    def times(self) -> Decimal | None:
        """How many times the usual rate it pays, if that takes the place of overtime."""
        if self.kind not in SPECIAL or self.how == "amount":
            return None
        times = self.value if self.how == "times" else 1 + self.value / 100
        return times if times >= ENOUGH else None

    @property
    def code(self) -> str:
        """What its lines are saved as. Added pay has a + because its hours are on another line already."""
        return f"{'*' if self.times else '+'}{self.type_id}"

    def added(self, rate: Decimal) -> Decimal:
        """What it adds to an hour's pay."""
        each = self.value if self.how == "amount" else rate * (self.value / 100 if self.how == "percent" else self.value - 1)
        return each.quantize(CENT_PARTS)

    def paid(self, rate: Decimal) -> Decimal:
        """What an hour pays in all, for a type that takes the place of overtime."""
        return (rate * self.times).quantize(CENT_PARTS)


@dataclass(frozen=True)
class Stretch:
    """Minutes of a shift that all have the same types."""

    minutes: int
    rules: tuple[Rule, ...] = ()

    @property
    def special(self) -> Rule | None:
        """Only the highest of several counts."""
        return max((rule for rule in self.rules if rule.times), key=lambda rule: rule.times, default=None)

    @property
    def added(self) -> tuple[Rule, ...]:
        return tuple(rule for rule in self.rules if not rule.times)


# Finding the hours


def _windows(rule: Rule, first: date, last: date) -> Iterable[tuple[datetime, datetime]]:
    """When it is paid. A night counts for the weekday it begins on."""
    day = first - DAY
    while day <= last:
        if not rule.weekdays or day.weekday() in rule.weekdays:
            begins = datetime.combine(day, rule.from_time or time())
            ends = datetime.combine(day, rule.to_time or time())
            yield begins, ends if ends > begins else ends + DAY
        day += DAY


def _inside(rule: Rule, starts: datetime, stops: datetime) -> list[tuple[datetime, datetime]]:
    cut = ((max(starts, begins), min(stops, ends)) for begins, ends in _windows(rule, starts.date(), stops.date()))
    return [(begins, ends) for begins, ends in cut if begins < ends]


def _minutes(spans: Iterable[tuple[datetime, datetime]]) -> int:
    return sum(int((stops - starts).total_seconds()) // 60 for starts, stops in spans)


def stretches(day: list[tuple[datetime, datetime]], automatic: list[Rule], chosen: list[list[Rule]]) -> list[list[Stretch]]:
    """The shifts that someone started on one day, each divided where its types change.

    chosen are the types that an admin picked for each shift.
    """
    whole = [
        rule for rule in automatic if rule.whole_shift
        and 2 * sum(_minutes(_inside(rule, *span)) for span in day) > _minutes(day)
    ]  # fmt: skip
    parts = [rule for rule in automatic if not rule.whole_shift]
    found = []
    for (starts, stops), picked in zip(day, chosen):
        always = {rule.type_id: rule for rule in [*whole, *picked]}
        spans = [(rule, _inside(rule, starts, stops)) for rule in parts if rule.type_id not in always]
        edges = sorted({starts, stops, *(edge for _, inside in spans for span in inside for edge in span)})
        shift = []
        for begins, ends in zip(edges, edges[1:]):
            now = [rule for rule, inside in spans if any(one <= begins and ends <= other for one, other in inside)]
            rules = tuple(sorted([*always.values(), *now], key=lambda rule: rule.type_id))
            shift.append(Stretch(_minutes([(begins, ends)]), rules))
        found.append(shift)
    return found


# The types, and who gets them


def load(db: Connection) -> dict[int, dict]:
    """Every type by id, each with its rules, oldest first."""
    types = {row["id"]: row | {"rules": []} for row in db.execute("SELECT * FROM pay_types ORDER BY name")}
    agreements: dict[tuple[int, date], list[int]] = {}
    for row in db.execute("SELECT * FROM pay_type_agreements ORDER BY agreement_id"):
        agreements.setdefault((row["type_id"], row["starts"]), []).append(row["agreement_id"])
    for row in db.execute("SELECT * FROM pay_type_rules ORDER BY type_id, starts").fetchall():
        type = types[row["type_id"]]
        who = tuple(agreements.get((row["type_id"], row["starts"]), ()))
        type["rules"].append(Rule(**row | {"weekdays": tuple(row["weekdays"])}, agreements=who, kind=type["kind"]))
    return types


def names(db: Connection) -> dict[str, str]:
    """What the lines of pay types are called."""
    found = {f"{sign}{row['id']}": row["name"] for row in db.execute("SELECT id, name FROM pay_types ORDER BY name").fetchall() for sign in "+*"}
    return found | {ON_ADDED: CODES[ON_ADDED].name}


def rule_on(type: dict, day: date) -> Rule | None:
    if type["ends"] and day > type["ends"]:
        return None
    return next((rule for rule in reversed(type["rules"]) if rule.starts <= day), None)


class Applied:
    """Who gets which types on which day."""

    def __init__(self, db: Connection) -> None:
        self.types = load(db)
        self.under: dict[int, list[dict]] = {}
        if self.types:
            for row in db.execute("SELECT * FROM hr_memberships ORDER BY starts DESC"):
                self.under.setdefault(row["employee_id"], []).append(row)

    def _agreements(self, employee_id: int, day: date) -> set[int]:
        rows = self.under.get(employee_id, [])
        # The first one also counts for anything before it, as with pay.
        row = next((row for row in rows if row["starts"] <= day), rows[-1] if rows else None)
        return {row["union_id"], row["sca_id"]} if row else set()

    def rules(self, employee_id: int, day: date) -> list[Rule]:
        found = [rule for type in self.types.values() if (rule := rule_on(type, day))]
        under = self._agreements(employee_id, day) if found else set()
        return [rule for rule in found if not rule.agreements or under & set(rule.agreements)]

    def chosen(self, ids: Iterable[int], day: date) -> list[Rule]:
        """What an admin picked is paid, also when someone's agreement was corrected since."""
        return [rule for id in ids if (rule := rule_on(self.types[id], day))]

    def to_choose(self, employee_id: int, day: date) -> list[dict]:
        return [
            {"id": rule.type_id, "name": self.types[rule.type_id]["name"]}
            for rule in self.rules(employee_id, day) if not rule.automatic
        ]  # fmt: skip


# Changing them


def _hours(moment: time) -> str:
    return f"{moment:%-I:%M %p}".replace(":00", "")


def in_words(rule: Rule, agreements: dict[int, str]) -> str:
    value = f"{rule.value.normalize():f}"
    pays = {"percent": f"{value}% more", "amount": f"${rule.value:,.2f} more an hour", "times": f"{value} times the usual rate"}[rule.how]
    if rule.how == "amount" and rule.value != rule.value.quantize(Decimal("0.01")):
        pays = f"${value} more an hour"
    if rule.automatic:
        days = " and ".join(WEEKDAYS[day] for day in rule.weekdays) if len(rule.weekdays) < 3 else ", ".join(WEEKDAYS[day][:3] for day in rule.weekdays)
        when = f"on {days}" if rule.weekdays else ""
        if rule.from_time:
            clock = f"{_hours(rule.from_time)} to {_hours(rule.to_time)}"
            when = f"{when} from {clock}".strip()
            when += ", for the whole shift if most of it is then" if rule.whole_shift else ""
        elif rule.whole_shift and rule.weekdays:
            when += ", for the whole shift if most of it is then"
        when = when or "for every hour"
    else:
        when = "when it is chosen for a shift"
    words = f"{pays} {when}"
    if not rule.times and not rule.on_overtime:
        words += ", not on overtime"
    who = ", ".join(agreements.get(id, "?") for id in rule.agreements)
    return f"{words}. For {who or 'everyone paid by the hour'}"


def _agreement_names(db: Connection) -> dict[int, str]:
    return {row["id"]: row["name"] for row in db.execute("SELECT id, name FROM hr_agreements ORDER BY kind DESC, name")}


def _note(db: Connection, user_id: int | None, action: str) -> None:
    db.execute("INSERT INTO pay_type_notes (user_id, action) VALUES (%s, %s)", (user_id, action))


def _is_used(db: Connection, id: int) -> bool:
    codes = [f"+{id}", f"*{id}"]
    return db.execute(
        "SELECT EXISTS (SELECT FROM pay_shift_types WHERE type_id = %(id)s) OR EXISTS (SELECT FROM pay_export_lines WHERE code = ANY(%(codes)s)) "
        "OR EXISTS (SELECT FROM pay_check_lines WHERE part = 'pay' AND code = ANY(%(codes)s)) AS used",
        {"id": id, "codes": codes},
    ).fetchone()["used"]


def _find(db: Connection, id: int) -> dict:
    found = load(db).get(id)
    if not found:
        raise InputError("That pay type doesn't exist any more. Reload the page.")
    return found


def _exported(db: Connection) -> date | None:
    return db.execute("SELECT max(last) AS last FROM pay_exports").fetchone()["last"]


def _check(db: Connection, rule: Rule, before: dict | None) -> None:
    if not date(2000, 1, 1) <= rule.starts <= date(2099, 12, 31):
        raise InputError("Choose a day from 2000 to 2099 for it to start.")
    if rule.how == "times" and not 1 < rule.value <= 5:
        raise InputError("Enter how many times the usual rate it pays, such as 1.5 or 2.")
    if rule.how == "percent" and not 0 < rule.value <= 400:
        raise InputError("Enter the percentage that it adds, such as 10.")
    if rule.how == "amount" and not 0 < rule.value <= 1_000:
        raise InputError("Enter the dollars that it adds to an hour, such as 1.50.")
    if (rule.from_time is None) != (rule.to_time is None):
        raise InputError("Enter both times, or neither for the whole day.")
    if rule.from_time and rule.from_time == rule.to_time:
        raise InputError("The two times are the same. Leave both empty for the whole day.")
    known = {row["id"]: row for row in db.execute("SELECT id, active FROM hr_agreements")}
    kept = {id for old in (before["rules"] if before else []) for id in old.agreements}
    if any(id not in known or not (known[id]["active"] or id in kept) for id in rule.agreements):
        raise InputError("Choose the agreements from the list.")


def save(db: Connection, user_id: int | None, id: int | None, name: str, kind: str, ends: date | None, rule: Rule) -> int:
    """Add a type or change one. Time that was exported stays as it was paid, so changes start after it."""
    before = _find(db, id) if id else None
    name = " ".join(name.split())
    if not name or len(name) > 28:
        raise InputError("Give the pay type a name of up to 28 characters.")
    taken = {code.name.lower() for code in CODES.values()} | {
        row["name"].lower() for row in db.execute("SELECT name FROM pay_leave_types")
    }  # fmt: skip
    if name.lower() in taken:
        raise InputError(f"{name} is another kind of pay already. Choose another name, such as {name} (union).")
    if kind not in KINDS:
        raise InputError("Choose what it is for.")
    if before and kind != before["kind"] and _is_used(db, id):
        raise InputError(f"{before['name']} is on timecards, so what it is for can't change. Add another type instead.")
    if not rule.automatic:
        # Which days and times it is for only matters when timekeeping finds them.
        rule = replace(rule, weekdays=(), from_time=None, to_time=None, whole_shift=False)
    rule = replace(rule, weekdays=tuple(sorted(set(rule.weekdays))), agreements=tuple(sorted(set(rule.agreements))), type_id=id or 0, kind=kind)
    if len(rule.weekdays) == 7:
        rule = replace(rule, weekdays=())
    _check(db, rule, before)
    exported = _exported(db)
    rules = before["rules"] if before else []
    newest = rules[-1] if rules else None
    changes = not newest or replace(newest, kind=kind) != rule
    if changes:
        if newest and rule.starts < newest.starts and len(rules) > 1:
            raise InputError(f"The rules now started on {newest.starts:%B %-d, %Y}. Choose that day or a later one.")
        # A rule that is replaced must not have been paid by either.
        if exported and min(rule.starts, newest.starts if newest and rule.starts <= newest.starts else rule.starts) <= exported:
            raise InputError(f"Time through {exported:%B %-d, %Y} is exported, so it has to start after that.")
    _check_ends(db, before, ends, rule, exported)
    try:
        with db.transaction():
            if before:
                db.execute("UPDATE pay_types SET name = %s, kind = %s, ends = %s WHERE id = %s", (name, kind, ends, id))
            else:
                id = db.execute("INSERT INTO pay_types (name, kind, ends) VALUES (%s, %s, %s) RETURNING id", (name, kind, ends)).fetchone()["id"]
    except UniqueViolation:
        raise InputError(f"There's already a pay type named {name}.") from None
    if not before:
        _note(db, user_id, f"Added {name}, {KINDS[kind].lower()}")
    else:
        if name != before["name"]:
            _note(db, user_id, f"Renamed {before['name']} to {name}")
        if kind != before["kind"]:
            _note(db, user_id, f"{name} is for {KINDS[kind].lower()} now")
    if ends != (before["ends"] if before else None):
        _note(db, user_id, f"{name} is paid through {ends:%b %-d, %Y}" if ends else f"{name} goes on without a last day")
    if changes:
        if newest and rule.starts <= newest.starts:
            db.execute("DELETE FROM pay_type_rules WHERE type_id = %s AND starts = %s", (id, newest.starts))
        fields = ("starts", "how", "value", "automatic", "from_time", "to_time", "whole_shift", "on_overtime")
        values = {field: getattr(rule, field) for field in fields} | {"type_id": id, "weekdays": list(rule.weekdays)}
        db.execute(f"INSERT INTO pay_type_rules ({', '.join(values)}) VALUES ({', '.join(f'%({key})s' for key in values)})", values)
        for agreement in rule.agreements:
            db.execute("INSERT INTO pay_type_agreements (type_id, starts, agreement_id) VALUES (%s, %s, %s)", (id, rule.starts, agreement))
        _note(db, user_id, f"{name} from {rule.starts:%b %-d, %Y}: {in_words(rule, _agreement_names(db))}")
    return id


def _check_ends(db: Connection, before: dict | None, ends: date | None, rule: Rule, exported: date | None) -> None:
    was = before["ends"] if before else None
    if ends and ends < rule.starts:
        raise InputError("The last day can't be before it starts.")
    if not before or ends == was:
        return
    # Moving the last day changes the days after the earlier of the two.
    from_day = min(day for day in (ends, was) if day)
    if exported and from_day < exported and any(one.starts <= exported for one in before["rules"]):
        if from_day == was:
            raise InputError(f"It ended on {was:%B %-d, %Y}, and time after that is exported. Add another type to pay it again.")
        raise InputError(f"Time through {exported:%B %-d, %Y} is exported, so the last day can't be before that.")
    late = db.execute(
        "SELECT max(starts)::date AS day FROM pay_shifts JOIN pay_shift_types ON shift_id = pay_shifts.id WHERE type_id = %s", (before["id"],)
    ).fetchone()["day"]
    if ends and late and late > ends:
        raise InputError(f"It is on a timecard on {late:%B %-d, %Y}. Choose that day or a later one, or take it off there first.")


def delete(db: Connection, user_id: int, id: int) -> None:
    type = _find(db, id)
    used = InputError(f"{type['name']} is on timecards, so it can't be deleted. Give it a last day instead.")
    if _is_used(db, id):
        raise used
    try:
        with db.transaction():
            db.execute("DELETE FROM pay_types WHERE id = %s", (id,))
    except ForeignKeyViolation:
        raise used from None
    _note(db, user_id, f"Deleted {type['name']}")


def overview(db: Connection, today: date, names: dict[int, str]) -> dict:
    """Everything the screen of pay types shows."""
    agreements, exported = _agreement_names(db), _exported(db)
    shown = ("starts", "how", "value", "automatic", "weekdays", "from_time", "to_time", "whole_shift", "on_overtime", "agreements")

    def rule_of(rule: Rule) -> dict:
        found = {field: getattr(rule, field) for field in shown} | {"words": in_words(rule, agreements), "is_overtime": rule.times is not None}
        return found | {field: f"{found[field]:%H:%M}" if found[field] else "" for field in ("from_time", "to_time")}

    return {
        "kinds": KINDS,
        "types": [
            {key: type[key] for key in ("id", "name", "kind", "ends")} | {
                "is_over": bool(type["ends"] and type["ends"] < today), "is_used": _is_used(db, type["id"]),
                # Newest first.
                "rules": [rule_of(rule) for rule in reversed(type["rules"])],
            }
            for type in load(db).values()
        ],
        "agreements": db.execute("SELECT id, kind, name, active FROM hr_agreements ORDER BY kind DESC, name").fetchall(),
        "first_day": max(exported + DAY, date(2000, 1, 1)) if exported else None,
        "notes": [
            {"at": row["at"], "who": names.get(row["user_id"], "Someone who has left"), "action": row["action"]}
            for row in db.execute("SELECT at, user_id, action FROM pay_type_notes ORDER BY id DESC LIMIT 500")
        ],
    }  # fmt: skip
