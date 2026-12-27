"""Form 941 and the states' quarterly figures. See docs/payroll.md."""

import io
from datetime import date
from decimal import Decimal as D

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader

from orinwon.pages import InputError
from sections.payroll.engine import irs_forms, quarters
from sections.payroll.engine.quarters import Quarter
from tests.test_payroll import BASE, WEEKDAYS, payroll  # noqa: F401
from tests.test_w2 import EMPLOYER

FALL = Quarter(2026, 4)
LATER = date(2027, 1, 15)


def test_due_dates():
    assert [quarters.due(Quarter(2026, number)) for number in (1, 2, 3)] == [date(2026, 4, 30), date(2026, 7, 31), date(2026, 11, 2)]
    # January 31, 2027 is a Sunday.
    assert quarters.due(FALL) == date(2027, 2, 1) and quarters.due_if_deposited(FALL) == date(2027, 2, 10)
    assert quarters.due_if_deposited(Quarter(2026, 1)) == date(2026, 5, 11)
    # New Jersey doesn't move its day, and Michigan's is the 25th.
    assert quarters.due(FALL, 30, True) == date(2027, 1, 30) and quarters.due(FALL, 25) == date(2027, 1, 25)
    assert (FALL.before(), Quarter(2027, 1).before()) == (Quarter(2026, 3), FALL)


@pytest.mark.parametrize("typed, city", [
    ("1 Example Street\nAlbany NY 12207", "Albany"), ("1 Example Street, Suite 2, New York, NY 10001-1234", "New York"),
    ("1 Example Street\nNew York, NY 10001", "New York"), ("Somewhere", None), ("1 Example Street\nAlbany", None),
])  # fmt: skip
def test_addresses(typed, city):
    found = quarters.split_address(typed)
    assert (found and found["city"]) == city


@pytest.fixture
def team(payroll):  # noqa: F811
    """Ann in New York is paid by the hour, with tips and a health plan, and Eve in Texas has a high salary."""
    with payroll.pool.connection() as db:
        db.execute("UPDATE pay_employer SET name = '', ein = '', address = '', deposits = ''")
        db.execute("TRUNCATE pay_filings, pay_state_ids")
        db.execute("DELETE FROM pay_state_rates")
    payroll.office = payroll.post("labor", {"code": "100", "name": "Office"})["id"]
    payroll.ann = payroll.hire("Ann", payroll.office, "21.37", state="NY", tip_code="102", ssn="0101")
    payroll.eve = payroll.hire("Eve", payroll.office, "260,000", "salary", state="TX")
    plan = payroll.post("plans", {"name": "Medical", "kind": "health"})["id"]
    payroll.post(f"employees/{payroll.ann}/plans/{plan}", {
        "employee_unit": "amount", "employee_value": "33.33", "employer_unit": "amount", "employer_value": "0", "match_cap": "",
    })  # fmt: skip
    payroll.post("employer", EMPLOYER)
    payroll.work(payroll.ann, payroll.office, WEEKDAYS, stops="16:20")
    payroll.export("2026-11-23")
    payroll.one = payroll.run()
    tips = {"employee_id": payroll.ann, "code": "CTIPS", "amount": "150.55"}
    payroll.post(f"runs/{payroll.one}/additions", tips)
    payroll.post(f"runs/{payroll.one}/finish")
    payroll.two = payroll.run("2026-12-07", "2026-12-24")
    payroll.post(f"runs/{payroll.two}/finish")
    return payroll


def look(team, form="941", quarter=FALL):
    with team.pool.connection() as db:
        return quarters.find(db, quarter, form, LATER)


def test_form_941_adds_up(team):
    form = look(team)
    lines = form["lines"]
    checks = [check for run in (team.one, team.two) for check in team.get(f"runs/{run}")["checks"]]
    taken = {}
    for line in (line for check in checks for line in check["lines"]):
        key = line["part"], line["code"]
        taken[key] = taken.get(key, 0) + D(str(line["amount"]))
    assert lines["1"] == 1  # Only Eve was paid for the period with December 12.
    assert lines["3"] == taken["tax", "fit"]
    assert lines["5b.1"] == D("150.55") and lines["5a.1"] + lines["5b.1"] == lines["5c.1"]
    assert lines["5a.2"] == quarters.cents(lines["5a.1"] * D("0.124"))
    # What line 12 says is what was withheld and added, but for cents of the employer's half.
    both = sum(taken["tax", code] + taken["employer_tax", code] for code in ("ss", "medicare"))
    assert abs(lines["12"] - lines["3"] - both) <= D("0.04")
    assert abs(lines["7"]) <= D("0.04") and lines["9"] == 0
    assert sum(day["tax"] for day in form["days"]) == sum(month["tax"] for month in form["months"]) == lines["12"]
    assert all(row["matches"] for row in form["bridge"] if row.get("total"))
    assert form["ledger"] and all(row["runs"] == row["ledger"] for row in form["ledger"])
    assert form["problems"] == [] and form["schedule"]["kind"] == "monthly"


def test_deposits_count_against_the_oldest_quarter(team):
    line = look(team)["lines"]["12"]
    assert look(team)["deposited"] == 0
    owed = {row["name"]: row for row in team.get("owed")}
    paid = {str(owed["Medicare payable"]["id"]): "20.00", str(owed["Social Security payable"]["id"]): "80.00"}
    team.post("owed", {"day": "2026-12-15", "reference": "", "amounts": paid})
    form = look(team)
    assert form["deposited"] == 100 and form["balance"] == line - 100
    # Paying the state doesn't count.
    team.post("owed", {"day": "2026-12-15", "reference": "", "amounts": {str(owed["New York income tax payable"]["id"]): "5.00"}})
    assert look(team)["deposited"] == 100


def test_the_irs_form(team):
    form = look(team)
    fields = PdfReader(io.BytesIO(irs_forms.form_941(form))).get_fields()
    text = {name.split(".")[-1]: field.get("/V") for name, field in fields.items()}
    dollars, rest = f"{form['lines']['12']:,.2f}".split(".")
    assert (text["f1_49[0]"], text["f1_50[0]"]) == (dollars, rest)
    assert (text["f1_6[0]"], text["f1_7[0]"], text["f1_8[0]"]) == ("Albany", "NY", "12207")
    # Nothing is filled in for the bank account, the signature or the designee.
    assert not any(text.get(f"f1_{number}[0]") for number in (57, 58)) and not any(text.get(f"f2_{n}[0]") for n in range(10, 25))
    other = PdfReader(io.BytesIO(irs_forms.schedule_b(form))).get_fields()
    days = {name.split(".")[-1]: field.get("/V") for name, field in other.items()}
    # December is the third month. Its 11th day is ten pairs of fields after 143.
    first = next(day["tax"] for day in form["days"] if day["day"] == date(2026, 12, 11))
    assert days["f1_163[0]"] + "." + days["f1_164[0]"] == f"{first:,.2f}"
    assert days["f1_207[0]"] + "." + days["f1_208[0]"] == f"{form['lines']['12']:,.2f}"


def test_states(team):
    york = look(team, "NY")
    (row,) = york["rows"]
    assert row["ssn"] == "XXX-XX-0101" and row["income_tax"] == york["totals"]["income_tax"] > 0
    assert row["gross"] - row["wages"] == D("66.66") or row["gross"] - row["wages"] == D("33.33")
    assert york["about"]["report"] == "NYS-45" and york["unemployment"] is None
    assert any("rate that New York gave you" in problem for problem in york["problems"])
    texas = look(team, "TX")
    # 10,000 in each run. The limit of Texas is 9,000 a year.
    assert (texas["totals"]["wages"], texas["totals"]["taxable"], texas["totals"]["excess"]) == (20_000, 9000, 11_000)
    assert not texas["has_income_tax"]
    with team.pool.connection() as db:
        db.execute("INSERT INTO pay_state_rates (state, year, percent) VALUES ('TX', 2026, 2.7)")
    texas = look(team, "TX")
    assert texas["unemployment"] == 243 and any("Post the difference" in problem for problem in texas["problems"])
    file = team.site.get(f"{BASE}/quarters/2026/4/NY/wages")
    assert load_workbook(io.BytesIO(file.content)).active["A6"].value == "Ann"
    assert team.site.get(f"{BASE}/quarters/2026/4/CA").status_code == 404


def test_a_change_after_filing_shows(team):
    with team.pool.connection() as db:
        with pytest.raises(InputError, match="ends on"):
            quarters.mark_filed(db, 1, FALL, "941", date(2026, 12, 26), "", date(2026, 12, 26))
        user = db.execute("SELECT id FROM users LIMIT 1").fetchone()["id"]
        quarters.mark_filed(db, user, FALL, "941", LATER, "A1", LATER)
    assert look(team)["filed"] == {"day": LATER, "reference": "A1", "changed": False}
    team.post(f"runs/{team.two}/void")
    assert look(team)["filed"]["changed"]
    team.post("quarters/2026/4/941/not-filed")
    assert look(team)["filed"] is None


def test_how_often_to_deposit(team):
    with team.pool.connection() as db:
        db.execute("UPDATE pay_runs SET pay_day = '2025-02-11' WHERE id = %s", (team.one,))
        lookback = quarters._schedule(db, FALL)
        assert lookback["lookback"] == quarters._lines_941(db, Quarter(2025, 1))[0]["12"] > 0
        assert (lookback["from"], lookback["to"]) == (date(2024, 7, 1), date(2025, 6, 30))
        db.execute("UPDATE pay_check_lines SET amount = 100000 WHERE code = 'fit' AND check_id IN (SELECT id FROM pay_checks WHERE run_id = %s)", (team.two,))
        assert quarters._schedule(db, FALL)["reached"] == date(2026, 12, 24)
    assert look(team)["schedule"]["kind"] == "semiweekly"


def test_only_admins_and_the_overview(team):
    found = team.get("quarters", year=2026, quarter=4)
    assert [form["form"] for form in found["forms"]] == ["941", "NY", "TX"]
    assert found["forms"][0]["due"] == "2027-02-01"
    assert team.site.get(f"{BASE}/quarters/2026/4/941/form-941.pdf").content.startswith(b"%PDF")
    with team.pool.connection() as db:
        db.execute("UPDATE users SET admin_fl = 'N'")
    for path in ("quarters", "quarters/2026/4/941", "quarters/2026/4/941/form-941.pdf", "quarters/2026/4/NY/wages", "corrections"):
        assert team.site.get(f"{BASE}/{path}").status_code == 403, path
