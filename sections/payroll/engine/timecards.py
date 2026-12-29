"""Time worked: punches, timecards, overtime, approvals, and the export to the ledger."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import NamedTuple

from psycopg import Connection

from orinwon.pages import InputError

from . import corrections, leave, paytypes, posting
from .federal import cents
from .paycheck import ON_ADDED, adds_hours, kind_of, order_of
from .people import find_employee, load_calendars_of, load_employees, load_labor, rate_on, works_on
from .paytypes import Rule, Stretch
from .periods import Period, Settings, check_first, days_of, is_on, period_of, settings_of, workweek

DAY = 24 * 60


@dataclass(frozen=True)
class Piece:
    """Minutes of one kind on one day, for one labor account."""

    day: date
    labor_id: int
    code: str
    minutes: int
    # Those that federal law requires overtime pay for, and that were paid so. See split.
    flsa_minutes: int = 0
    week: date | None = None
    # The pay type whose rate they have, and those that add to it.
    special: Rule | None = None
    added: tuple[Rule, ...] = ()


@dataclass(frozen=True)
class TimeLine:
    """What a period's hours of one kind come to."""

    employee_id: int
    labor_id: int
    code: str
    minutes: int
    rate: Decimal
    amount: Decimal
    flsa_minutes: int = 0
    # The part that is qualified overtime compensation.
    premium: Decimal = Decimal(0)


class Card(NamedTuple):
    """Someone's timecard of a pay period."""

    shifts: list[dict]
    off: list[dict]
    pieces: list[Piece]
    # The days before the period that are in the same workweek as its first day.
    earlier: list[Piece]


NO_CARD = Card([], [], [], [])
FEDERAL_WEEK = 40 * 60


def rounded(moment: datetime, to: int) -> datetime:
    if not to:
        return moment
    midnight = datetime.combine(moment.date(), time())
    minutes = (moment - midnight).seconds // 60
    # Halfway rounds up, so that a 7-minute rule works as people expect.
    return midnight + timedelta(minutes=(2 * minutes + to) // (2 * to) * to)


def minutes_of(shift: dict, settings: Settings) -> int:
    if not shift["stops"]:
        return 0
    span = rounded(shift["stops"], settings.rounding) - rounded(shift["starts"], settings.rounding)
    return int(span.total_seconds()) // 60


def split(shifts: list[dict], settings: Settings, types: list[list[Stretch]] | None = None) -> list[Piece]:
    """Divide shifts into regular time, overtime and double time, and hours with the rate of a pay type.

    The shifts are one person's, in order, and have to start with a whole workweek. types has the pay types of each.
    """
    weekly = int(settings.weekly_overtime * 60)
    daily = int(settings.daily_overtime * 60) if settings.daily_overtime else 2 * DAY
    double = int(settings.daily_double * 60) if settings.daily_double else 2 * DAY
    pieces: list[Piece] = []
    week, straight, days = None, 0, set()
    worked = extra = federal = 0
    today, so_far = None, 0
    parts = (
        (shift, stretch)
        for number, shift in enumerate(shifts)
        for stretch in (types[number] if types else [Stretch(minutes_of(shift, settings))])
    )
    for shift, stretch in parts:
        left, special = stretch.minutes, stretch.special
        if not left:
            continue
        day = shift["starts"].date()
        if workweek(settings, day) != week:
            week, straight, days = workweek(settings, day), 0, set()
            worked = extra = federal = 0
        if day != today:
            today, so_far = day, 0
        days.add(day)
        seventh = settings.seventh_day and len(days) == 7
        while left:
            if so_far >= (8 * 60 if seventh else double):
                code, room = "DT", left
            elif seventh or so_far >= daily or straight >= weekly:
                code, room = "OT", (8 * 60 if seventh else double) - so_far
            else:
                code, room = "REG", min(daily - so_far, double - so_far, weekly - straight)
            if special and special.times > kind_of(code).times:
                # The higher rate counts, not both. It is overtime pay already, so these hours don't lead to more of it.
                code = special.code
            part = min(left, room)
            worked += part
            extra += part if code != "REG" else 0
            # Overtime of a state, such as after 8 hours a day, counts towards what the federal 40 hours require.
            # So the premium is required for the time over 40 hours, as far as one was paid in that week.
            now = min(max(worked - FEDERAL_WEEK, 0), extra)
            pieces.append(Piece(
                day, shift["labor_id"], code, part, now - federal, week, special if special and code == special.code else None,
                tuple(rule for rule in stretch.added if rule.on_overtime or code not in ("OT", "DT")),
            ))  # fmt: skip
            federal = now
            left -= part
            so_far += part
            if code == "REG":
                straight += part
    return pieces


def load_card(
    db: Connection, settings: Settings, first: date, last: date, employee_id: int | None = None
) -> dict[int, Card]:
    """Each person's shifts, time off, and hours by kind in a period, on the days that they have its pay period code."""
    where = "AND employee_id = %(employee)s" if employee_id else ""
    values = {"from": workweek(settings, first), "first": first, "to": last + timedelta(days=1), "employee": employee_id}
    shifts: dict[int, list[dict]] = {}
    for row in db.execute(
        f"SELECT * FROM pay_shifts WHERE starts >= %(from)s AND starts < %(to)s {where} ORDER BY starts, id", values
    ):
        shifts.setdefault(row["employee_id"], []).append(row | {"types": []})
    by_id = {row["id"]: row for rows in shifts.values() for row in rows}
    for row in db.execute("SELECT * FROM pay_shift_types WHERE shift_id = ANY(%s) ORDER BY type_id", (list(by_id),)):
        by_id[row["shift_id"]]["types"].append(row["type_id"])
    applied = paytypes.Applied(db)
    off: dict[int, list[dict]] = {}
    for row in db.execute(
        f"""
        SELECT pay_time_off.*, paid FROM pay_time_off JOIN pay_leave_types USING (code)
        WHERE day >= %(first)s AND day < %(to)s {where} ORDER BY day, pay_time_off.id
        """,
        values,
    ):
        off.setdefault(row["employee_id"], []).append(row)
    found, calendars = {}, load_calendars_of(db)
    for id in shifts.keys() | off.keys():
        mine = {"calendars": calendars[id]}
        # The days before the period only count towards the overtime of its first week.
        rows = shifts.get(id, [])
        pieces = split(rows, settings, _types_of(rows, settings, applied))
        inside = [shift for shift in rows if shift["starts"].date() >= first and is_on(mine, settings, shift["starts"].date())]
        away = [entry for entry in off.get(id, []) if is_on(mine, settings, entry["day"])]
        if inside or away:
            found[id] = Card(
                inside, away, [piece for piece in pieces if piece.day >= first and is_on(mine, settings, piece.day)],
                [piece for piece in pieces if piece.day < first],
            )  # fmt: skip
    return found


def _types_of(shifts: list[dict], settings: Settings, applied: paytypes.Applied) -> list[list[Stretch]] | None:
    """The pay types of one person's shifts. Also puts those that timekeeping found on each shift, to show them."""
    if not applied.types:
        return None
    found: list[list[Stretch]] = [[] for _ in shifts]
    days: dict[date, list[int]] = {}
    for number, shift in enumerate(shifts):
        if minutes_of(shift, settings) > 0:
            days.setdefault(shift["starts"].date(), []).append(number)
    for day, numbers in days.items():
        rows = [shifts[number] for number in numbers]
        spans = [(rounded(row["starts"], settings.rounding), rounded(row["stops"], settings.rounding)) for row in rows]
        automatic = [rule for rule in applied.rules(rows[0]["employee_id"], day) if rule.automatic]
        for number, stretches in zip(numbers, paytypes.stretches(spans, automatic, [applied.chosen(row["types"], day) for row in rows])):
            found[number] = stretches
            shifts[number]["paid_types"] = sorted({applied.types[rule.type_id]["name"] for part in stretches for rule in part.rules})
    return found


def _overtime_on_added(employee: dict, pieces: Iterable[Piece]) -> dict[int, tuple[Decimal, Decimal]]:
    """What added pay, such as a night differential, adds to overtime, by labor account, and how much of it federal law requires.

    Overtime is one and a half times the regular rate, which is all pay of a workweek divided by all its hours
    (29 CFR 778.109 and 778.115). Overtime lines have the hourly pay in them already. This is the rest: the half of
    what the week's added pay comes to per hour.
    """
    weeks: dict[date | None, list[Piece]] = {}
    for piece in pieces:
        weeks.setdefault(piece.week, []).append(piece)
    found: dict[int, tuple[Decimal, Decimal]] = {}
    for week in weeks.values():
        sums = sum((rule.added(rate_on(employee, piece.day).rate) * piece.minutes for piece in week for rule in piece.added), Decimal(0))
        if not sums:
            continue
        each = sums / sum(piece.minutes for piece in week)
        for piece in week:
            rate, more = rate_on(employee, piece.day).rate, Decimal(0)
            if piece.special:
                # Its rate counts as overtime pay as long as it is at least time and a half of everything.
                more = max((rate + each) / 2 - (piece.special.times - 1) * rate, more)
            elif piece.code in ("OT", "DT"):
                more = each * (kind_of(piece.code).times - 1)
            federal = Decimal(0) if employee["flsa_exempt"] else each * piece.flsa_minutes / 120
            amount, premium = found.get(piece.labor_id, (Decimal(0), Decimal(0)))
            found[piece.labor_id] = amount + more * piece.minutes / 60, premium + federal
    return found


def lines_for(employee: dict, labor: dict[int, dict], card: Card) -> list[TimeLine]:
    """What someone's hours in a period cost, by labor account and kind of pay.

    Unpaid leave costs nothing. Leave of someone with a salary isn't here, because the salary goes on.
    """
    sums: dict[tuple[int, str, Decimal], int] = {}
    federal: dict[tuple[int, str, Decimal], int] = {}
    # The half of time and a half. What is paid beyond that, as with double time, isn't qualified overtime.
    premium: dict[tuple[int, str, Decimal], Decimal] = {}
    for piece in card.pieces:
        rate = rate_on(employee, piece.day).rate
        key = (piece.labor_id, piece.code, piece.special.paid(rate) if piece.special else rate)
        required = 0 if employee["flsa_exempt"] else piece.flsa_minutes
        sums[key] = sums.get(key, 0) + piece.minutes
        federal[key] = federal.get(key, 0) + required
        premium[key] = premium.get(key, Decimal(0)) + rate * required / 120
        for rule in piece.added:
            key = (piece.labor_id, rule.code, rule.added(rate))
            sums[key] = sums.get(key, 0) + piece.minutes
    for entry in card.off:
        rate = rate_on(employee, entry["day"])
        if rate.kind == "salary":
            continue
        key = (employee["labor_id"], entry["code"], rate.rate if entry["paid"] else Decimal(0))
        sums[key] = sums.get(key, 0) + entry["minutes"]
    lines = [
        TimeLine(
            employee["id"], place, code, minutes, rate, cents(rate * kind_of(code).times * minutes / 60),
            federal.get((place, code, rate), 0), cents(premium.get((place, code, rate), Decimal(0))),
        )  # fmt: skip
        for (place, code, rate), minutes in sums.items()
    ]
    # A week that began in the period before counts as a whole, less what that period has of it.
    before = _overtime_on_added(employee, card.earlier)
    for place, sides in _overtime_on_added(employee, [*card.earlier, *card.pieces]).items():
        amount, required = (cents(side - less) for side, less in zip(sides, before.get(place, (Decimal(0), Decimal(0)))))
        if amount or required:
            lines.append(TimeLine(employee["id"], place, ON_ADDED, 0, Decimal(0), amount, 0, required))
    return sorted(lines, key=lambda line: (labor[line.labor_id]["code"], order_of(line.code), line.rate))


def by_kind(pieces: Iterable[Piece], off: Iterable[dict]) -> dict[str, int]:
    """Minutes by kind of pay. Those of added pay are in another kind too."""
    found: dict[str, int] = {}
    each = [(piece.code, piece.minutes) for piece in pieces] + [(rule.code, piece.minutes) for piece in pieces for rule in piece.added]
    for code, minutes in each + [(entry["code"], entry["minutes"]) for entry in off]:
        found[code] = found.get(code, 0) + minutes
    return found


def hours_in(kinds: dict[str, int]) -> int:
    return sum(minutes for code, minutes in kinds.items() if adds_hours(code))


def problems_of(shifts: list[dict]) -> list[str]:
    return [f"No punch out on {shift['starts']:%b %-d}" for shift in shifts if not shift["stops"]]


def is_paid_in(employee: dict, settings: Settings, period: Period) -> bool:
    """Whether any day of someone's work is in this period of this pay period code."""
    return any(works_on(employee, day) and is_on(employee, settings, day) for day in days_of(period.first, period.last))


def is_hourly(employee: dict, first: date, last: date) -> bool:
    return any(rate.kind == "hourly" for rate in {rate_on(employee, first), rate_on(employee, last)} if rate)


def find_export(db: Connection, settings: Settings, first: date) -> dict | None:
    return db.execute(
        "SELECT * FROM pay_exports WHERE calendar_id = %s AND first = %s AND NOT correction", (settings.calendar_id, first)
    ).fetchone()


def overview(db: Connection, settings: Settings, period: Period) -> list[dict]:
    """Everyone's timecard for a period in short."""
    cards = load_card(db, settings, period.first, period.last)
    labor = load_labor(db)
    approvals = db.execute("SELECT employee_id, role FROM pay_approvals WHERE first = %s", (period.first,)).fetchall()
    approved = {(row["employee_id"], row["role"]) for row in approvals}
    open_now = {row["employee_id"]: row for row in db.execute("SELECT * FROM pay_shifts WHERE stops IS NULL")}
    rows = []
    for employee in load_employees(db).values():
        card = cards.get(employee["id"])
        if not card and not (is_paid_in(employee, settings, period) and is_hourly(employee, period.first, period.last)):
            continue
        shifts, off, pieces, _ = card or NO_CARD
        by_code = by_kind(pieces, off)
        now = open_now.get(employee["id"])
        rows.append(
            {
                "id": employee["id"],
                "number": employee["number"],
                "name": employee["name"],
                "labor": labor[employee["labor_id"]]["name"],
                "minutes": by_code,
                "total": hours_in(by_code),
                "amount": sum((line.amount for line in lines_for(employee, labor, card)), Decimal(0)) if card else Decimal(0),
                "problems": problems_of(shifts),
                "clocked_in": now["starts"] if now else None,
                "employee_approved": (employee["id"], "employee") in approved,
                "manager_approved": (employee["id"], "manager") in approved,
            }
        )
    return rows


def timecard(db: Connection, settings: Settings, employee: dict, period: Period, names: dict[int, str]) -> dict:
    """Everything on one person's timecard."""
    labor = load_labor(db)
    card = load_card(db, settings, period.first, period.last, employee["id"]).get(employee["id"], NO_CARD)
    shifts, off, pieces, _ = card
    applied, days = paytypes.Applied(db), []
    for day in days_of(period.first, period.last):
        today_off = [entry for entry in off if entry["day"] == day]
        totals = by_kind([piece for piece in pieces if piece.day == day], today_off)
        days.append(
            {
                "day": day,
                "works": works_on(employee, day) and is_on(employee, settings, day),
                "shifts": [
                    {
                        "labor_id": shift["labor_id"],
                        "starts": f"{shift['starts']:%H:%M}",
                        "stops": f"{shift['stops']:%H:%M}" if shift["stops"] else "",
                        "minutes": minutes_of(shift, settings),
                        "types": shift["types"],
                        "paid_types": shift.get("paid_types", []),
                    }
                    for shift in shifts
                    if shift["starts"].date() == day
                ],
                "time_off": [{"code": entry["code"], "minutes": entry["minutes"]} for entry in today_off],
                "minutes": totals,
                "total": hours_in(totals),
                "to_choose": _to_choose(applied, employee["id"], day, shifts),
            }
        )
    approvals = db.execute(
        "SELECT role, user_id, at FROM pay_approvals WHERE employee_id = %s AND first = %s", (employee["id"], period.first)
    ).fetchall()
    notes = db.execute(
        "SELECT at, user_id, action FROM pay_time_notes WHERE employee_id = %s AND first = %s ORDER BY id DESC LIMIT 200",
        (employee["id"], period.first),
    ).fetchall()
    who = lambda row: names.get(row["user_id"], "Someone who has left")  # noqa: E731
    return {
        "employee": {"id": employee["id"], "number": employee["number"], "name": employee["name"]},
        "labor_id": employee["labor_id"],
        "period": vars(period),
        "days": days,
        "lines": [vars(line) for line in lines_for(employee, labor, card)],
        "problems": problems_of(shifts),
        "approvals": {row["role"]: {"who": who(row), "at": row["at"]} for row in approvals},
        "exported": find_export(db, settings, period.first) is not None,
        "salaried": rate_on(employee, period.last).kind == "salary",
        "leave": leave.summaries(db, settings, [employee], period.first, period.last, date.today())[employee["id"]],
        "correction": corrections.of_employee(db, settings, period, employee["id"], names),
        "notes": [{"at": note["at"], "who": who(note), "action": note["action"]} for note in notes],
    }


def _to_choose(applied: paytypes.Applied, employee_id: int, day: date, shifts: list[dict]) -> list[dict]:
    """The pay types that can be chosen for a day, and those that are on it already."""
    found = {type["id"]: type for type in applied.to_choose(employee_id, day)}
    for shift in shifts:
        if shift["starts"].date() == day:
            found |= {id: {"id": id, "name": applied.types[id]["name"]} for id in shift["types"]}
    return sorted(found.values(), key=lambda type: type["name"])


# Changes


def _touch(
    db: Connection, settings: Settings, user_id: int | None, employee_id: int, first: date, action: str, exported: bool = False
) -> None:
    """Note a change, and take away the approvals that were for the timecard as it was."""
    if not exported and find_export(db, settings, first):
        raise InputError("The time of this pay period is exported already. An admin can correct it.")
    db.execute("DELETE FROM pay_approvals WHERE employee_id = %s AND first = %s", (employee_id, first))
    _note(db, user_id, employee_id, first, action)


def _note(db: Connection, user_id: int | None, employee_id: int, first: date, action: str) -> None:
    db.execute(
        "INSERT INTO pay_time_notes (employee_id, first, user_id, action) VALUES (%s, %s, %s, %s)",
        (employee_id, first, user_id, action),
    )


def _check_works(employee: dict, day: date) -> None:
    if not works_on(employee, day):
        raise InputError(f"{employee['name']} doesn't work here on {day:%B %-d, %Y}.")


def _check_hourly(employee: dict, day: date) -> None:
    _check_works(employee, day)
    if rate_on(employee, day).kind != "hourly":
        raise InputError(f"{employee['name']} has a salary, which doesn't depend on hours.")


def _check_labor(db: Connection, id: int | None, kept: set[int] = frozenset()) -> dict:
    labor = load_labor(db).get(id)
    if not labor or not (labor["active"] or id in kept):
        raise InputError("Choose a labor account.")
    return labor


def punch(db: Connection, user_id: int, employee: dict, labor_id: int | None, now: datetime) -> None:
    """Punch in, or out. With another labor account while punched in, move to that one."""
    now = now.replace(second=0, microsecond=0)
    current = db.execute("SELECT * FROM pay_shifts WHERE employee_id = %s AND stops IS NULL", (employee["id"],)).fetchone()
    moves = bool(current and labor_id and labor_id != current["labor_id"])
    if current:
        settings = settings_of(db, employee, current["starts"].date())
        first = period_of(settings, current["starts"].date()).first
        if now > current["starts"] + timedelta(hours=24):
            raise InputError(
                f"There's no punch out for {current['starts']:%B %-d}. Ask an admin to correct that timecard first."
            )
        _touch(db, settings, user_id, employee["id"], first, f"Punched out {now:%b %-d, %-I:%M %p}")
        if now <= current["starts"]:
            db.execute("DELETE FROM pay_shifts WHERE id = %s", (current["id"],))
        else:
            db.execute("UPDATE pay_shifts SET stops = %s WHERE id = %s", (now, current["id"]))
        if not moves:
            return
    _check_hourly(employee, now.date())
    place = _check_labor(db, labor_id or employee["labor_id"])
    settings = settings_of(db, employee, now.date())
    first = period_of(settings, now.date()).first
    _touch(db, settings, user_id, employee["id"], first, f"Punched in {now:%b %-d, %-I:%M %p}, {place['name']}")
    db.execute(
        "INSERT INTO pay_shifts (employee_id, labor_id, starts) VALUES (%s, %s, %s)", (employee["id"], place["id"], now)
    )
    _check_overlap(db, employee["id"])


def save_day(
    db: Connection, user_id: int | None, employee_id: int, day: date, shifts: list[dict], time_off: list[dict],
    reason: str = "",
) -> None:  # fmt: skip
    """Replace what is on a timecard for a day. Times are text such as 08:30.

    Time that was exported needs a reason to change. What was exported stays, and only the difference follows it.
    """
    employee = find_employee(db, employee_id)
    settings = settings_of(db, employee, day)
    if shifts:
        _check_hourly(employee, day)
    elif time_off:
        _check_works(employee, day)
    midnight = datetime.combine(day, time())
    typed = []
    names = {id: labor["name"] for id, labor in load_labor(db).items()}
    old = db.execute(
        "SELECT * FROM pay_shifts WHERE employee_id = %s AND starts >= %s AND starts < %s ORDER BY starts, id",
        (employee_id, midnight, midnight + timedelta(days=1)),
    ).fetchall()
    old_off = db.execute(
        "SELECT code, minutes FROM pay_time_off WHERE employee_id = %s AND day = %s ORDER BY id", (employee_id, day)
    ).fetchall()
    kept = {row["labor_id"] for row in old}
    applied = paytypes.Applied(db)
    old_types: dict[int, list[int]] = {row["id"]: [] for row in old}
    for row in db.execute("SELECT * FROM pay_shift_types WHERE shift_id = ANY(%s) ORDER BY type_id", (list(old_types),)):
        old_types[row["shift_id"]].append(row["type_id"])
    choices = {type["id"] for type in applied.to_choose(employee_id, day)} | {id for ids in old_types.values() for id in ids}
    for shift in shifts:
        labor = _check_labor(db, shift["labor_id"], kept)
        starts = datetime.combine(day, _time(shift["starts"], "in"))
        stops = datetime.combine(day, _time(shift["stops"], "out")) if shift["stops"] else None
        if stops and stops <= starts:
            stops += timedelta(days=1)  # It went past midnight.
        types_typed = sorted(set(shift.get("types", [])))
        if not choices.issuperset(types_typed):
            raise InputError(f"Choose a pay type that {employee['name']} gets on {day:%B %-d, %Y}.")
        typed.append((labor, starts, stops, types_typed))
    off, types = [], leave.load_types(db)
    for entry in time_off:
        type = types.get(entry["code"])
        if not type or not (type["active"] or any(row["code"] == entry["code"] for row in old_off)):
            raise InputError("Choose the kind of leave.")
        minutes = int((entry["hours"] * 60).to_integral_value())
        if not 0 < minutes <= DAY:
            raise InputError("Enter hours of leave from 0.02 to 24.")
        off.append((entry["code"], minutes))
    if sum(1 for _, _, stops, _ in typed if not stops) > 1:
        raise InputError("Only one punch out can be missing.")

    before = _in_words(
        [(_with_types(names[row["labor_id"]], old_types[row["id"]], applied), row["starts"], row["stops"]) for row in old],
        [(types[row["code"]]["name"], row["minutes"]) for row in old_off],
    )
    after = _in_words(
        [(_with_types(labor["name"], ids, applied), starts, stops) for labor, starts, stops, ids in sorted(typed, key=lambda one: one[1])],
        [(types[code]["name"], minutes) for code, minutes in off],
    )
    if before == after:
        return
    period = period_of(settings, day)
    exported, reason = find_export(db, settings, period.first) is not None, " ".join(reason.split())
    if exported and not reason:
        raise InputError("This time is exported already. Enter the reason for the correction.")
    leave_before, leave_after = ({code: sum(length for other, length in side if other == code) for code, _ in side} for side in (
        [(row["code"], row["minutes"]) for row in old_off], off
    ))  # fmt: skip
    _check_unpaid(db, employee, period, day, types, leave_before, leave_after)
    balances = leave.standing(db, settings, employee, period.last)
    action = f"{'Corrected' if exported else 'Set'} {day:%b %-d} "
    action += f"from {before} to {after}" if before != NOTHING else f"to {after}"
    _touch(db, settings, user_id, employee_id, period.first, f"{action}. Reason: {reason}" if exported else action, exported)
    if exported:
        corrections.note(db, user_id, employee_id, period.first, day, before, after, reason)
    _reach_next(db, user_id, employee, period, day)
    db.execute(
        "DELETE FROM pay_shifts WHERE employee_id = %s AND starts >= %s AND starts < %s",
        (employee_id, midnight, midnight + timedelta(days=1)),
    )
    db.execute("DELETE FROM pay_time_off WHERE employee_id = %s AND day = %s", (employee_id, day))
    other = db.execute("SELECT 1 FROM pay_shifts WHERE employee_id = %s AND stops IS NULL", (employee_id,)).fetchone()
    if other and any(not stops for _, _, stops, _ in typed):
        raise InputError("A punch out is missing on another day too. Correct that one first.")
    for labor, starts, stops, ids in typed:
        shift_id = db.execute(
            "INSERT INTO pay_shifts (employee_id, labor_id, starts, stops) VALUES (%s, %s, %s, %s) RETURNING id",
            (employee_id, labor["id"], starts, stops),
        ).fetchone()["id"]
        for id in ids:
            db.execute("INSERT INTO pay_shift_types (shift_id, type_id) VALUES (%s, %s)", (shift_id, id))
    with db.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO pay_time_off (employee_id, day, code, minutes) VALUES (%s, %s, %s, %s)",
            [(employee_id, day, code, minutes) for code, minutes in off],
        )
    _check_overlap(db, employee_id)
    leave.check_time_off(db, settings, employee, day, leave_before, leave_after, date.today())
    leave.note_change(
        db, user_id, settings, employee, day, period.last, (leave_before, leave_after), balances, reason if exported else ""
    )


def _check_unpaid(
    db: Connection, employee: dict, period: Period, day: date, types: dict[str, dict], before: dict[str, int], after: dict[str, int]
) -> None:  # fmt: skip
    """Unpaid leave comes off a salary in the pay run of its period, so it can't change after that."""
    changed = any(not types[code]["paid"] and before.get(code) != after.get(code) for code in before.keys() | after.keys())
    if not changed or rate_on(employee, day).kind != "salary":
        return
    paid = db.execute(
        """
        SELECT number FROM pay_runs JOIN pay_checks ON run_id = pay_runs.id
        WHERE kind = 'regular' AND status = 'final' AND first = %s AND employee_id = %s
        """,
        (period.first, employee["id"]),
    ).fetchone()
    if paid:
        raise InputError(f"PR{paid['number']} paid {employee['name']}'s salary for this period. Void it before you change unpaid leave.")


NOTHING = "nothing"


def _with_types(labor: str, ids: list[int], applied: paytypes.Applied) -> str:
    return " + ".join([labor, *(applied.types[id]["name"] for id in ids)])


def _in_words(shifts: list[tuple[str, datetime, datetime | None]], off: list[tuple[str, int]]) -> str:
    words = [f"{starts:%-I:%M %p}–{f'{stops:%-I:%M %p}' if stops else '?'} {labor}" for labor, starts, stops in shifts]
    words += [f"{name} {Decimal(minutes) / 60:.2f} h" for name, minutes in off]
    return ", ".join(words) or NOTHING


def _reach_next(
    db: Connection, user_id: int | None, employee: dict, period: Period, day: date
) -> None:  # fmt: skip
    """A workweek can go on in the next pay period, where the same hours count towards overtime."""
    after, employee_id = period.last + timedelta(days=1), employee["id"]
    settings = settings_of(db, employee, after)
    if workweek(settings, day) != workweek(settings, after) or not find_export(db, settings, after):
        return
    why = f"{day:%b %-d} is in the same workweek, so overtime can change"
    _touch(db, settings, user_id, employee_id, after, f"Checked again: {why}", True)
    corrections.note(db, user_id, employee_id, after, after, "", "", why)


def _time(typed: str, what: str) -> time:
    try:
        return time.fromisoformat(typed)
    except ValueError:
        raise InputError(f"Enter the time they punched {what}.") from None


def _check_overlap(db: Connection, employee_id: int) -> None:
    found = db.execute(
        """
        SELECT one.starts FROM pay_shifts AS one JOIN pay_shifts AS two
            ON two.employee_id = one.employee_id AND two.id <> one.id AND two.starts >= one.starts
           AND two.starts < coalesce(one.stops, 'infinity') AND (two.starts, two.id) > (one.starts, one.id)
        WHERE one.employee_id = %s LIMIT 1
        """,
        (employee_id,),
    ).fetchone()
    if found:
        raise InputError(f"The shift that starts {found['starts']:%b %-d at %-I:%M %p} overlaps the next one.")


def approve(db: Connection, user_id: int, employee_id: int, first: date, role: str, approved: bool) -> None:
    settings = settings_of(db, find_employee(db, employee_id), first)
    period = check_first(settings, first)
    if find_export(db, settings, first) and not (role == "manager" and corrections.is_open(db, first, employee_id)):
        raise InputError("The time of this pay period is exported already.")
    if approved:
        problems = problems_of(load_card(db, settings, first, period.last, employee_id).get(employee_id, NO_CARD).shifts)
        if problems:
            raise InputError(f"Correct this first: {problems[0]}.")
        db.execute(
            "INSERT INTO pay_approvals (employee_id, first, role, user_id) VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING",
            (employee_id, first, role, user_id),
        )
    else:
        db.execute(
            "DELETE FROM pay_approvals WHERE employee_id = %s AND first = %s AND role = %s", (employee_id, first, role)
        )
    whose = " as the employee" if role == "employee" else ""
    _note(db, user_id, employee_id, first, f"{'Approved' if approved else 'Took back the approval'}{whose}")


def approve_all(db: Connection, user_id: int, settings: Settings, first: date) -> int:
    """Approve every timecard with time on it and no problems."""
    period = check_first(settings, first)
    exported = find_export(db, settings, first)
    rows = [
        row
        for row in overview(db, settings, period)
        if not row["problems"] and not row["manager_approved"]
        and (corrections.is_open(db, first, row["id"]) if exported else row["total"])
    ]  # fmt: skip
    for row in rows:
        approve(db, user_id, row["id"], first, "manager", True)
    return len(rows)


# Export


def time_lines(db: Connection, settings: Settings, period: Period) -> list[TimeLine]:
    employees, labor = load_employees(db), load_labor(db)
    cards = load_card(db, settings, period.first, period.last)
    return [line for id in employees if id in cards for line in lines_for(employees[id], labor, cards[id])]


def export_check(db: Connection, settings: Settings, period: Period, today: date) -> list[str]:
    """What has to happen before the time can be exported."""
    problems = []
    if period.last > today:
        problems.append(f"The pay period ends on {period.last:%B %-d}.")
    for row in overview(db, settings, period):
        if row["problems"]:
            problems.append(f"{row['name']}: {row['problems'][0].lower()}.")
        elif row["total"] and not row["manager_approved"]:
            problems.append(f"{row['name']}'s timecard isn't approved.")
    return problems


def entry(lines: list[TimeLine], labor: dict[int, dict]) -> dict[str, Decimal]:
    """What hours post, by posting key: wages, and that they are still to be paid."""
    amounts: dict[str, Decimal] = {}
    for line in lines:
        key = posting.wages_key(line.code, labor[line.labor_id])
        amounts[key] = amounts.get(key, Decimal(0)) + line.amount
    amounts[posting.ACCRUED] = -sum(amounts.values(), Decimal(0))
    return amounts


def save_export(
    db: Connection, user_id: int | None, settings: Settings, period: Period, transaction: int | None, lines: list[TimeLine],
    correction: bool = False, retro: bool = False,
) -> int:  # fmt: skip
    id = db.execute(
        """
        INSERT INTO pay_exports (calendar_id, first, last, transaction_id, user_id, correction, retro)
        VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id
        """,
        (settings.calendar_id, period.first, period.last, transaction, user_id, correction, retro),
    ).fetchone()["id"]
    with db.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO pay_export_lines (export_id, employee_id, labor_id, code, minutes, rate, amount, flsa_minutes, premium)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            [
                (id, line.employee_id, line.labor_id, line.code, line.minutes, line.rate, line.amount, line.flsa_minutes, line.premium)
                for line in lines
            ],
        )
    if not retro:
        # Every change until now is in what was just posted.
        db.execute(
            """
            UPDATE pay_time_changes SET export_id = %(id)s
            WHERE first = %(first)s AND export_id IS NULL AND pay_calendar_on(employee_id, first) = %(calendar)s
            """,
            {"id": id, "first": period.first, "calendar": settings.calendar_id},
        )
    return id


def preview_export(db: Connection, settings: Settings, first: date, today: date) -> dict:
    period = check_first(settings, first)
    lines = time_lines(db, settings, period)
    return {
        "problems": export_check(db, settings, period, today),
        "entry": posting.preview(db, entry(lines, load_labor(db))) if lines else [],
    }


def export(db: Connection, user_id: int, settings: Settings, first: date, today: date) -> dict:
    """Post a period's labor to the ledger, and hand its hours to payroll."""
    period = check_first(settings, first)
    if find_export(db, settings, first):
        raise InputError("The time of this pay period is exported already.")
    problems = export_check(db, settings, period, today)
    if problems:
        raise InputError(problems[0])
    lines = time_lines(db, settings, period)
    if not sum((line.amount for line in lines), Decimal(0)):
        raise InputError("There is no time in this pay period.")
    made: list[str] = []
    transaction = posting.post(
        db, user_id, "time", period.last, f"Time, {posting.span(period.first, period.last)}", entry(lines, load_labor(db)), made
    )
    save_export(db, user_id, settings, period, transaction, lines)
    return {"transaction": transaction, "accounts": made}


def undo_export(db: Connection, user_id: int, settings: Settings, first: date) -> None:
    """Take back what was posted last for a period: its newest correction, or else the export itself."""
    export = db.execute(
        "SELECT * FROM pay_exports WHERE calendar_id = %s AND first = %s AND NOT retro ORDER BY correction DESC, id DESC LIMIT 1",
        (settings.calendar_id, first),
    ).fetchone()
    if not export:
        raise InputError("The time of this pay period isn't exported.")
    paid = db.execute(
        """
        SELECT pay_runs.number FROM pay_export_lines JOIN pay_runs ON pay_runs.id = run_id WHERE export_id = %s LIMIT 1
        """,
        (export["id"],),
    ).fetchone()
    if paid:
        raise InputError(f"This time was paid in PR{paid['number']}. Void that pay run first.")
    if not export["correction"]:
        # The time will be exported at the new rates.
        corrections.take_back_retro(db, user_id, settings, first, "time")
    posted = posting.entry_of(db, export["transaction_id"])
    posting.undo(db, user_id, export["transaction_id"], "time")
    people = db.execute(
        """
        SELECT employee_id FROM pay_export_lines WHERE export_id = %(id)s
        UNION SELECT employee_id FROM pay_time_changes WHERE export_id = %(id)s
        """,
        export,
    ).fetchall()
    what = "Took back the correction" if export["correction"] else "Took back the export"
    for row in people:
        _note(db, user_id, row["employee_id"], first, f"{what}{f', and voided {posted["label"]}' if posted else ''}")
    # The changes stay, and wait to be posted again.
    db.execute("DELETE FROM pay_exports WHERE id = %s", (export["id"],))


def exported_lines(db: Connection, settings: Settings, first: date) -> list[dict]:
    """The rows of the file to download."""
    return db.execute(
        """
        SELECT pay_employees.number, pay_employees.name, pay_labor.code AS labor_code, pay_labor.name AS labor,
               pay_export_lines.code, minutes, rate, amount, correction, retro, at
        FROM pay_export_lines
        JOIN pay_exports ON pay_exports.id = export_id
        JOIN pay_employees ON pay_employees.id = employee_id
        JOIN pay_labor ON pay_labor.id = pay_export_lines.labor_id
        WHERE pay_exports.calendar_id = %s AND pay_exports.first = %s ORDER BY pay_employees.name, pay_export_lines.id
        """,
        (settings.calendar_id, first),
    ).fetchall()
