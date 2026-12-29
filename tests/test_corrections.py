"""Time that is corrected after it was exported or paid. See docs/payroll.md."""

import pytest

from tests.test_payroll import WEEKDAYS, payroll  # noqa: F401

FIRST, NEXT = "2026-11-23", "2026-12-07"


@pytest.fixture
def paid(payroll):  # noqa: F811
    """Ann was paid for two weeks of 40 hours at $20."""
    payroll.office = payroll.post("labor", {"code": "100", "name": "Office"})["id"]
    payroll.ann = payroll.hire("Ann", payroll.office)
    payroll.work(payroll.ann, payroll.office, WEEKDAYS)
    payroll.export(FIRST)
    payroll.original = payroll.get("timecards", first=FIRST)["export"]["entry"]["id"]
    payroll.first_run = payroll.run()
    payroll.post(f"runs/{payroll.first_run}/finish")
    return payroll


def set_day(payroll, day, stops, reason="Forgot to punch", refused=False):  # noqa: F811
    shifts = [{"labor_id": payroll.office, "starts": "08:00", "stops": stops}] if stops else []
    call = payroll.refused if refused else payroll.post
    return call(f"timecards/{payroll.ann}/day", {"day": day, "shifts": shifts, "reason": reason})


def post_them(payroll):  # noqa: F811
    payroll.post("approve-all", {"first": FIRST})
    return payroll.post("corrections", {"first": FIRST})


def test_only_the_difference_is_paid(paid):
    before = paid.lines(paid.original)
    assert "reason" in set_day(paid, "2026-11-24", "18:00", reason=" ", refused=True)
    set_day(paid, "2026-11-24", "18:00")
    waiting = paid.get("timecards", first=FIRST)["waiting"]
    # Two more hours in a week of 40 are overtime.
    assert [(line["code"], line["minutes"], line["amount"]) for line in waiting["lines"]] == [("OT", 120, 60)]
    assert "isn't approved" in paid.refused("corrections", {"first": FIRST})
    late = paid.run(NEXT, "2026-12-24")
    assert any("isn't posted yet" in warning for warning in paid.get(f"runs/{late}")["warnings"])
    done = post_them(paid)
    # The entry of the export stays as it was, and the difference has one of its own.
    assert paid.lines(paid.original) == before
    assert sorted(paid.lines(done["transaction"]).values()) == [-60, 60]
    run = paid.get(f"runs/{late}")
    (check,) = run["checks"]
    (line,) = [line for line in check["lines"] if line["part"] == "pay"]
    assert (check["gross"], line["minutes"], line["premium"]) == (60, 120, 20)
    assert "corrected Nov 23 to Dec 6, 2026" in line["name"]
    assert not any("posted" in warning for warning in run["warnings"])
    paid.post(f"runs/{late}/finish")
    # Nothing is left in accrued wages, and nothing is paid twice.
    owed = paid.get(f"timecards/{paid.ann}", first=FIRST)["correction"]
    assert not owed["open"] and sum(row["left_amount"] for row in owed["rows"]) == 0
    assert {row["code"]: (row["exported"], row["corrected"], row["now"], row["paid"]) for row in owed["rows"]} == {
        "REG": (4800, 0, 4800, 4800), "OT": (0, 120, 120, 120),
    }  # fmt: skip
    (change,) = paid.get("corrections")
    assert "4:00 PM" in change["before"] and "6:00 PM" in change["after"] and change["reason"] == "Forgot to punch"
    assert change["runs"] == ["PR1002"] and change["who"] and change["entry"]["id"] == done["transaction"]
    assert paid.refused("corrections", {"first": FIRST}).startswith("There are no corrections")


def test_less_time_comes_off_the_next_pay(paid):
    set_day(paid, "2026-11-24", "14:00", "Left early")
    set_day(paid, "2026-11-25", None, "Was not here")
    entry = paid.lines(post_them(paid)["transaction"])
    assert sorted(entry.values()) == [-200, 200] and entry["Accrued wages"] == 200
    alone = paid.run(NEXT, "2026-12-24")
    # There is no pay to take it off yet.
    assert "take off $200.00 more" in paid.get(f"runs/{alone}")["problems"][0]
    assert "take off" in paid.refused(f"runs/{alone}/finish")
    paid.work(paid.ann, paid.office, ["2026-12-07", "2026-12-08"])
    paid.export(NEXT)
    (check,) = paid.get(f"runs/{alone}")["checks"]
    assert check["gross"] == 320 - 200
    assert next(line for line in check["lines"] if line["code"] == "ss")["base"] == 120
    paid.post(f"runs/{alone}/finish")
    history = [note["action"] for note in paid.get(f"timecards/{paid.ann}", first=FIRST)["notes"]]
    assert any(note.startswith("Corrected Nov 25 from 8:00 AM–4:00 PM Office to nothing. Reason: Was not here") for note in history)


def test_voiding_and_taking_back(paid):
    set_day(paid, "2026-11-24", "17:00")
    done = post_them(paid)
    late = paid.run(NEXT, "2026-12-24")
    paid.post(f"runs/{late}/finish")
    assert "PR1002" in paid.refused("exports/undo", {"first": FIRST})
    paid.post(f"runs/{late}/void")
    # Only the correction goes back. It waits to be posted again.
    paid.post("exports/undo", {"first": FIRST})
    with paid.pool.connection() as db:
        voided = "SELECT voided FROM ledger_transactions WHERE id = %s"
        assert [db.execute(voided, (id,)).fetchone()["voided"] for id in (done["transaction"], paid.original)] == [True, False]
    assert paid.get("timecards", first=FIRST)["waiting"]["lines"][0]["minutes"] == 60
    # A second change of the same day adds up with the first.
    set_day(paid, "2026-11-24", "18:00", "Later still")
    post_them(paid)
    assert len(paid.get("corrections")) == 2
    again = paid.run(NEXT, "2026-12-24")
    assert paid.get(f"runs/{again}")["checks"][0]["gross"] == 60


def test_back_to_what_it_was(paid):
    set_day(paid, "2026-11-24", "17:00")
    set_day(paid, "2026-11-24", "16:00", "It was right")
    assert paid.get("timecards", first=FIRST)["waiting"]["lines"] == []
    assert post_them(paid)["transaction"] is None
    assert paid.get("timecards", first=FIRST)["waiting"] is None and len(paid.get("corrections")) == 2


def test_before_it_is_paid(payroll):  # noqa: F811
    """A correction of time that isn't paid yet goes with that period's own run."""
    payroll.office = payroll.post("labor", {"code": "100", "name": "Office"})["id"]
    payroll.ann = payroll.hire("Ann", payroll.office)
    payroll.work(payroll.ann, payroll.office, WEEKDAYS)
    payroll.export(FIRST)
    own, late = payroll.run(), payroll.run(NEXT, "2026-12-24")
    set_day(payroll, "2026-11-24", "17:00")
    post_them(payroll)
    assert payroll.get(f"runs/{own}")["checks"][0]["gross"] == 1600 + 30
    assert payroll.get(f"runs/{late}")["checks"] == []


def test_overtime_reaches_into_the_next_period(payroll):  # noqa: F811
    payroll.office = payroll.post("labor", {"code": "100", "name": "Office"})["id"]
    payroll.ann = payroll.hire("Ann", payroll.office)
    settings = payroll.get("basics")["settings"]
    payroll.pay_every("semimonthly")
    payroll.post("settings", {**settings, "weekly_overtime": "40", "daily_overtime": "", "daily_double": ""})
    # Nov 30 is a Monday, and the next period starts on Dec 1.
    payroll.work(payroll.ann, payroll.office, ["2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"])
    for first in ("2026-11-16", "2026-12-01"):
        payroll.export(first)
    set_day(payroll, "2026-11-30", "18:00")
    lines = payroll.get("timecards", first="2026-12-01")["waiting"]["lines"]
    assert {line["code"]: line["minutes"] for line in lines} == {"REG": -120, "OT": 120}
    payroll.post("approve-all", {"first": "2026-12-01"})
    done = payroll.lines(payroll.post("corrections", {"first": "2026-12-01"})["transaction"])
    assert done["Accrued wages"] == -20


def test_last_years_pay(paid):
    """Taking last year's pay off this year's doesn't correct last year's taxes, so there is a warning. Paying more is fine."""
    late = paid.run("2026-12-21", "2027-01-08")

    def warned():
        return any("paid too much in 2026" in warning for warning in paid.get(f"runs/{late}")["warnings"])

    # From 8 regular hours to 10 on one day, and to a day of 12: regular time goes down when overtime goes up.
    set_day(paid, "2026-11-24", "20:00")
    set_day(paid, "2026-11-27", "15:00")
    post_them(paid)
    assert not warned()
    set_day(paid, "2026-11-24", None, "Was not here")
    post_them(paid)
    assert warned()
