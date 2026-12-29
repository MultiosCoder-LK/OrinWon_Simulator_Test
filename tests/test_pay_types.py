"""Shift differentials, hazard pay, weekend pay and double time. See docs/payroll.md."""

from datetime import date, time
from decimal import Decimal as D

import pytest

from sections.payroll.engine import timecards
from sections.payroll.engine.paytypes import Rule, stretches
from sections.payroll.engine.people import Rate
from sections.payroll.engine.periods import Settings
from tests.test_payroll import BASE, PEOPLE, WEEKDAYS, payroll, shift  # noqa: F401

START = date(2026, 1, 1)
NIGHT = Rule(START, "amount", D(2), True, from_time=time(18), to_time=time(6), type_id=1)
HAZARD = Rule(START, "percent", D(8), type_id=2, kind="hazard")
SUNDAY = Rule(START, "percent", D(25), True, (6,), on_overtime=False, type_id=3, kind="weekend")
SATURDAY = Rule(START, "times", D("1.5"), True, (5,), type_id=4, kind="weekend")
DOUBLE = Rule(START, "times", D(2), type_id=5, kind="double")
LABOR = {1: {"code": "100"}, 2: {"code": "200"}}


def work_out(shifts, automatic=(), chosen=None, rate=20, exempt=False, settings=Settings()):
    """The lines of one person's shifts, by code: hours, rate, amount and qualified premium."""
    chosen = chosen or {}
    days = {}
    for number, one in enumerate(shifts):
        days.setdefault(one["starts"].date(), []).append(number)
    types = [None] * len(shifts)
    for numbers in days.values():
        spans = [(shifts[n]["starts"], shifts[n]["stops"]) for n in numbers]
        for n, found in zip(numbers, stretches(spans, list(automatic), [chosen.get(n, []) for n in numbers])):
            types[n] = found
    employee = {"id": 1, "labor_id": 1, "flsa_exempt": exempt, "rates": [Rate(START, "hourly", D(rate))]}
    lines = timecards.lines_for(employee, LABOR, timecards.Card(shifts, [], timecards.split(shifts, settings, types), []))
    assert sum(line.minutes for line in lines if not line.code.startswith("+")) == sum(timecards.minutes_of(one, settings) for one in shifts)
    return {line.code: (line.minutes / 60, line.rate, line.amount, line.premium) for line in lines}


def week(first, last, start="08:00", stop="16:00"):
    return [shift(f"2026-12-{day:02}", start, stop) for day in range(first, last + 1)]


# Which hours


def test_only_the_hours_of_the_night():
    found = work_out([shift("2026-12-07", "14:00", "22:00"), shift("2026-12-08", "03:00", "11:00")], [NIGHT])
    assert found == {"REG": (16, 20, 320, 0), "+1": (7, 2, 14, 0)}


def test_the_whole_shift_when_most_of_it_is_at_night():
    whole = Rule(START, "amount", D(2), True, from_time=time(18), to_time=time(6), whole_shift=True, type_id=1)
    assert work_out([shift("2026-12-07", "16:00", "23:59")], [whole])["+1"][0] == pytest.approx(479 / 60)
    assert "+1" not in work_out([shift("2026-12-07", "14:00", "22:00")], [whole])
    # A meal in between doesn't make two shifts of it.
    both = work_out([shift("2026-12-07", "16:00", "19:00"), shift("2026-12-07", "19:30", "23:30")], [whole])
    assert both["+1"][0] == 7


def test_a_night_belongs_to_the_day_it_begins_on():
    friday = Rule(START, "amount", D(2), True, (4,), time(22), time(6), type_id=1)
    assert work_out([shift("2026-12-11", "22:00", "06:00")], [friday])["+1"][0] == 8
    assert "+1" not in work_out([shift("2026-12-10", "22:00", "06:00")], [friday])
    # A weekday without times goes from midnight to midnight.
    assert work_out([shift("2026-12-11", "22:00", "06:00")], [SATURDAY]) == {"REG": (2, 20, 40, 0), "*4": (6, 30, 180, 0)}


# Overtime


def test_added_pay_raises_the_overtime_rate():
    """29 CFR 778.207: 50 hours at $20 with $2 more for each make a regular rate of $22."""
    always = Rule(START, "amount", D(2), True, type_id=1)
    found = work_out(week(7, 11, "08:00", "18:00"), [always])
    assert found["REG"] == (40, 20, 800, 0) and found["OT"] == (10, 20, 300, 100)
    assert found["+1"] == (50, 2, 100, 0) and found["+OT"] == (0, 0, 10, 10)
    assert sum(line[2] for line in found.values()) == 50 * 22 + 10 * 11
    # What the W-2 has is half of the regular rate for the 10 hours.
    assert sum(line[3] for line in found.values()) == 110


def test_only_part_of_a_week_has_added_pay():
    """The rate is an average of the whole week: 8 hours at 8% of $20 are $12.80 over 50 hours."""
    found = work_out(week(7, 11, "08:00", "18:00"), chosen={0: [HAZARD]})
    assert found["+2"] == (10, D("1.6"), 16, 0)
    assert found["+OT"][2] == D("1.60")  # 16 / 50 / 2 * 10
    assert "+OT" not in work_out(week(7, 11), chosen={0: [HAZARD]})


def test_double_time_by_hours_a_day_doubles_added_pay_too():
    always = Rule(START, "amount", D(2), True, type_id=1)
    found = work_out([shift("2026-12-07", "06:00", "20:00")], [always], settings=Settings(daily_overtime=D(8), daily_double=D(12)))
    # 4 hours at half of $2 and 2 hours at all of it. None of it is over 40 hours a week.
    assert found["+OT"] == (0, 0, 8, 0)


def test_time_and_a_half_on_a_weekend_is_overtime_pay_already():
    """29 CFR 778.203: 48 hours, of which the 8 on Saturday were paid at time and a half."""
    found = work_out(week(7, 12), [SATURDAY])
    # The overtime rule gives the same for the Saturday, so it stays overtime.
    assert found == {"REG": (40, 20, 800, 0), "OT": (8, 20, 240, 80)}
    # In a week that begins with the weekend, the hours after it don't become overtime on top.
    first = work_out([shift("2026-12-12", "08:00", "16:00"), *week(14, 18)], [SATURDAY], settings=Settings(week_start=5))
    assert first["*4"] == (8, 30, 240, 0)
    # Federal law still counts 8 hours over 40, and their premium was paid on Saturday.
    assert first["REG"] == (40, 20, 800, 80)


def test_the_higher_rate_counts_not_both():
    found = work_out(week(7, 12), [SATURDAY], {5: [DOUBLE]})
    assert found == {"REG": (40, 20, 800, 0), "*5": (8, 40, 320, 80)}


def test_a_premium_rate_is_time_and_a_half_of_everything():
    """With a differential in the week, 1.5 times the base alone would be less than 1.5 times the regular rate."""
    always = Rule(START, "amount", D(2), True, type_id=1)
    holiday = Rule(START, "times", D("1.5"), type_id=6, kind="double")
    found = work_out(week(7, 7), [always], {0: [holiday]})
    assert found["*6"][2] + found["+1"][2] + found["+OT"][2] == 8 * 33
    # Double time is more than that already.
    assert "+OT" not in work_out(week(7, 7), [always], {0: [DOUBLE]})


def test_weekend_pay_below_time_and_a_half_is_added_pay():
    found = work_out([*week(7, 11), shift("2026-12-13", "08:00", "16:00")], [SUNDAY])
    # All of Sunday is overtime, and the wage determination pays the premium only for time that isn't.
    assert found == {"REG": (40, 20, 800, 0), "OT": (8, 20, 240, 80)}
    alone = work_out([*week(7, 10), shift("2026-12-13", "08:00", "16:00")], [SUNDAY])
    assert alone["+3"] == (8, 5, 40, 0)


def test_hazard_pay_at_double_the_rate_still_raises_overtime():
    double_hazard = Rule(START, "times", D(2), type_id=2, kind="hazard")
    found = work_out(week(7, 11, "08:00", "18:00"), chosen={0: [double_hazard]})
    assert found["+2"] == (10, 20, 200, 0) and found["+OT"][2] == 20


def test_people_exempt_from_the_law_have_no_qualified_premium():
    always = Rule(START, "amount", D(2), True, type_id=1)
    assert all(line[3] == 0 for line in work_out(week(7, 11, "08:00", "18:00"), [always], exempt=True).values())


# On the website


def agreement(payroll, kind, name):  # noqa: F811
    return payroll.post("setup/agreements", {"kind": kind, "name": name}, PEOPLE)["id"]


def add_type(payroll, name, kind, how, value, **more):  # noqa: F811
    form = {"name": name, "kind": kind, "how": how, "value": value, "starts": "2026-11-23"} | more
    return payroll.post("pay-types", form)["id"]


@pytest.fixture
def crew(payroll):  # noqa: F811
    payroll.office = payroll.post("labor", {"code": "100", "name": "Office"})["id"]
    payroll.sca, payroll.union = agreement(payroll, "sca", "Fort"), agreement(payroll, "union", "Trades")
    payroll.ann = payroll.hire("Ann", payroll.office, sca_id=payroll.sca)
    payroll.bob = payroll.hire("Bob", payroll.office, union_id=payroll.union)
    payroll.hazard = add_type(payroll, "Hazard", "hazard", "percent", "8", agreements=[payroll.sca])
    payroll.night = add_type(
        payroll, "Night", "shift", "amount", "1.50", automatic=True, from_time="18:00", to_time="06:00", agreements=[payroll.union]
    )
    return payroll


def day(crew, who, when, starts, stops, types=(), **more):
    return f"timecards/{who}/day", {"day": when, "shifts": [{"labor_id": crew.office, "starts": starts, "stops": stops, "types": list(types)}], **more}


def test_from_a_timecard_to_the_w2(crew):
    for when in WEEKDAYS[:5]:
        crew.post(*day(crew, crew.ann, when, "08:00", "18:00", [crew.hazard]))
        crew.post(*day(crew, crew.bob, when, "12:00", "20:00"))
    assert "Choose a pay type that Bob gets" in crew.refused(*day(crew, crew.bob, "2026-11-23", "08:00", "16:00", [crew.hazard]))
    card = crew.get(f"timecards/{crew.ann}", first="2026-11-23")
    monday = card["days"][0]
    assert monday["total"] == 600 and monday["shifts"][0]["paid_types"] == ["Hazard"]
    assert monday["to_choose"] == [{"id": crew.hazard, "name": "Hazard"}]
    bobs = crew.get(f"timecards/{crew.bob}", first="2026-11-23")["days"][0]
    assert bobs["shifts"][0]["paid_types"] == ["Night"] and bobs["to_choose"] == []
    rows = {row["name"]: row for row in crew.get("timecards", first="2026-11-23")["rows"]}
    # $20 for 40 hours and $30 for 10, 8% of $20 for all 50, and half of that for the 10.
    assert rows["Ann"]["amount"] == 800 + 300 + 80 + 8 and rows["Ann"]["total"] == 3000
    assert rows["Bob"]["amount"] == 800 + 10 * D("1.5")

    entry = crew.lines(crew.export("2026-11-23")["transaction"])
    assert entry["Hazard, Office"] == 80 and entry["Night, Office"] == 15 and entry["Overtime on added pay, Office"] == 8
    run = crew.run()
    draft = crew.get(f"runs/{run}")
    ann = next(check for check in draft["checks"] if check["name"] == "Ann")
    assert ann["gross"] == 1188 and sum(line["premium"] for line in ann["lines"]) == 108
    assert next(line for line in ann["lines"] if line["code"] == "ss" and line["part"] == "tax")["base"] == 1188
    crew.post(f"runs/{run}/finish")
    assert sum(crew.lines(crew.get(f"runs/{run}")["entry"]["id"]).values()) == pytest.approx(0)
    check = crew.get(f"employees/{crew.ann}")["checks"][0]["id"]
    statement = crew.get(f"statements/{check}")
    assert statement["for_return"]["premium"] == 108
    assert {line["name"] for line in statement["lines"] if line["part"] == "pay"} == {"Regular", "Overtime", "Hazard", "Overtime on added pay"}
    labor = crew.get("reports/labor", first="2026-12-01", last="2026-12-31")
    assert labor["total"][2] == 90
    # The hours that a state gets count each hour once.
    assert crew.get("w2s", year=2026)


def test_correcting_paid_time(crew):
    for when in WEEKDAYS:
        crew.post(*day(crew, crew.ann, when, "08:00", "16:00"))
    crew.export("2026-11-23")
    crew.post(f"runs/{crew.run()}/finish")
    # It was dangerous work after all, and nobody else's time or pay changes.
    crew.post(*day(crew, crew.ann, "2026-11-24", "08:00", "16:00", [crew.hazard], reason="Worked with explosives"))
    waiting = crew.get("timecards", first="2026-11-23")["waiting"]
    assert [(line["code"], line["minutes"], line["amount"]) for line in waiting["lines"]] == [(f"+{crew.hazard}", 480, 12.8)]
    (change,) = crew.get("corrections")
    assert "Office + Hazard" in change["after"] and "Hazard" not in change["before"]
    crew.post("approve-all", {"first": "2026-11-23"})
    crew.post("corrections", {"first": "2026-11-23"})
    late = crew.run("2026-12-07", "2026-12-24")
    assert crew.get(f"runs/{late}")["checks"][0]["gross"] == 12.8


def test_old_time_keeps_its_agreement_and_its_rate(crew):
    for when in WEEKDAYS:
        crew.post(*day(crew, crew.bob, when, "12:00", "20:00"))
    crew.export("2026-11-23")
    # Later he leaves the union, and the contract changes.
    crew.post(f"people/{crew.bob}/job", crew.job(crew.bob, union_id=None, starts="2026-12-14"), PEOPLE)
    form = {
        "name": "Night", "kind": "shift", "how": "amount", "value": "3", "automatic": True, "from_time": "18:00", "to_time": "06:00",
        "agreements": [crew.union],
    }  # fmt: skip
    assert "exported" in crew.refused(f"pay-types/{crew.night}", form | {"starts": "2026-12-01"})
    crew.post(f"pay-types/{crew.night}", form | {"starts": "2026-12-14"})
    crew.post(*day(crew, crew.bob, "2026-11-24", "12:00", "21:00", reason="Stayed longer"))
    lines = {line["code"]: line for line in crew.get("timecards", first="2026-11-23")["waiting"]["lines"]}
    assert lines[f"+{crew.night}"]["amount"] == 1.5 and lines[f"+{crew.night}"]["minutes"] == 60
    crew.post(*day(crew, crew.bob, "2026-12-11", "12:00", "20:00"))
    crew.post(*day(crew, crew.bob, "2026-12-14", "12:00", "20:00"))
    days = {one["day"]: one for one in crew.get(f"timecards/{crew.bob}", first="2026-12-07")["days"]}
    assert days["2026-12-11"]["shifts"][0]["paid_types"] == ["Night"] and days["2026-12-14"]["shifts"][0]["paid_types"] == []


def test_a_week_that_two_periods_share(crew):
    """What is paid for both parts comes to what the whole week is worth."""
    settings = crew.get("basics")["settings"]
    crew.pay_every("semimonthly")
    crew.post("settings", {**settings, "weekly_overtime": "40", "daily_overtime": "8", "daily_double": ""})
    crew.post(*day(crew, crew.ann, "2026-11-30", "08:00", "18:00", [crew.hazard]))
    for when in ("2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"):
        crew.post(*day(crew, crew.ann, when, "08:00", "18:00"))
    parts = [
        line for first in ("2026-11-16", "2026-12-01")
        for line in crew.get(f"timecards/{crew.ann}", first=first)["lines"] if line["code"] == "+OT"
    ]  # fmt: skip
    # $16 of hazard pay over 50 hours is $0.32 an hour, and half of it for 10 hours of overtime.
    assert sum(D(str(line["amount"])) for line in parts) == D("1.60")


def test_what_admins_can_change(crew):
    form = {"name": "Night", "kind": "shift", "how": "percent", "value": "10", "starts": "2026-11-23"}
    assert "already a pay type" in crew.refused("pay-types", form)
    assert "another kind of pay" in crew.refused("pay-types", form | {"name": "Double time"})
    assert "both times" in crew.refused("pay-types", form | {"name": "Late", "automatic": True, "from_time": "18:00"})
    assert "such as 1.5" in crew.refused("pay-types", form | {"name": "Late", "how": "times", "value": "1"})
    found = {type["name"]: type for type in crew.get("pay-types")["types"]}
    assert found["Night"]["rules"][0]["words"] == "$1.50 more an hour from 6 PM to 6 AM. For Trades"
    assert found["Hazard"]["rules"][0]["words"] == "8% more when it is chosen for a shift. For Fort"
    crew.post(*day(crew, crew.ann, "2026-11-23", "08:00", "16:00", [crew.hazard]))
    assert "can't be deleted" in crew.refused(f"pay-types/{crew.hazard}/delete")
    hazard = form | {"name": "Hazard", "kind": "hazard", "value": "8", "agreements": [crew.sca], "ends": "2026-11-22"}
    assert "before it starts" in crew.refused(f"pay-types/{crew.hazard}", hazard)
    assert "People or pay types" in crew.refused(f"setup/agreements/{crew.union}/delete", base=PEOPLE)
    crew.post(f"pay-types/{crew.night}/delete")
    assert [type["name"] for type in crew.get("pay-types")["types"]] == ["Hazard"]
    assert crew.get("pay-types")["notes"][0]["action"] == "Deleted Night"
    with crew.pool.connection() as db:
        db.execute("UPDATE users SET admin_fl = 'N'")
    assert crew.site.get(f"{BASE}/pay-types").status_code == 403
    assert "An admin can" in crew.refused("pay-types", form, status=403)
