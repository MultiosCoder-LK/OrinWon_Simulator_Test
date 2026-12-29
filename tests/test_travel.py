"""Trips and expense reports, from the first receipt to the bill in accounting, and trips with their quotes."""

import json
from datetime import date, timedelta
from urllib.parse import quote

import pytest

from .conftest import Site, key_in, passcode_in
from .test_payroll import payroll  # noqa: F401

BASE = "/api/sections/travel/travel-expense"
BOOKS = "/api/sections/accounting/accounting-system"
TODAY = date.today()
SOON, LATER = str(TODAY + timedelta(days=30)), str(TODAY + timedelta(days=33))
RECEIPT = b"%PDF-1.4 a receipt"


class Person:
    def __init__(self, site):
        self.site = site

    def get(self, path, base=BASE, status=200):
        response = self.site.get(f"{base}/{path}")
        assert response.status_code == status, response.text
        return response.json()

    def post(self, path, body=None, base=BASE):
        response = self.site.post(f"{base}/{path}", json=body or {})
        assert response.status_code in (200, 204), response.text
        return response.json() if response.content else None

    def refused(self, path, body=None, status=400):
        response = self.site.post(f"{BASE}/{path}", json=body or {})
        assert response.status_code == status, response.text
        return response.json()["detail"]

    def category(self, name):
        return next(row["id"] for row in self.get("basics")["categories"] if row["name"] == name)

    def spend(self, name="Meals", amount="20", form=None, **more):
        body = {"form": form, "category": self.category(name), "day": str(TODAY), "merchant": "Corner Cafe", "amount": amount}
        return self.post("expenses", body | more)["id"]

    def attach(self, id, content=RECEIPT, name="taxi.pdf", to="expenses"):
        headers = {"X-Document": quote(json.dumps({"name": name})), "Content-Type": "application/octet-stream"}
        return self.site.post(f"{BASE}/{to}/{id}/files", content=content, headers=headers)

    def report(self, **more):
        return self.post("forms/new/report", {"title": "Client visit", "purpose": "See the Denver client", **more})["id"]

    def trip(self, **more):
        dates = {"starts": SOON, "ends": LATER}
        return self.post("forms/new/trip", {"title": "Denver", "purpose": "See the client", **dates, **more})["id"]

    def decide(self, form, approve=True, note=""):
        self.post(f"forms/{form}/decide", {"version": self.get(f"forms/{form}")["version"], "approve": approve, "note": note})

    def cost(self, trip, name="Airfare", amount="420", **more):
        return self.post(f"forms/{trip}/costs", {"category": self.category(name), "amount": amount, **more})["id"]


class Company:
    """An admin, and three people with a login: Ann, her manager Mia, and Pat in Accounts Payable."""


@pytest.fixture
def company(payroll, inbox, accounts):  # noqa: F811
    app = payroll.site.app
    with payroll.pool.connection() as db:
        db.execute("TRUNCATE travel_forms, travel_expenses, travel_vendors CASCADE")
        db.execute("DELETE FROM travel_categories WHERE id > 13")
        db.execute("UPDATE travel_settings SET receipt_from = 75, quote_from = 75")
    made = Company()
    made.pool, made.app, made.admin = payroll.pool, app, Person(payroll.site)
    labor = payroll.post("labor", {"code": "100", "name": "Office"})["id"]
    ids = {}
    for name in ("Mia Manager", "Ann Traveler", "Pat Payer"):
        short = name.split()[0].lower()
        email = f"{short}@example.com"
        site = Site(app)
        site.post("/api/register", json={"email": email})
        key = key_in(inbox()[-1])
        site.post("/api/passcode", json={"account": email})
        assert site.post("/api/login", json={"account": email, "passcode": passcode_in(inbox()[-1]), "private_key": key}).status_code == 204
        ids[short] = payroll.hire(name, labor)
        setattr(made, short, Person(site))
        with payroll.pool.connection() as db:
            user = accounts.find_id(email)
            db.execute("UPDATE pay_employees SET user_id = %s WHERE id = %s", (user, ids[short]))
            group = "Accounts Payable" if short == "pat" else "Travelers"
            db.execute("INSERT INTO user_groups (name, access) VALUES ('Travelers', '{\"travel\": \"own\"}') ON CONFLICT DO NOTHING")
            db.execute("INSERT INTO user_group_members (group_id, user_id) SELECT id, %s FROM user_groups WHERE name = %s", (user, group))
    with payroll.pool.connection() as db:
        db.execute("UPDATE hr_people SET manager_id = %s WHERE employee_id IN (%s, %s)", (ids["mia"], ids["ann"], ids["pat"]))
    made.ids = ids
    yield made
    with payroll.pool.connection() as db:
        db.execute("TRUNCATE travel_forms, travel_expenses, travel_vendors CASCADE")
        db.execute("DELETE FROM user_groups WHERE name = 'Travelers'")


def numbers(company):
    return {row["id"]: row["number"] for row in company.admin.get("basics", BOOKS)["accounts"]}


def test_a_report_is_approved_and_paid_back(company):
    ann, mia, pat = company.ann, company.mia, company.pat
    report = ann.report()
    ann.spend("Taxi and ride share", "80.50", report)
    assert "Add a receipt" in ann.refused(f"forms/{report}/submit")
    taxi = ann.get(f"forms/{report}")["expenses"][0]
    assert ann.attach(taxi["id"]).status_code == 200
    ann.spend("Mileage in your own car", "", report, miles="100", merchant="", day="2026-06-30")
    ann.spend("Hotel", "300", report, paid_by="card", merchant="Sample Inn", note="Lost the receipt")
    ann.post(f"forms/{report}/submit")
    shown = ann.get(f"forms/{report}")
    assert (shown["status"], shown["waits_for"], shown["total"], shown["owed"]) == ("manager", "Mia Manager", 453, 153)
    assert "Take it back first" in ann.refused("expenses", {"form": report, "category": 1, "day": str(TODAY), "amount": "5"})

    # Accounts Payable sees it, but it is the manager's turn.
    assert "manager" in pat.refused(f"forms/{report}/decide", {"version": shown["version"]})
    assert [row["id"] for row in mia.get("approvals")["waiting"]] == [report] and pat.get("approvals")["waiting"] == []
    mia.decide(report)
    assert "Accounts Payable" in mia.refused(f"forms/{report}/decide", {"version": shown["version"] + 1})
    assert [row["id"] for row in pat.get("approvals")["waiting"]] == [report]
    pat.decide(report)

    done = pat.get(f"forms/{report}")
    assert done["status"] == "to_pay" and done["posted"]["bill"]["total"] == 153 and done["posted"]["entry"]["total"] == 300
    bill = pat.get(f"transactions/{done['posted']['bill']['id']}", BOOKS)
    assert bill["source"] == "travel" and bill["reference"] == "EXP-1001"
    entry = pat.get(f"transactions/{done['posted']['entry']['id']}", BOOKS)
    assert sum(line["debit"] or 0 for line in entry["lines"]) == 300
    # It can't be changed in accounting, only undone where it came from.
    refused = company.admin.site.post(f"{BOOKS}/transactions/{bill['id']}/void", json={"version": bill["version"]})
    assert refused.status_code == 400 and "Travel & Expense" in refused.json()["detail"]
    assert [step["action"] for step in done["steps"]] == ["Started", "Submitted", "Approved", "Approved"]

    bank = next(id for id, number in numbers(company).items() if number == "1000")
    paid = {"day": str(TODAY), "party": bill["party_id"], "account": bank, "paid": [{"document": bill["id"], "amount": "153"}]}
    pat.post("payments/bill_payment", paid, BOOKS)
    assert ann.get(f"forms/{report}")["status"] == "paid"
    assert "pay" in pat.refused(f"forms/{report}/undo", {"version": done["version"], "note": "Wrong"}).lower()
    # Paying an employee back isn't something for a 1099.
    with company.pool.connection() as db:
        assert db.execute("SELECT box FROM ledger_vendor_tax").fetchone()["box"] == "none"


def test_an_approval_can_be_undone(company):
    report = company.ann.report()
    company.ann.spend(form=report)
    company.ann.post(f"forms/{report}/submit")
    company.mia.decide(report)
    company.pat.decide(report)
    before = company.pat.get(f"forms/{report}")
    company.ann.refused(f"forms/{report}/undo", {"version": before["version"], "note": "x"}, 403)
    company.pat.post(f"forms/{report}/undo", {"version": before["version"], "note": "Wrong account"})
    after = company.pat.get(f"forms/{report}")
    assert after["raw_status"] == "payable" and after["posted"]["bill"] is None
    assert company.pat.get(f"transactions/{before['posted']['bill']['id']}", BOOKS)["status"] == "voided"
    company.pat.decide(report)
    # The second report of the same person goes to the same vendor.
    with company.pool.connection() as db:
        assert db.execute("SELECT count(*) AS n FROM ledger_parties WHERE name LIKE 'Ann Traveler%'").fetchone()["n"] == 1


def test_sent_back_and_taken_back(company):
    ann, mia = company.ann, company.mia
    report = ann.report()
    ann.spend(form=report)
    ann.post(f"forms/{report}/submit")
    version = ann.get(f"forms/{report}")["version"]
    assert "Say what has to change" in mia.refused(f"forms/{report}/decide", {"version": version, "approve": False})
    mia.decide(report, False, "Which client?")
    shown = ann.get(f"forms/{report}")
    assert shown["status"] == "returned" and shown["steps"][-1]["note"] == "Which client?" and shown["can_edit"]
    ann.post(f"forms/{report}/submit")
    seen = mia.get(f"forms/{report}")["version"]
    ann.post(f"forms/{report}/take-back")
    ann.spend("Meals", "90", report, note="No receipt given")
    ann.post(f"forms/{report}/submit")
    assert "changed since" in mia.refused(f"forms/{report}/decide", {"version": seen})


def test_nobody_approves_their_own(company):
    pat, mia, admin = company.pat, company.mia, company.admin
    report = pat.report()
    pat.spend(form=report)
    pat.post(f"forms/{report}/submit")
    mia.decide(report)
    assert "own" in pat.refused(f"forms/{report}/decide", {"version": pat.get(f"forms/{report}")["version"]})
    admin.decide(report)
    assert pat.get(f"forms/{report}")["status"] == "to_pay"
    # A manager who is in Accounts Payable too doesn't approve twice.
    with company.pool.connection() as db:
        db.execute("UPDATE hr_people SET manager_id = %s WHERE employee_id = %s", (company.ids["pat"], company.ids["ann"]))
    report = company.ann.report()
    company.ann.spend(form=report)
    company.ann.post(f"forms/{report}/submit")
    pat.decide(report)
    assert "someone else" in pat.refused(f"forms/{report}/decide", {"version": pat.get(f"forms/{report}")["version"]})


def test_others_see_nothing(company):
    ann, mia = company.ann, company.mia
    report = ann.report()
    expense = ann.spend(form=report)
    receipt = ann.attach(expense).json()["id"]
    assert ann.site.get(f"{BASE}/files/{receipt}").content == RECEIPT
    # A draft isn't the manager's business yet.
    mia.get(f"forms/{report}", status=400)
    mia.get(f"files/{receipt}", status=400)
    ann.post(f"forms/{report}/submit")
    mia.get(f"forms/{report}")
    assert mia.site.get(f"{BASE}/files/{receipt}").content == RECEIPT
    mia.refused(f"forms/{report}", {"title": "Changed"}, 403)
    assert mia.site.post(f"{BASE}/forms/{report}/take-back").status_code == 403
    assert mia.get("forms?kind=report&everyone=true") == []
    assert len(company.pat.get("forms?kind=report&everyone=true")) == 1
    # Pat's own report isn't visible to Ann in any way.
    other = company.pat.report()
    loose = company.pat.spend()
    ann.get(f"forms/{other}", status=400)
    ann.refused(f"expenses/{loose}/delete")
    ann.refused("expenses-move", {"expenses": [loose], "form": None})
    ann.refused("forms/new/report", {"title": "For Pat", "employee": company.ids["pat"]}, 403)
    assert ann.site.get(f"{BASE}/setup").status_code == 403
    assert ann.site.post(f"{BASE}/setup/mileage", json={"starts": "2028-01-01", "rate": "0.8"}).status_code == 403
    with company.pool.connection() as db:
        assert RECEIPT not in bytes(db.execute("SELECT content FROM travel_files").fetchone()["content"])


def test_what_an_expense_needs(company):
    ann = company.ann
    miles = ann.spend("Mileage in your own car", "", miles="10", merchant="", day="2026-07-01")
    euros = ann.spend("Meals", "100", currency="eur", exchange="1.08", day="2026-01-05")
    ann.spend("Meals", "100", currency="eur", exchange="1.08", day="2026-01-05")
    shown = {row["id"]: row for row in ann.get("home")["expenses"]}
    assert shown[miles]["amount"] == 7.6 and shown[euros]["amount"] == 108
    assert any("same day" in text for text in shown[euros]["warnings"]) and any("days old" in text for text in shown[euros]["warnings"])
    body = {"category": ann.category("Meals"), "day": str(TODAY), "merchant": "Cafe", "amount": "5"}
    for wrong, words in (
        ({"day": str(TODAY + timedelta(days=2))}, "later than today"), ({"amount": "0"}, "what it cost"), ({"merchant": " "}, "who was paid"),
        ({"currency": "euro"}, "three letters"), ({"currency": "EUR"}, "how many dollars"), ({"category": 999}, "what kind"),
    ):  # fmt: skip
        assert words in ann.refused("expenses", body | wrong)
    assert ann.attach(miles, name="page.html").status_code == 400
    report = ann.report()
    ann.post("expenses-move", {"expenses": [miles, euros], "form": report})
    assert ann.get(f"forms/{report}")["items"] == 2
    ann.post(f"forms/{report}/delete")
    assert len(ann.get("home")["expenses"]) == 3  # They only leave the report.


def test_a_trip_is_approved_with_its_quotes(company):
    ann, mia, pat = company.ann, company.mia, company.pat
    trip = ann.trip()
    assert "what the trip will cost" in ann.refused(f"forms/{trip}/submit")
    flight = ann.cost(trip, vendor="Sample Air")
    ann.cost(trip, "Meals", "60")
    ann.cost(trip, "Hotel", "300", note="The client's rate, by phone")
    assert "Upload a quote" in ann.refused(f"forms/{trip}/submit")
    quote = ann.attach(flight, b"%PDF-1.4 a quote", "fare.pdf", "costs").json()["id"]
    # A draft isn't the manager's business yet, and its costs are only Ann's to change.
    mia.get(f"files/{quote}", status=400)
    ann.post(f"costs/{flight}", {"category": ann.category("Airfare"), "vendor": "Sample Air", "amount": "410.50"})
    ann.post(f"forms/{trip}/submit")
    shown = mia.get(f"forms/{trip}")
    assert shown["total"] == 770.5 and [row["warnings"] for row in shown["costs"]] == [[], [], ["No quote"]]
    assert shown["costs"][0]["quotes"][0]["file_name"] == "fare.pdf"
    for approver in (mia, pat):
        assert approver.site.get(f"{BASE}/files/{quote}").content == b"%PDF-1.4 a quote"
    assert mia.site.post(f"{BASE}/costs/{flight}/delete").status_code == 403
    assert mia.site.post(f"{BASE}/files/{quote}/delete").status_code == 403
    assert "Take it back first" in ann.refused(f"costs/{flight}/delete")
    assert "Take it back first" in ann.refused(f"forms/{trip}/costs", {"category": 1, "amount": "5"})
    assert ann.attach(flight, to="costs").status_code == 400
    with company.pool.connection() as db:
        assert b"a quote" not in bytes(db.execute("SELECT content FROM travel_files").fetchone()["content"])
    mia.decide(trip)
    pat.decide(trip)
    done = ann.get(f"forms/{trip}")
    assert done["status"] == "approved" and done["can_report"] and done["posted"] == {"bill": None, "entry": None}

    # Its report shows what was approved.
    report = ann.report(trip=trip)
    ann.spend("Airfare", "412", report, note="Emailed")
    ann.post(f"forms/{report}/submit")
    assert [(row["id"], row["total"]) for row in mia.get(f"forms/{report}")["related"]] == [(trip, 770.5)]


def test_changing_a_trip(company):
    ann = company.ann
    trip = ann.trip()
    flight = ann.cost(trip)
    for wrong, words in (({"category": 999}, "what kind"), ({"amount": "0"}, "what it costs"), ({"amount": "9999999"}, "Check the amount")):
        assert words in ann.refused(f"forms/{trip}/costs", {"category": 1, "amount": "5"} | wrong)
    assert ann.attach(flight, name="page.html", to="costs").status_code == 400
    quote = ann.attach(flight, to="costs").json()["id"]
    ann.post(f"files/{quote}/delete")
    assert ann.get(f"forms/{trip}")["costs"][0]["quotes"] == []
    ann.attach(flight, to="costs")
    # Someone else's trip looks like one that isn't there.
    company.mia.refused(f"costs/{flight}/delete")
    company.mia.refused(f"forms/{trip}/costs", {"category": 1, "amount": "5"})
    assert "Choose a trip" in ann.refused(f"forms/{ann.report()}/costs", {"category": 1, "amount": "5"})
    ann.post(f"forms/{trip}/submit")
    company.admin.decide(trip)
    company.admin.decide(trip)
    # An approved trip can change, and then needs approval again.
    ann.post(f"forms/{trip}/take-back")
    ann.post(f"costs/{flight}/delete")
    assert ann.get(f"forms/{trip}")["costs"] == [] and ann.get(f"forms/{trip}")["status"] == "draft"
    ann.post(f"forms/{trip}/delete")
    with company.pool.connection() as db:
        assert db.execute("SELECT count(*) AS n FROM travel_files").fetchone()["n"] == 0


def test_setup(company):
    admin, pat = company.admin, company.pat
    setup = admin.get("setup")
    assert setup["settings"]["receipt_from"] == 75
    spending = next(row["id"] for row in setup["accounts"] if row["spending"])
    other = next(row["id"] for row in setup["accounts"] if not row["spending"])
    made = pat.post("setup/categories", {"name": "Laundry", "account_id": spending, "most": "40"})["id"]
    assert "already" in pat.refused("setup/categories", {"name": "laundry", "account_id": spending})
    assert "expense account" in pat.refused("setup/categories", {"name": "Bank", "account_id": other})
    report = company.ann.report()
    company.ann.spend("Laundry", "50", report)
    assert "usual $40.00" in company.ann.get(f"forms/{report}")["expenses"][0]["warnings"][0]
    pat.post(f"setup/categories/{made}", {"name": "Laundry", "account_id": spending, "active": False})
    pat.post("setup/settings", setup["settings"] | {"receipt_from": "25", "quote_from": "100"})
    assert company.ann.get("basics")["settings"] == {"receipt_from": 25, "quote_from": 100, "late_days": 60}
    pat.post("setup/mileage", {"starts": "2028-01-01", "rate": "0.8"})
    with company.pool.connection() as db:
        db.execute("DELETE FROM travel_mileage WHERE starts = '2028-01-01'")

