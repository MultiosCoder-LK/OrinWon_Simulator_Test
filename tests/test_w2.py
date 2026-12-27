"""Tips, the overtime premium and Form W-2."""

import io
from decimal import Decimal

import pytest
from openpyxl import load_workbook

from sections.payroll.engine import timecards, w2
from sections.payroll.engine.federal import W4, YEARS
from sections.payroll.engine.paycheck import Enrollment, Line, work_out
from sections.payroll.engine.periods import Settings
from tests.test_payroll import BASE, LEDGER, PEOPLE, WEEKDAYS, amounts, payroll, salary, shift  # noqa: F401

D = Decimal
EMPLOYER = {"name": "Example Diner LLC", "ein": "001234567", "address": "1 Example Street\nAlbany NY 12207", "states": {"NY": "00-1"}}
PERSON = {"ssn": "0101", "street": "2 Example Street, Albany NY 12207"}


# The overtime premium that federal law requires


def federal(week, **rules):
    return sum(piece.flsa_minutes for piece in timecards.split(week, Settings(**rules))) / 60


def days(first, last, start="08:00", stop="17:00"):
    return [shift(f"2026-12-{day:02}", start, stop) for day in range(first, last + 1)]


def test_only_time_over_40_hours_has_a_federal_premium():
    assert federal(days(7, 11)) == 5  # 45 hours
    # Overtime after 8 hours a day is a state's rule. Four days of 10 hours are 40 hours.
    daily = {"daily_overtime": D(8)}
    assert federal(days(7, 10, "07:00", "17:00"), **daily) == 0
    # A fifth day of 8 hours is regular pay there, but federal law requires a premium for it, which the daily one covers.
    assert federal([*days(7, 10, "07:00", "17:00"), shift("2026-12-11", "08:00", "16:00")], **daily) == 8
    # 9 hours on five days are 45 hours, of which 5 were paid at a premium.
    assert federal(days(7, 11), **daily) == 5
    # Nothing counts that wasn't paid at a premium, and each week starts over.
    assert federal(days(7, 11), weekly_overtime=D(44)) == 1
    assert federal([*days(7, 11), *days(14, 18)]) == 10


def test_a_week_that_is_split_between_pay_periods_counts_once():
    week = [*days(7, 10, "07:00", "17:00"), shift("2026-12-11", "08:00", "16:00")]
    settings = Settings(daily_overtime=D(8))
    whole = timecards.split(week, settings)
    first = timecards.split(week[:4], settings)
    assert whole[: len(first)] == first


# Tips on a paycheck


def cash(amount):
    return Line("pay", "CTIPS", "Cash tips already received", D(amount), labor_id=1, tip_code="102")


def test_cash_tips_are_taxed_but_not_paid_again():
    plain = work_out(YEARS[2026], 26, W4(), [salary(1000)], [], [], {})
    tipped = work_out(YEARS[2026], 26, W4(), [salary(1000), cash(400)], [], [], {})
    same = work_out(YEARS[2026], 26, W4(), [salary(1400)], [], [], {})
    found = amounts(tipped)
    assert found["tax", "ss"] == found["employer_tax", "ss"] == D("86.80")
    assert found["tax", "fit"] == amounts(same)["tax", "fit"] > amounts(plain)["tax", "fit"]
    assert tipped.net == same.net - 400
    paid = work_out(YEARS[2026], 26, W4(), [salary(1000), Line("pay", "TIPS", "Tips", D(400), labor_id=1)], [], [], {})
    assert paid.net == same.net


def test_taxes_on_tips_that_the_pay_doesnt_cover():
    plans = [Enrollment(1, "Life", "after_tax", "amount", D(10))]
    short = work_out(YEARS[2026], 26, W4(), [salary(100), cash(2000)], plans, [], {})
    found = amounts(short)
    # The taxes on the $100 are withheld, and what is left goes to Social Security and Medicare on tips first.
    assert short.net == 0 and not short.problems and found["tax", "fit"] == 0
    assert found["employer_tax", "ss"] == D("130.20") and found["employer_tax", "medicare"] == D("30.45")
    assert found["tax", "ss"] + found["tax", "medicare"] == 100
    assert any("$60.65" in note for note in short.notes)

    before = {
        (line.part, line.code): (line.base or D(0), line.amount) for line in short.lines
    }  # fmt: skip
    later = work_out(YEARS[2026], 26, W4(), [salary(1000)], [], [], before)
    usual = work_out(YEARS[2026], 26, W4(), [salary(1000)], [], [], {})
    assert usual.net - later.net == D("60.65")


def test_the_limit_for_social_security_counts_wages_before_tips():
    before = {("tax", "ss"): (D(183_000), D(0)), ("employer_tax", "ss"): (D(183_000), D(0))}
    check = work_out(YEARS[2026], 26, W4(), [salary(1000), cash(900)], [], [], before)
    sums = w2.Sums()
    sums.add_check([vars(line) | {"kind": None, "tax_base": None} for line in check.lines])
    assert sums.base["tax", "ss"] == 1500 and sums.social_security_tips == 500


def test_two_occupations_at_most():
    assert w2._tip_codes({"102": D(5), "101": D(9), "104": D(1)}) == ["101", "102"]
    assert w2._tip_codes({"102": D(5), "101": D(9), "000": D(1)}) == ["101", "000"]
    assert w2._tip_codes({"000": D(1)}) == ["000"]


# The whole way through the website


@pytest.fixture
def diner(payroll):  # noqa: F811
    with payroll.pool.connection() as db:
        db.execute("UPDATE pay_employer SET name = '', ein = '', address = ''")
        db.execute("DELETE FROM pay_state_ids")
    payroll.labor = payroll.post("labor", {"code": "100", "name": "Dining room"})["id"]
    return payroll


def paid(diner, **person):
    """A waiter in New York with overtime, both kinds of tips and three plans."""
    id = diner.hire("Wen", diner.labor, "20", state="NY", tip_code="102", **person)
    for name, kind, own, theirs in (("401(k)", "401k", "50", "25"), ("HSA", "hsa", "10", "5"), ("Roth", "roth", "20", "0")):
        plan = diner.post("plans", {"name": name, "kind": kind})["id"]
        diner.post(f"employees/{id}/plans/{plan}", {"employee_value": own, "employer_value": theirs})
    diner.work(id, diner.labor, WEEKDAYS, "08:00", "17:00")  # 45 hours a week
    diner.export("2026-11-23")
    run = diner.run()
    diner.post(f"runs/{run}/additions", {"employee_id": id, "code": "TIPS", "amount": "300"})
    diner.post(f"runs/{run}/additions", {"employee_id": id, "code": "CTIPS", "amount": "120", "tip_code": "101"})
    return id, run, diner.post(f"runs/{run}/finish")


def test_from_the_pay_run_to_the_form(diner):
    id, run, done = paid(diner)
    check = diner.get(f"runs/{run}")["checks"][0]
    lines = {line["code"]: line for line in check["lines"] if line["part"] == "pay"}
    # 10 hours at $30 are $300, of which a third is the premium.
    assert (lines["OT"]["amount"], lines["OT"]["premium"], lines["REG"]["premium"]) == (300, 100, 0)
    gross = 1600 + 300 + 300 + 120
    assert check["gross"] == gross

    form = diner.get(f"w2s/2026/{id}")["form"]
    boxes, coded = form["boxes"], {item["code"]: item["amount"] for item in form["box12"]}
    assert boxes["5"] == boxes["3"] + boxes["7"] == gross - 10
    assert boxes["7"] == 420 and boxes["1"] == gross - 10 - 50
    assert boxes["4"] == pytest.approx(round((gross - 10) * 0.062, 2)) and boxes["6"] == pytest.approx(33.5, abs=0.01)
    assert coded == {"D": 50, "W": 15, "AA": 20, "TP": 420, "TT": 100}
    assert form["retirement"] and form["tip_codes"] == ["102", "101"]
    assert form["states"][0]["state"] == "NY" and form["states"][0]["wages"] == boxes["1"]
    assert any("Paid" in item["label"] or "New York" in item["label"] for item in form["box14"])

    # Tips that the company held go out of a liability. Cash tips never were in the books.
    entry = diner.lines(done["transaction"])
    assert entry["Tips held for employees"] == 300 and not any("Cash" in name or "already" in name for name in entry)
    assert sum(entry.values()) == pytest.approx(0)
    statement = diner.get(f"statements/{check['id']}")
    assert statement["for_return"] == {"premium": 100, "tips": 420}
    span = {"first": "2026-01-01", "last": "2026-12-31"}
    assert diner.get("reports/tips", **span)["rows"] == [["Wen", "101, 102", 300, 120, 420, 300, 100]]
    assert not any("tips" in row[0].lower() for row in diner.get("reports/taxes", **span)["rows"])


def test_issuing_and_correcting(diner):
    id, run, _ = paid(diner)
    found = diner.get("w2s", year=2026)
    assert found["rows"][0]["status"] == "draft" and len(found["rows"][0]["problems"]) == 5
    assert found["states"] == [{"state": "NY", "name": "New York"}] and found["due"] == "2027-02-01"
    assert "Wen" in diner.refused("w2s/2026/issue", {"employees": [id]})
    assert "12-3456789" in diner.refused("employer", EMPLOYER | {"ein": "12"})
    diner.post("employer", EMPLOYER)
    form = diner.personal(id)
    assert "four digits" in diner.refused(f"people/{id}/personal", form | {"ssn": "123"}, PEOPLE)
    diner.post(f"people/{id}/personal", form | PERSON, PEOPLE)
    assert diner.post("w2s/2026/issue", {"employees": [id]}) == {"issued": 1}
    assert diner.post("w2s/2026/issue", {"employees": [id]}) == {"issued": 0}
    shown = diner.get(f"w2s/2026/{id}")
    assert shown["status"] == "issued" and shown["issued"]["mark"] == ""
    assert shown["form"]["employee"]["ssn"] == "XXX-XX-0101" and shown["form"]["employer"]["ein"] == "00-1234567"

    # A new address is a reissued statement, and another amount a corrected one.
    diner.post(f"people/{id}/personal", form | PERSON | {"street": "3 Example Street"}, PEOPLE)
    assert diner.get(f"w2s/2026/{id}")["mark"] == "REISSUED STATEMENT"
    assert "union" in diner.refused(f"w2s/2026/{id}/entries", {"box": "14", "amount": "5"}).lower()
    diner.post(f"w2s/2026/{id}/entries", {"box": "12DD", "amount": "4,000"})
    shown = diner.get(f"w2s/2026/{id}")
    assert (shown["status"], shown["mark"]) == ("changed", "CORRECTED")
    assert "DD" not in {item["code"] for item in shown["issued"]["form"]["box12"]}
    diner.post("w2s/2026/issue", {"employees": [id]})
    assert diner.get(f"w2s/2026/{id}")["issued"]["mark"] == "CORRECTED"

    # Voiding the run leaves the form that was issued on record, and says that it no longer fits.
    diner.post(f"runs/{run}/void")
    assert diner.get(f"w2s/2026/{id}")["status"] == "changed" and diner.get("w2s", year=2026)["rows"] == []
    diner.post(f"w2s/2026/{id}/withdraw")
    assert "isn't issued" in diner.refused(f"w2s/2026/{id}/withdraw")


def test_everyone_sees_only_their_own(diner):
    with diner.pool.connection() as db:
        me = db.execute("SELECT id FROM users").fetchone()["id"]
    id, run, _ = paid(diner, user_id=me, **PERSON)
    other = diner.hire("Ola", diner.labor, "52000", "salary", **PERSON)
    extra = diner.post("runs", {"kind": "extra", "pay_day": "2026-12-18"})["id"]
    diner.post(f"runs/{extra}/additions", {"employee_id": other, "code": "BONUS", "amount": "900"})
    diner.post(f"runs/{extra}/finish")
    diner.post("employer", EMPLOYER)
    diner.post("w2s/2026/issue", {"employees": [other]})

    def as_admin(flag):
        with diner.pool.connection() as db:
            db.execute("UPDATE users SET admin_fl = %s", (flag,))

    as_admin("N")
    status = lambda path: diner.site.get(f"{BASE}/{path}").status_code  # noqa: E731
    # Not issued to them yet, and never someone else's.
    assert diner.get("me/w2s") == {"online": False, "chosen": None, "rows": []}
    assert status("me/w2s/2026") == 404
    for path in ("w2s", "w2s?year=2026", f"w2s/2026/{id}", f"w2s/2026/{other}", "w2-file?year=2026"):
        assert status(path) == 403, path
    for path in ("w2s/2026/issue", f"w2s/2026/{id}/withdraw", f"w2s/2026/{id}/entries", "employer"):
        diner.refused(path, {"employees": [id], "box": "10", "amount": "1"}, status=403)

    as_admin("Y")
    diner.post("w2s/2026/issue", {"employees": [id]})
    as_admin("N")
    mine = diner.get("me/w2s/2026")
    assert mine["issued"]["form"]["employee"]["name"] == "Wen" and mine["most_social_security"] == 11439
    assert [row["year"] for row in diner.get("me/w2s")["rows"]] == [2026]
    diner.post("me/w2-choice", {"online": True})
    assert diner.get("me/w2s")["online"]

    as_admin("Y")
    assert {row["form"]["employee"]["name"]: row["online"] for row in diner.get("w2s", year=2026)["rows"]} == {"Ola": False, "Wen": True}
    diner.post(f"w2s/2026/{id}/withdraw")
    as_admin("N")
    assert status("me/w2s/2026") == 404 and diner.get("me/w2s")["rows"] == []


@pytest.mark.parametrize("year", [2024, 2025, 2026])
def test_each_year_has_its_own_form(diner, year):
    id = diner.hire("Wen", diner.labor, "20", tip_code="102", hired=f"{year}-01-01")
    run = diner.post("runs", {"kind": "extra", "pay_day": f"{year}-06-15"})["id"]
    diner.post(f"runs/{run}/additions", {"employee_id": id, "code": "TIPS", "amount": "500"})
    diner.post(f"runs/{run}/finish")
    form = diner.get(f"w2s/{year}/{id}")["form"]
    coded, other = [item["code"] for item in form["box12"]], [item["label"] for item in form["box14"]]
    assert form["boxes"]["7"] == 500 and form["boxes"]["5"] == 500 and "3" not in form["boxes"]
    assert (coded, other, form["tip_codes"]) == {
        2024: ([], [], []), 2025: ([], ["Cash tips reported"], []), 2026: (["TP"], [], ["102"]),
    }[year]  # fmt: skip
    sheet = load_workbook(io.BytesIO(diner.site.get(f"{BASE}/w2-file", params={"year": year}).content)).active
    header = [cell.value for cell in sheet[5]]
    assert sheet["A6"].value == "Wen" and ("14b Occupation codes" in header) == (year == 2026)


def test_totals_match_the_paychecks(payroll):  # noqa: F811
    diner = payroll
    diner.post("example")
    basics = diner.get("basics")
    period = next(p for p in basics["periods"] if p["last"] <= basics["today"])
    diner.export(period["first"])
    run = diner.run(period["first"], period["last"])
    diner.post(f"runs/{run}/finish")
    year = int(period["last"][:4])
    found = diner.get("w2s", year=year)
    report = diner.get("reports/employees", first=f"{year}-01-01", last=f"{year}-12-31")["total"]
    boxes = found["totals"]["boxes"]
    assert [boxes[box] for box in ("1", "2", "4", "5", "6")] == pytest.approx([report[place] for place in (2, 3, 5, 6, 7)])
    places = {row["locality"] for each in found["rows"] for row in each["form"]["states"] if row.get("locality")}
    assert places == {"New York City", "Philadelphia"}


def test_tips_need_an_occupation(diner):
    id = diner.hire("Wen", diner.labor)
    run = diner.post("runs", {"kind": "extra", "pay_day": "2026-06-15"})["id"]
    tips = {"employee_id": id, "code": "TIPS", "amount": "500"}
    assert "occupation" in diner.refused(f"runs/{run}/additions", tips)
    assert "list" in diner.refused(f"runs/{run}/additions", tips | {"tip_code": "999"})
    diner.post(f"runs/{run}/additions", tips | {"tip_code": "000"})
