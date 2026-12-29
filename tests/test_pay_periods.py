"""Pay period codes and retro pay."""

from datetime import date

import pytest
from .test_payroll import PEOPLE, WEEKDAYS, payroll  # noqa: F401

EARLY, FIRST, NEXT = "2026-11-09", "2026-11-23", "2026-12-07"
BEFORE = [f"2026-11-{day:02}" for day in (9, 10, 11, 12, 13, 16, 17, 18, 19, 20)]
MORE = [f"2026-12-{day:02}" for day in (7, 8, 9, 10, 11, 14, 15, 16, 17, 18)]


@pytest.fixture
def office(payroll):  # noqa: F811
    payroll.labor = payroll.post("labor", {"code": "100", "name": "Office"})["id"]
    return payroll


def add(office, code="WEEKLY", frequency="weekly", **changes):
    form = {"code": code, "name": code.title(), "frequency": frequency, "anchor": "2026-01-05", "pay_delay": 4, **changes}
    return office.post("calendars", form)["id"]


def lines(check, *codes):
    return [(line["code"], line["amount"]) for line in check["lines"] if line["part"] == "pay" and line["code"] in codes]


def raise_pay(office, id, rate, starts, kind="hourly", **more):
    return office.post(f"people/{id}/pay", {"kind": kind, "rate": rate, "starts": starts, "reason": "Raise", **more}, PEOPLE)


# Pay period codes


def test_codes_are_kept(office):
    weekly = add(office)
    assert "already a code WEEKLY" in office.refused("calendars", {"code": "weekly", "name": "x", "frequency": "monthly", "anchor": "2026-01-01", "pay_delay": 1})
    shown = office.get(f"calendars/{weekly}", year=2026)
    assert len(shown["periods"]) == 53 and shown["periods"][0]["pay_day"].startswith("2026-01")
    first = shown["periods"][-1]["first"]
    office.post(f"calendars/{weekly}/pay-day", {"first": first, "pay_day": "2026-12-23"})
    moved = office.get(f"calendars/{weekly}", year=2026)["periods"][-1]
    assert moved["moved"] and moved["pay_day"] == "2026-12-23"
    assert "to 45 days" in office.refused(f"calendars/{weekly}/pay-day", {"first": first, "pay_day": "2027-06-01"})
    office.post(f"calendars/{weekly}/pay-day", {"first": first})
    assert not office.get(f"calendars/{weekly}", year=2026)["periods"][-1]["moved"]
    office.post(f"calendars/{weekly}/delete")
    assert "at least one" in office.refused(f"calendars/{office.get('calendars')[0]['id']}/delete")


def test_each_code_has_its_own_time_and_runs(office):
    weekly = add(office)
    ann, bob = office.hire("Ann", office.labor), office.hire("Bob", office.labor)
    office.post(f"calendars/{weekly}/people", {"employees": [bob], "starts": FIRST})
    office.work(ann, office.labor, WEEKDAYS)
    office.work(bob, office.labor, WEEKDAYS)
    assert [row["name"] for row in office.get("timecards", first=FIRST)["rows"]] == ["Ann"]
    rows = office.get("timecards", first=FIRST, calendar=weekly)["rows"]
    assert [(row["name"], row["total"]) for row in rows] == [("Bob", 40 * 60)]
    office.export(FIRST)
    office.export(FIRST, weekly)
    first, second = office.run(), office.run(pay_day="2026-12-03", calendar=weekly)
    a, b = (office.get(f"runs/{run}") for run in (first, second))
    assert [(c["name"], c["gross"]) for c in a["checks"]] == [("Ann", 1600)]
    assert [(c["name"], c["gross"]) for c in b["checks"]] == [("Bob", 800)]
    assert a["problems"] == b["problems"] == []
    office.post(f"runs/{second}/finish")
    office.post(f"runs/{first}/finish")
    # The periods that were paid stay as they are.
    assert "can't change" in office.refused(f"calendars/{weekly}", {
        "code": "WEEKLY", "name": "Weekly", "frequency": "monthly", "anchor": "2026-01-05", "pay_delay": 4,
    })  # fmt: skip
    assert "Ann is paid through December 6" in office.refused(f"calendars/{weekly}/people", {"employees": [ann, bob], "starts": FIRST})
    assert "people or pay runs" in office.refused(f"calendars/{weekly}/delete")


def test_changing_the_code_pays_every_day_once(office):
    monthly = add(office, "MONTHLY", "monthly", anchor="2026-01-01")
    ann = office.hire("Ann", office.labor, "52,000", "salary")
    office.post(f"runs/{office.run()}/finish")
    assert "is paid through December 6" in office.refused(f"calendars/{monthly}/people", {"employees": [ann], "starts": "2026-12-01"})
    assert "No pay period starts" in office.refused(f"calendars/{monthly}/people", {"employees": [ann], "starts": "2027-01-02"})
    office.post(f"calendars/{monthly}/people", {"employees": [ann]})
    who = next(row for row in office.get(f"calendars/{monthly}")["people"] if row["id"] == ann)
    assert who["next"] == {"starts": "2027-01-01", "code": "MONTHLY"} or date.today() >= date(2027, 1, 1) and who["has"]
    # The last biweekly period ends early, with 9 of its 10 weekdays before January 1.
    office.post(f"runs/{office.run(NEXT, '2026-12-24')}/finish")
    last = office.get(f"runs/{office.run('2026-12-21', '2027-01-08')}")["checks"]
    assert [check["gross"] for check in last] == [1800]
    whole = office.get(f"runs/{office.run('2027-01-01', '2027-02-05', monthly)}")["checks"]
    assert [check["gross"] for check in whole] == [4333.33]
    assert "People have this code" in office.refused(f"calendars/{monthly}", {
        "code": "MONTHLY", "name": "Monthly", "frequency": "monthly", "anchor": "2026-01-01", "pay_delay": 4, "active": False,
    })  # fmt: skip


def test_someone_new_starts_with_a_code(office):
    weekly = add(office)
    personal = {"name": "Cy"}
    job = {"labor_id": office.labor, "hired": "2026-12-02", "job_title": "Clerk"}
    id = office.post("people", {"personal": personal, "job": job, "pay": {"kind": "salary", "rate": "52000"}, "calendar": weekly}, PEOPLE)["id"]
    assert office.get(f"people/{id}", PEOPLE)["calendars"] == [{"starts": "2026-12-02", "code": "WEEKLY"}]
    # Three of the five days of the week they started.
    shown = office.get(f"runs/{office.run('2026-11-30', '2026-12-10', weekly)}")
    assert [check["gross"] for check in shown["checks"]] == [600]


# Retro pay


def paid_twice(office, *pay):
    """Someone who was paid for two pay periods."""
    id = office.hire("Ann", office.labor, *pay)
    hourly = len(pay) < 2
    for first, days, pay_day in ((EARLY, BEFORE, "2026-11-27"), (FIRST, WEEKDAYS, "2026-12-11")):
        if hourly:
            office.work(id, office.labor, days)
            office.export(first)
        office.post(f"runs/{office.run(first, pay_day)}/finish")
    return id


def test_an_hourly_raise_that_dates_back(office):
    ann = paid_twice(office, "20")
    form = {"kind": "hourly", "rate": "22", "starts": "2026-11-16", "reason": "Raise"}
    preview = office.post(f"people/{ann}/pay/preview", form, PEOPLE)
    # A week of the first period, and all of the second.
    assert [row["amount"] for row in preview["periods"]] == [80, 160] and preview["total"] == 240
    assert office.get("retro") == [] and len(office.get(f"people/{ann}", PEOPLE)["rates"]) == 1
    raise_pay(office, ann, "22", "2026-11-16")
    waiting = office.get("retro")
    assert [(row["amount"], row["periods"], row["run_id"]) for row in waiting] == [(240, 2, None)]
    events = str(office.get(f"people/{ann}", PEOPLE))
    assert "$240.00, next regular paycheck" in events
    # The next paycheck has both periods on their own lines.
    run = office.run(NEXT, "2026-12-24")
    shown = office.get(f"runs/{run}")
    check = shown["checks"][0]
    assert lines(check, "RETRO") == [("RETRO", 80), ("RETRO", 160)]
    assert "Nov 9" in next(line["name"] for line in check["lines"] if line["code"] == "RETRO")
    office.work(ann, office.labor, MORE[:1])
    office.export(NEXT)
    done = office.post(f"runs/{run}/finish")
    # The wages were posted with the raise, so the run only pays what is owed.
    assert "Regular wages, Office" not in office.lines(done["transaction"])
    assert office.get("retro") == []
    office.post(f"runs/{run}/void")
    assert office.get("retro")[0]["amount"] == 240


def test_a_salary_on_a_separate_check(office):
    ann = paid_twice(office, "52,000", "salary")
    raise_pay(office, ann, "62,400", EARLY, "salary", retro="separate")
    waiting = office.get("retro")[0]
    assert waiting["amount"] == 800 and waiting["number"]
    check = office.get(f"runs/{waiting['run_id']}")["checks"][0]
    assert check["gross"] == 800 and lines(check, "RETRO") == [("RETRO", 400), ("RETRO", 400)]
    # Extra wages have a flat rate of 22 percent.
    assert next(line["amount"] for line in check["lines"] if line["code"] == "fit" and line["part"] == "tax") == 176
    # Changed our mind: the next paycheck has it, and the extra one is empty.
    office.post(f"retro/{ann}", {"how": "next"})
    assert office.get(f"runs/{waiting['run_id']}")["checks"] == []
    regular = office.get(f"runs/{office.run(NEXT, "2026-12-24")}")["checks"][0]
    assert regular["gross"] == 2400 + 800
    office.post(f"retro/{ann}", {"how": "separate"})
    # A second raise only owes what the first one didn't.
    raise_pay(office, ann, "65,000", EARLY, "salary")
    assert office.get("retro")[0]["amount"] == 1000


def test_a_mistake_is_taken_back(office):
    ann = paid_twice(office, "20")
    raise_pay(office, ann, "19", FIRST)
    assert office.get("retro")[0]["amount"] == -80
    assert "nothing to pay" in office.refused(f"retro/{ann}", {"how": "separate"})
    office.work(ann, office.labor, MORE[:2])
    office.export(NEXT)
    check = office.get(f"runs/{office.run(NEXT, "2026-12-24")}")["checks"][0]
    assert lines(check, "BACK") == [("BACK", -80)] and check["gross"] == 16 * 19 - 80


def test_retro_pay_goes_away_with_what_it_was_for(office):
    ann = paid_twice(office, "52,000", "salary")
    raise_pay(office, ann, "62,400", EARLY, "salary")
    newest = office.get("runs")[0]["id"]
    office.post(f"runs/{newest}/void")
    assert office.get("retro")[0]["amount"] == 400
    # The period is paid again at the new salary.
    assert office.get(f"runs/{office.run(FIRST, '2026-12-11')}")["checks"][0]["gross"] == 2400 + 400


def test_a_correction_after_retro_pay(office):
    ann = paid_twice(office, "20")
    raise_pay(office, ann, "22", FIRST)
    shift = {"labor_id": office.labor, "starts": "08:00", "stops": "17:00"}
    office.post(f"timecards/{ann}/day", {"day": "2026-12-04", "shifts": [shift], "reason": "Stayed longer"})
    assert "corrected, but that isn't posted" in office.refused(
        f"people/{ann}/pay", {"kind": "hourly", "rate": "23", "starts": FIRST, "reason": "Raise"}, PEOPLE
    )
    office.post(f"timecards/{ann}/approve", {"first": FIRST})
    office.post("corrections", {"first": FIRST})
    # One more hour at the new rate, which is overtime, next to 80 hours at $2 more.
    check = office.get(f"runs/{office.run(NEXT, '2026-12-24')}")["checks"][0]
    assert lines(check, "RETRO", "OT") == [("OT", 33), ("RETRO", 160)] and check["gross"] == 193
