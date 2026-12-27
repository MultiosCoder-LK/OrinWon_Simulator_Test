"""Leave types that admins set up, balances and what changes them."""

from datetime import date
from decimal import Decimal as D

import pytest

from orinwon.pages import InputError
from sections.payroll.engine import leave
from sections.payroll.engine.leave import Event, Person, Rule, events_of
from sections.payroll.engine.people import Rate
from sections.payroll.engine.periods import Settings

from .test_payroll import WEEKDAYS, payroll  # noqa: F401

PERIOD = "2026-11-23"
TYPE = {"id": 1, "code": "PTO", "name": "PTO"}


def someone(hired="2024-03-10", ended=None, kind="hourly", **more):
    employee = {
        "id": 1, "name": "Ann", "hired": date.fromisoformat(hired), "ended": ended and date.fromisoformat(ended),
        "rates": [Rate(date.fromisoformat(hired), kind, D(20))],
    }  # fmt: skip
    return Person(employee, **more)


def history(rules, person, until, earned_until=None):
    ends = earned_until and date.fromisoformat(earned_until)
    events = events_of(Settings(), person, TYPE | {"rules": rules}, date.fromisoformat(until), ends)
    return [(str(event.day), event.kind, event.hours, event.balance) for event in events]


def test_a_part_for_hours_worked():
    worked = {date(2026, 11, 23): 480, date(2026, 11, 24): 450, date(2026, 12, 8): 1800}
    rules = [Rule(date(2026, 1, 1), "hours", D(1))]
    # 15.5 hours are 0.5167, which rounds up, because laws that require it say at least.
    assert history(rules, someone(worked=worked), "2026-12-25") == [
        ("2026-12-06", "earned", D("0.52"), D("0.52")), ("2026-12-20", "earned", D(1), D("1.52")),
    ]  # fmt: skip


def test_a_salary_counts_as_eight_hours_a_day_less_leave():
    person = someone(kind="salary", off=[(date(2026, 11, 26), "PTO", 480), (date(2026, 11, 27), "SICK", 240)])
    found = history([Rule(date(2026, 11, 23), "hours", D(1), D(34))], person, "2026-12-06")
    assert found == [("2026-11-26", "taken", -8, -8), ("2026-12-06", "earned", 2, -6)]


def test_each_period_with_a_limit_and_more_after_years_of_service():
    rules = [Rule(date(2026, 2, 23), "period", D(4), steps=((24, D(6)),), most=D(13))]
    # Two years of service are up on March 10.
    assert history(rules, someone(), "2026-04-19") == [
        ("2026-03-01", "earned", 4, 4), ("2026-03-15", "earned", 6, 10), ("2026-03-29", "earned", 3, 13), ("2026-04-12", "earned", 0, 13),
    ]  # fmt: skip


def test_each_year_with_what_carries_over():
    rules = [Rule(date(2025, 7, 2), "year", D(40), carry=D(16))]
    person = someone(off=[(date(2025, 8, 1), "PTO", 600)])
    assert history(rules, person, "2026-06-30") == [
        ("2025-07-02", "granted", 40, 40), ("2025-08-01", "taken", -10, 30),
        ("2026-01-01", "lost", -14, 16), ("2026-01-01", "granted", 40, 56),
    ]  # fmt: skip
    # Only the part of the year that is left, or from one anniversary to the next.
    assert history([Rule(date(2025, 7, 2), "year", D(40), prorate=True)], someone(), "2025-12-31")[0][2] == D("20.05")
    by_hire = history([Rule(date(2025, 1, 1), "year", D(40), year_from="hired", carry=D(0))], someone(), "2026-03-10")
    assert [row[:3] for row in by_hire] == [
        ("2025-01-01", "granted", 40), ("2025-03-10", "lost", -40), ("2025-03-10", "granted", 40),
        ("2026-03-10", "lost", -40), ("2026-03-10", "granted", 40),
    ]  # fmt: skip


def test_new_rules_leave_what_was_earned():
    rules = [Rule(date(2026, 1, 1), "year", D(40)), Rule(date(2026, 7, 1), "year", D(80)), Rule(date(2027, 1, 4), "period", D(3))]
    assert [row[:3] for row in history(rules, someone(), "2027-01-20")] == [
        ("2026-01-01", "granted", 40), ("2027-01-01", "granted", 80), ("2027-01-17", "earned", 3),
    ]  # fmt: skip


def test_nothing_is_earned_before_or_after_working_here():
    person = someone("2026-11-25", "2026-12-15")
    assert history([Rule(date(2020, 1, 1), "period", D(3))], person, "2027-03-01") == [("2026-12-06", "earned", 3, 3)]
    person = someone("2026-11-25", "2026-12-15", worked={date(2026, 12, 14): 1800})
    assert history([Rule(date(2020, 1, 1), "hours", D(1))], person, "2027-03-01") == [("2026-12-15", "earned", 1, 1)]


def test_adjustments_and_someone_without_it():
    person = someone(adjustments={1: [Event(date(2026, 5, 1), "adjusted", D("12.5"), "Old system")]})
    rules = [Rule(date(2026, 1, 1))]
    assert history(rules, person, "2026-12-31") == [("2026-05-01", "adjusted", D("12.5"), D("12.5"))]
    person.without.add(1)
    assert history(rules, person, "2026-12-31") == []


def test_rules_in_words():
    rule = Rule(date(2026, 1, 1), "hours", D(1), most=D(80), carry=D(40), wait_days=90)
    assert leave.in_words(rule) == (
        "1 h for every 30 h worked. Stops at 80 h. Up to 40 h carries over into the next year. Can be taken after 90 days"
    )


# Through the website


@pytest.fixture
def shop(payroll):  # noqa: F811
    payroll.office = payroll.post("labor", {"code": "100", "name": "Office"})["id"]
    payroll.ann = payroll.hire("Ann", payroll.office)
    return payroll


def set_rule(shop, code="PTO", name="PTO", paid=True, active=True, **rule):
    rule = {"starts": "2026-01-05", "method": "none"} | rule
    return shop.post(f"leave/types{f'/{code}' if code else ''}", {"name": name, "paid": paid, "active": active, "rule": rule})["code"]


def balance(shop, person, code="PTO", first=PERIOD):
    rows = shop.get(f"timecards/{person}", first=first)["leave"]
    return next((row for row in rows if row["code"] == code), None)


def take(shop, person, day, hours="8", code="PTO", **more):
    return {"day": day, "shifts": [], "time_off": [{"code": code, "hours": hours}] if hours else [], **more}


def adjust(shop, person, hours, how="set", code="PTO", day="2026-11-01"):
    shop.post(f"leave/people/{person}/adjust", {"code": code, "day": day, "how": how, "hours": hours, "reason": "Old system"})


def test_admins_decide_the_types(shop):
    assert shop.get("basics")["time_off"] == ["PTO", "SICK", "HOL"]
    jury = shop.post("leave/types", {"name": "Jury duty"})["code"]
    shop.post("leave/types/PTO", {"name": "Vacation"})
    assert shop.get("basics")["codes"][jury] == "Jury duty" and shop.get("basics")["codes"]["PTO"] == "Vacation"
    assert "already" in shop.refused("leave/types", {"name": "vacation"})
    assert "another kind of pay" in shop.refused("leave/types", {"name": "Overtime"})
    day = f"timecards/{shop.ann}/day"
    shop.post(day, take(shop, shop.ann, "2026-11-23", code=jury))
    shop.post(f"leave/types/{jury}", {"name": "Jury duty", "active": False})
    assert jury not in shop.get("basics")["time_off"]
    # What is on a timecard already stays, but it can't be chosen for another day.
    shop.post(day, take(shop, shop.ann, "2026-11-23", "4", jury))
    assert "Choose the kind" in shop.refused(day, take(shop, shop.ann, "2026-11-24", code=jury))
    assert "on timecards" in shop.refused(f"leave/types/{jury}/delete")
    assert "whether it is paid" in shop.refused(f"leave/types/{jury}", {"name": "Jury duty", "paid": False})
    unused = shop.post("leave/types", {"name": "Volunteering"})["code"]
    shop.post(f"leave/types/{unused}/delete")
    actions = [note["action"] for note in shop.get("leave")["notes"]]
    assert actions[0] == "Deleted Volunteering" and "Renamed PTO to Vacation" in actions
    # Its wages get an account of their own.
    shop.work(shop.ann, shop.office, ["2026-11-24"])
    shop.export(PERIOD)
    assert shop.account_numbers()["Jury duty wages, Office"] == "600100"


def test_only_admins(shop):
    with shop.pool.connection() as db:
        db.execute("UPDATE users SET admin_fl = 'N'")
    for path in ("leave", "leave/file", f"leave/people/{shop.ann}"):
        assert shop.site.get(f"/api/sections/payroll/payroll/{path}").status_code == 403, path
    shop.refused("leave/types", {"name": "More"}, status=403)
    shop.refused(f"leave/people/{shop.ann}/adjust", {"code": "PTO", "day": "2026-11-01", "how": "add", "hours": "8", "reason": "Me"}, status=403)
    assert shop.site.get("/api/sections/payroll/payroll/me/leave").status_code == 400


def test_a_timecard_shows_the_balance(shop):
    assert shop.get(f"timecards/{shop.ann}", first=PERIOD)["leave"] == []
    set_rule(shop)
    set_rule(shop, "SICK", "Sick", method="hours", hours="1")
    adjust(shop, shop.ann, "20")
    shop.work(shop.ann, shop.office, WEEKDAYS[:9])
    shop.post(f"timecards/{shop.ann}/day", take(shop, shop.ann, "2026-12-04"))
    pto, sick = balance(shop, shop.ann), balance(shop, shop.ann, "SICK")
    assert (pto["before"], pto["earned"], pto["taken"], pto["balance"]) == (20, 0, 8, 12)
    assert (sick["earned"], sick["balance"]) == (2.4, 2.4)
    # The next period starts with what is left, and this one knows what is entered for later.
    shop.post(f"timecards/{shop.ann}/day", take(shop, shop.ann, "2026-12-07", "3"))
    assert balance(shop, shop.ann)["planned"] == 3
    after = balance(shop, shop.ann, first="2026-12-07")
    assert (after["before"], after["taken"], after["balance"]) == (12, 3, 9)


def test_more_than_there_is(shop):
    set_rule(shop)
    adjust(shop, shop.ann, "10")
    day = f"timecards/{shop.ann}/day"
    shop.post(day, take(shop, shop.ann, "2026-12-01"))
    assert "has 2.00 h of PTO left" in shop.refused(day, take(shop, shop.ann, "2026-12-02", "3"))
    # An earlier day counts what is taken later.
    assert "2.00 h" in shop.refused(day, take(shop, shop.ann, "2026-11-23", "3"))
    assert balance(shop, shop.ann)["balance"] == 2
    set_rule(shop, below=True, starts="2026-01-05")
    shop.post(day, take(shop, shop.ann, "2026-12-02", "3"))
    assert balance(shop, shop.ann)["balance"] == -1
    set_rule(shop, wait_days=365)
    assert "can take PTO from January 5, 2027" in shop.refused(day, take(shop, shop.ann, "2026-12-03", "1"))
    shop.post(f"leave/people/{shop.ann}/types", {"code": "PTO", "gets": False})
    assert "doesn't get PTO" in shop.refused(day, take(shop, shop.ann, "2026-12-03", "1"))
    assert balance(shop, shop.ann) is None


def test_correcting_paid_time_corrects_the_balance(shop):
    set_rule(shop)
    set_rule(shop, "SICK", "Sick", method="hours", hours="1")
    adjust(shop, shop.ann, "20")
    shop.work(shop.ann, shop.office, WEEKDAYS[:9])
    shop.post(f"timecards/{shop.ann}/day", take(shop, shop.ann, "2026-12-04"))
    shop.export(PERIOD)
    run = shop.run()
    check = shop.post(f"runs/{run}/finish") and shop.get(f"runs/{run}")["checks"][0]
    assert balance(shop, shop.ann)["balance"] == 12

    day = f"timecards/{shop.ann}/day"
    worked = [{"labor_id": shop.office, "starts": "08:00", "stops": "16:00"}]
    shop.post(day, {"day": "2026-12-04", "shifts": worked, "reason": "They did work"})
    assert balance(shop, shop.ann)["balance"] == 20 and balance(shop, shop.ann, "SICK")["balance"] == 2.67
    notes = [note["action"] for note in shop.get(f"leave/people/{shop.ann}")["notes"]]
    assert notes[1] == (
        "PTO on Dec 4, 2026: 8.00 h to 0.00 h. Balance on Dec 6, 2026 went from 12.00 h to 20.00 h. Reason: They did work"
    )
    assert "Sick on Dec 4, 2026: hours worked changed. Balance on Dec 6, 2026 went from 2.40 h to 2.67 h" in notes[0]
    # The pay statement keeps what it said, and undoing the correction in payroll doesn't touch the timecard.
    assert shop.get(f"statements/{check['id']}")["leave"][0] == {"name": "PTO", "earned": 0, "taken": 8, "balance": 12}
    shop.post("approve-all", {"first": PERIOD})
    shop.post("corrections", {"first": PERIOD})
    shop.post("exports/undo", {"first": PERIOD})
    assert balance(shop, shop.ann)["balance"] == 20
    shop.post(f"runs/{run}/void")
    assert balance(shop, shop.ann)["balance"] == 20


def test_unpaid_leave_costs_nothing(shop):
    unpaid = shop.post("leave/types", {"name": "Unpaid leave", "paid": False})["code"]
    shop.work(shop.ann, shop.office, WEEKDAYS[:9])
    shop.post(f"timecards/{shop.ann}/day", take(shop, shop.ann, "2026-12-04", code=unpaid))
    done = shop.export(PERIOD)
    assert shop.lines(done["transaction"]) == {"Regular wages, Office": 1440, "Accrued wages": -1440}
    run = shop.run()
    check = shop.get(f"runs/{run}")["checks"][0]
    assert check["gross"] == 1440 and [line["amount"] for line in check["lines"] if line["name"] == "Unpaid leave"] == [0]
    shop.post(f"runs/{run}/finish")
    # Correcting it to paid leave pays the day.
    shop.post(f"timecards/{shop.ann}/day", take(shop, shop.ann, "2026-12-04", reason="Had PTO left"))
    shop.post("approve-all", {"first": PERIOD})
    assert shop.lines(shop.post("corrections", {"first": PERIOD})["transaction"]) == {"PTO wages, Office": 160, "Accrued wages": -160}


def test_leave_of_someone_with_a_salary(shop):
    eve = shop.hire("Eve", shop.office, "52,000", "salary")
    unpaid = shop.post("leave/types", {"name": "Unpaid leave", "paid": False})["code"]
    set_rule(shop, method="period", hours="4")
    assert "salary" in shop.refused(f"timecards/{eve}/day", {
        "day": "2026-12-01", "shifts": [{"labor_id": shop.office, "starts": "08:00", "stops": "16:00"}],
    })  # fmt: skip
    shop.post(f"timecards/{eve}/day", take(shop, eve, "2026-12-01"))
    assert balance(shop, eve)["taken"] == 8
    # Paid leave goes on with the salary, so there is nothing to export.
    run = shop.run()
    draft = shop.get(f"runs/{run}")
    assert draft["problems"] == [] and draft["checks"][0]["gross"] == 2000
    shop.post(f"timecards/{eve}/day", take(shop, eve, "2026-12-02", code=unpaid))
    line = shop.get(f"runs/{run}")["checks"][0]["lines"][0]
    assert (line["name"], line["amount"]) == ("Salary, less 8.00 h of unpaid leave", 1800)
    shop.post(f"runs/{run}/finish")
    assert "Void it before" in shop.refused(f"timecards/{eve}/day", take(shop, eve, "2026-12-02", "4", unpaid))
    shop.post(f"timecards/{eve}/day", take(shop, eve, "2026-12-03", "4"))


def test_rules_that_change(shop):
    set_rule(shop, method="period", hours="4")
    # Two periods ended by November 22 have 4 hours each if the rules start on October 26.
    set_rule(shop, method="period", hours="4", starts="2026-01-01")
    rules = lambda: [(r["starts"], r["hours"]) for t in shop.get("leave")["types"] if t["code"] == "PTO" for r in t["rules"]]  # noqa: E731
    assert rules() == [("2026-01-01", 4)]  # The only rule can start earlier.
    set_rule(shop, method="period", hours="4", starts="2026-12-01")
    assert rules() == [("2026-01-01", 4)]  # Nothing changed.
    set_rule(shop, method="period", hours="5", starts="2026-12-07")
    assert rules() == [("2026-12-07", 5), ("2026-01-01", 4)]
    assert "December 7" in shop.refused("leave/types/PTO", {"name": "PTO", "rule": {"starts": "2026-06-01", "method": "none"}})
    before = balance(shop, shop.ann)
    assert before["earned"] == 4
    assert balance(shop, shop.ann, first="2026-12-07")["earned"] == 5
    assert "how many hours" in shop.refused("leave/types/PTO", {"name": "PTO", "rule": {"starts": "2026-12-08", "method": "year"}})
    steps = [{"months": 5, "hours": "6"}, {"months": 2, "hours": "5"}]
    rule = {"starts": "2026-12-08", "method": "year", "hours": "4", "steps": steps}
    assert "from 1 up" in shop.refused("leave/types/PTO", {"name": "PTO", "rule": rule})
    adjust(shop, shop.ann, "1", "add")
    assert "has to keep them" in shop.refused("leave/types/PTO", {"name": "PTO"})


def test_adjusting(shop):
    path, form = f"leave/people/{shop.ann}/adjust", {"code": "PTO", "day": "2026-11-01", "how": "add", "hours": "8", "reason": "Gift"}
    assert "no balance" in shop.refused(path, form)
    set_rule(shop, starts="2026-02-01")
    assert "reason" in shop.refused(path, form | {"reason": " "})
    assert "starts on February 1" in shop.refused(path, form | {"day": "2026-01-15"})
    assert "today or an earlier" in shop.refused(path, form | {"day": "2090-01-01"})
    for how, hours in (("add", "8"), ("take", "3"), ("set", "11")):
        shop.post(path, form | {"how": how, "hours": hours})
    found = shop.get(f"leave/people/{shop.ann}")
    assert [event["hours"] for event in found["balances"][0]["events"]] == [6, -3, 8]
    assert found["balances"][0]["events"][0]["who"] and "set the balance to 11.00 h" in found["notes"][0]["action"]
    assert "already" in shop.refused(path, form | {"how": "set", "hours": "11"})


def test_people_see_their_own(shop):
    set_rule(shop)
    adjust(shop, shop.ann, "9")
    with shop.pool.connection() as db:
        db.execute("UPDATE pay_employees SET user_id = (SELECT id FROM users ORDER BY id LIMIT 1) WHERE id = %s", (shop.ann,))
        db.execute("UPDATE users SET admin_fl = 'N'")
    mine = shop.get("me/leave")
    assert mine["balances"][0]["balance"] == 9 and mine["notes"] == [] and mine["balances"][0]["events"][0]["who"] == ""
    assert shop.get("me", first=PERIOD)["card"]["leave"][0]["balance"] == 9


def test_the_example_has_leave(payroll):  # noqa: F811
    payroll.post("example")
    found = payroll.get("leave")
    assert all({row["name"] for row in person["balances"]} == {"PTO", "Sick"} for person in found["people"])
    assert all(row["balance"] > 0 for person in found["people"] for row in person["balances"])
    assert payroll.site.get("/api/sections/payroll/payroll/leave/file").status_code == 200
    payroll.post("example/remove")
    assert all(not type["rules"] for type in payroll.get("leave")["types"])


def test_a_day_that_isnt_saved_leaves_nothing_behind(shop):
    set_rule(shop)
    shop.refused(f"timecards/{shop.ann}/day", take(shop, shop.ann, "2026-12-01"))
    assert shop.get(f"timecards/{shop.ann}", first=PERIOD)["days"][8]["time_off"] == []
    assert shop.get(f"leave/people/{shop.ann}")["notes"] == [] and InputError
