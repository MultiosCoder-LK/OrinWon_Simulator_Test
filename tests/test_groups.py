"""What people can open, by the group they are in."""

import json
import re

import pytest
from fastapi.routing import APIRoute

from orinwon.access import Level
from orinwon.catalog import load_sections

from .conftest import SAM, key_in, passcode_in

GROUPS = "/api/admin/groups"
BOOKS = "/api/sections/accounting/accounting-system"
TIME = "/api/sections/payroll/timekeeping"
PAY = "/api/sections/payroll/payroll"
PEOPLE = "/api/sections/hr/populus"
PLANS = "/api/sections/finance/budget-and-forecast/plans"


class Office:
    """Sam's browser, and a way to put Sam in a group."""

    def __init__(self, site, accounts, pool):
        self.site, self.accounts, self.pool = site, accounts, pool
        self.id = accounts.find_id(SAM)

    def join(self, access, name="Testers"):
        with self.pool.connection() as db:
            db.execute("DELETE FROM user_groups WHERE name = %s", (name,))
            group = db.execute("INSERT INTO user_groups (name, access) VALUES (%s, %s) RETURNING id", (name, json.dumps(access))).fetchone()["id"]
            db.execute("INSERT INTO user_group_members (group_id, user_id) VALUES (%s, %s)", (group, self.id))

    def join_payables(self):
        with self.pool.connection() as db:
            db.execute(
                "INSERT INTO user_group_members (group_id, user_id) SELECT id, %s FROM user_groups WHERE name = 'Accounts Payable'", (self.id,)
            )

    def leave(self):
        with self.pool.connection() as db:
            db.execute("DELETE FROM user_group_members")

    def get(self, path):
        return self.site.get(path).status_code

    def post(self, path, body=None):
        return self.site.post(path, json=body or {}).status_code


@pytest.fixture
def office(newcomer, accounts, pool):
    yield Office(newcomer[0], accounts, pool)
    with pool.connection() as db:
        db.execute("DELETE FROM user_groups WHERE name <> 'Accounts Payable'")


def entry(kind, office, **more):
    basics = office.site.get(f"{BOOKS}/basics").json()
    account = next(row["id"] for row in basics["accounts"] if row["type"] == "expense")
    return {"day": "2026-05-04", "lines": [{"account": account, "amount": "10", "rate": "10"}]} | more


def test_every_address_has_a_rule(pool):
    """An address without one would be for admins only, and nobody would find out why."""

    def addresses(router, prefix=""):
        for route in router.routes:
            if isinstance(route, APIRoute):
                yield from ((method, prefix + route.path) for method in route.methods)
            elif hasattr(route, "original_router"):
                yield from addresses(route.original_router, prefix + (getattr(route.include_context, "prefix", "") or ""))

    count = 0
    for name, section in load_sections().items():
        for page in section.pages.values():
            if not page.routes:
                continue
            for rule in page.rules:
                places = [area if "/" in area else f"{name}/{page.slug}/{area}" for area in rule.areas]
                for place in places:
                    where, slug, *area = place.split("/")
                    known = load_sections()[where].pages[slug]
                    assert not area or area[0] in known.areas, place
            for method, path in addresses(page.routes(pool, lambda: None)):
                count += 1
                called = re.sub(r"\{\w+\}", "7", path)
                fitting = [rule for rule in page.rules if rule.method in ("*", method) and re.fullmatch(rule.path, called)]
                # Paths that name a kind have a rule for each kind.
                # Choosing who sees new fields is for admins only on purpose. test_only_admins_choose checks it.
                for_admins = (page.slug, path) == ("reporting-tool", "/new")
                assert fitting or "{kind}" in path or for_admins, (page.slug, method, path)
    assert count > 300


def test_people_in_no_group_see_nothing(office):
    assert office.site.get("/api/sections").json() == []
    for path in (PLANS, f"{BOOKS}/basics", f"{TIME}/me", f"{PEOPLE}/mine", "/api/sections/finance/loan-payment"):
        assert office.get(path) == 403, path
    assert office.get("/api/session") == 200


def test_accounts_payable(office):
    office.join_payables()
    sections = {section["slug"]: section for section in office.site.get("/api/sections").json()}
    assert not {"finance", "payroll", "hr"} & set(sections)
    areas = sections["accounting"]["pages"][0]["areas"]
    assert {area for area, level in areas.items() if level == "full"} == {"journals", "bills", "bill-payments", "vendors"}
    assert set(areas.values()) == {"full", "read"}
    # Closed sections are closed at every address, not only off the menu.
    for path in (f"{PLANS}", f"{PAY}/basics", f"{PAY}/me/pay", f"{TIME}/me", f"{PEOPLE}/mine", f"{PEOPLE}/basics", "/api/sections/finance/loan-payment"):
        assert office.get(path) == 403, path

    vendor = office.site.post(f"{BOOKS}/parties", json={"kind": "vendor", "name": "Paper Mill"}).json()["id"]
    refused = office.site.post(f"{BOOKS}/parties", json={"kind": "customer", "name": "Buyer"})
    assert (refused.status_code, "Customers" in refused.json()["detail"]) == (403, True)
    bill = office.site.post(f"{BOOKS}/entries/bill", json=entry("bill", office, party=vendor))
    assert bill.status_code == 200
    assert office.post(f"{BOOKS}/entries/invoice", entry("invoice", office, party=vendor)) == 403
    assert office.post(f"{BOOKS}/payments/payment", {"day": "2026-05-05", "party": vendor, "account": 1, "paid": []}) == 403
    assert office.get(f"{BOOKS}/transactions?kind=invoice") == 200
    assert office.get(f"{BOOKS}/reports/balance?last=2026-12-31") == 200
    assert office.post(f"{BOOKS}/settings", {"company": "Mine", "fiscal_month": 1, "closed_through": None}) == 403
    assert office.post(f"{BOOKS}/reconciliations/1/finish") == 403
    assert office.post(f"{BOOKS}/transactions/{bill.json()['id']}/void", {"version": 1}) == 204
    assert office.get("/api/admin/groups") == 403


def test_what_kind_a_transaction_is_decides(office):
    office.join_payables()
    vendor = office.site.post(f"{BOOKS}/parties", json={"kind": "vendor", "name": "Hidden Vendor"}).json()["id"]
    bill = office.site.post(f"{BOOKS}/entries/bill", json=entry("bill", office, party=vendor, memo="zebra")).json()["id"]
    office.leave()
    office.join({"accounting/accounting-system/invoices": "full"})
    assert office.get(f"{BOOKS}/transactions/{bill}") == 403
    assert office.post(f"{BOOKS}/transactions/{bill}/void", {"version": 1}) == 403
    assert office.get(f"{BOOKS}/transactions?kind=bill") == 403
    assert office.get(f"{BOOKS}/unpaid?party={vendor}&kind=bill") == 403
    assert office.site.get(f"{BOOKS}/transactions?q=zebra").json()["count"] == 0
    assert office.site.get(f"{BOOKS}/search?q=zebra").json() == []
    assert office.site.get(f"{BOOKS}/search?q=Hidden").json() == []
    basics = office.site.get(f"{BOOKS}/basics").json()
    assert "Hidden Vendor" not in {party["name"] for party in basics["parties"]}
    assert {account["balance"] for account in basics["accounts"]} == {None}
    assert office.get(f"{BOOKS}/home?first=2026-01-01&last=2026-12-31") == 403


def test_payroll_isnt_open_through_populus(office):
    """The two have the same addresses, so access to one must not open the other."""
    office.join({"hr": "full"})
    assert office.get(f"{PEOPLE}/people") == 200
    assert office.get(f"{PEOPLE}/plans") == 200
    for path in ("runs", "taxes", "w2s", "owed", "timecards?first=2026-01-05"):
        assert office.get(f"{PEOPLE}/{path}") == 403, path
    office.join({"payroll": "read"})
    assert office.get(f"{PAY}/runs") == 200
    assert office.site.get(f"{PAY}/basics").json()["sees_everyone"] is True
    assert office.post(f"{PAY}/labor", {"code": "321", "name": "New"}) == 403
    assert office.post(f"{PAY}/numbers", {"employees": [1]}) == 403
    assert office.get(f"{PAY}/w2-file?year=2026&full=true") == 403


def test_full_access_can_do_what_admins_can(office):
    office.join({"payroll": "full", "finance": "read"})
    assert office.post(f"{TIME}/labor", {"code": "654", "name": "By the group"}) == 200
    assert office.get(PLANS) == 200
    assert office.post(PLANS, {"name": "Another", "template": "company"}) == 403
    assert office.post(f"{PLANS}/1/undo") == 403


def test_the_most_of_several_groups_counts(office):
    office.join({"accounting": "read"}, "Readers")
    office.join({"accounting/accounting-system/types": "none", "finance": "full"}, "Planners")
    levels = {page["slug"]: page for section in office.site.get("/api/sections").json() for page in section["pages"]}
    assert levels["accounting-system"]["areas"]["types"] == "read"
    assert levels["loan-payment"]["level"] == "full"


def test_budget_actuals_need_accounting(office):
    office.join({"finance": "full"})
    assert office.get(f"{PLANS}/1/accounting?year=2026&first=1&last=1") == 403
    office.join({"finance": "full", "accounting": "read"})
    assert office.get(f"{PLANS}/1/accounting?year=2026&first=1&last=1") == 200


def test_admins_arent_limited(office, accounts):
    office.join({})
    assert office.site.get("/api/sections").json() == []
    accounts.set_admin(office.id, True)
    assert office.get(f"{PAY}/runs") == office.get(GROUPS) == 200
    assert {area for section in office.site.get("/api/sections").json() for page in section["pages"] for area in page["areas"].values()} == {"full"}


def test_keeping_groups(office, accounts, pool, inbox):
    accounts.set_admin(office.id, True)
    accounts.register("eve@example.com")
    eve = accounts.find_id("eve@example.com")
    with pool.connection() as db:
        labor = db.execute("INSERT INTO pay_labor (code, name) VALUES ('777', 'Group test') RETURNING id").fetchone()["id"]
        employee = db.execute(
            "INSERT INTO pay_employees (number, name, labor_id, hired) VALUES (7777, 'Eve Stone', %s, '2026-01-05') RETURNING id", (labor,)
        ).fetchone()["id"]
        db.execute("INSERT INTO pay_rates (employee_id, starts, kind, rate) VALUES (%s, '2026-01-05', 'hourly', 20)", (employee,))
    form = {"name": " Night  crew ", "summary": "", "access": {"payroll": "own"}, "members": [f"employee-{employee}"]}
    id = office.site.post(GROUPS, json=form).json()["id"]
    found = office.site.get(GROUPS).json()
    group = next(row for row in found["groups"] if row["id"] == id)
    assert (group["name"], group["members"]) == ("Night crew", [f"employee-{employee}"])
    assert {f"user-{eve}", f"employee-{employee}"} <= {person["key"] for person in found["people"]}
    assert office.site.post(GROUPS, json=form).json()["detail"] == "There's already a group named Night crew."
    for bad in ({"payroll": "all"}, {"nothing": "full"}, {"accounting": "own"}):
        assert office.post(GROUPS, form | {"name": "Bad", "access": bad}) == 400
    assert office.post(GROUPS, form | {"name": "Bad", "members": ["user-999999"]}) == 400

    # An employee's group counts for the login they are connected to, from then on.
    with pool.connection() as db:
        db.execute("UPDATE pay_employees SET user_id = %s WHERE id = %s", (eve, employee))
    found = office.site.get(GROUPS).json()
    assert f"user-{eve}" not in {person["key"] for person in found["people"]}
    key = key_in(next(mail for mail in reversed(inbox()) if "eve@example.com" in mail))
    accounts.send_passcode("eve@example.com")
    office.site.post("/api/logout")
    login = {"account": "eve@example.com", "passcode": passcode_in(inbox()[-1]), "private_key": key}
    assert office.post("/api/login", login) == 204
    assert [section["slug"] for section in office.site.get("/api/sections").json()] == ["payroll"]
    assert office.get(f"{TIME}/me") != 403
    assert office.get(f"{TIME}/timecards?first=2026-01-05") == 403
    with pool.connection() as db:
        db.execute("DELETE FROM user_groups WHERE id = %s", (id,))
        db.execute("DELETE FROM pay_employees WHERE id = %s", (employee,))
        db.execute("DELETE FROM pay_labor WHERE id = %s", (labor,))
    assert office.site.get("/api/sections").json() == []


def test_levels_are_in_order():
    assert Level.NONE < Level.OWN < Level.READ < Level.FULL
