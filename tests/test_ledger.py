import io
from datetime import date, timedelta
from decimal import Decimal

import psycopg
import pytest
from openpyxl import load_workbook

from sections.accounting.ledger import cashflow, files, reconcile, reports
from sections.accounting.ledger.books import read_amount
from sections.accounting.ledger.chart import Account

from .conftest import SAM

BASE = "/api/sections/accounting/accounting-system"


class Books:
    """The accounting system as a logged-in person uses it."""

    def __init__(self, site):
        self.site = site
        self.accounts = {a["number"]: a["id"] for a in self.get("basics")["accounts"]}
        self.types = {t["base"]: t["id"] for t in self.get("basics")["types"] if t["standard"]}

    def get(self, path, **params):
        response = self.site.get(f"{BASE}/{path}", params=params)
        assert response.status_code == 200, response.text
        return response.json()

    def post(self, path, body=None):
        response = self.site.post(f"{BASE}/{path}", json=body or {})
        assert response.status_code in (200, 204), response.text
        return response.json()["id"] if response.content else None

    def refused(self, path, body=None):
        response = self.site.post(f"{BASE}/{path}", json=body or {})
        assert response.status_code == 400, response.text
        return response.json()["detail"]

    def party(self, kind, name, **details):
        return self.post("parties", {"kind": kind, "name": name, **details})

    def journal(self, day, *lines, **more):
        """Lines are (account number, amount), with debits above zero."""
        typed = [
            {"account": self.accounts[n], ("debit" if a > 0 else "credit"): str(abs(a)), **(r[0] if r else {})}
            for n, a, *r in lines
        ]
        return {"day": day, "lines": typed, **more}

    def invoice(self, day, customer, rate, account="4000", quantity="1", **more):
        line = {"account": self.accounts[account], "quantity": quantity, "rate": str(rate), "memo": "Work"}
        return {"day": day, "party": customer, "lines": [line], **more}

    def bill(self, day, vendor, amount, account="6200", **more):
        return {"day": day, "party": vendor, "lines": [{"account": self.accounts[account], "amount": str(amount)}], **more}

    def payment(self, day, party, paid, account="1000"):
        items = [{"document": document, "amount": str(amount)} for document, amount in paid.items()]
        return {"day": day, "party": party, "account": self.accounts[account], "paid": items}

    def rows(self, name, **params):
        return {row["name"]: row["values"] for row in self.get(f"reports/{name}", **params)["rows"]}

    def make_admin(self, pool):
        with pool.connection() as db:
            db.execute("UPDATE users SET admin_fl = 'Y'")


@pytest.fixture
def ledger(sam, pool):
    with pool.connection() as db:
        db.execute("TRUNCATE ledger_transactions, ledger_parties, ledger_reconciliations CASCADE")
        db.execute("DELETE FROM ledger_accounts WHERE number LIKE '9%'")
        db.execute("UPDATE ledger_accounts SET type_id = (SELECT id FROM ledger_types WHERE base = type AND standard)")
        db.execute("DELETE FROM ledger_types WHERE NOT standard")
        db.execute("UPDATE ledger_settings SET company = 'OrinWon', fiscal_month = 1, closed_through = NULL")
    return Books(sam[0])


def test_needs_a_login(site):
    assert site.get(f"{BASE}/basics").status_code == 401
    assert site.post(f"{BASE}/example").status_code == 401


def test_journal_has_to_balance(ledger):
    day = "2026-03-01"
    assert "Debits are $1.00 too high" in ledger.refused("entries/journal", ledger.journal(day, ("1000", 101), ("3000", -100)))
    assert "two lines" in ledger.refused("entries/journal", ledger.journal(day, ("1000", 101)))
    assert "customer" in ledger.refused("entries/journal", ledger.journal(day, ("1100", 5), ("4000", -5)))
    both = {"account": ledger.accounts["1000"], "debit": "5", "credit": "5"}
    assert "not both" in ledger.refused("entries/journal", {"day": day, "lines": [both, both]})
    id = ledger.post("entries/journal", ledger.journal(day, ("1000", 100.25), ("3000", -100.25)))
    entry = ledger.get(f"transactions/{id}")
    assert (entry["label"], entry["total"], entry["status"]) == ("JE1001", 100.25, "posted")
    assert entry["notes"][0]["who"] == SAM


def test_database_refuses_an_unbalanced_entry(ledger, pool):
    ledger.post("entries/journal", ledger.journal("2026-03-01", ("1000", 100), ("3000", -100)))
    with pytest.raises(psycopg.errors.RaiseException, match="does not balance"), pool.connection() as db:
        db.execute("UPDATE ledger_lines SET amount = 99 WHERE amount = 100")


def test_invoice_with_tax_and_payments(ledger):
    customer = ledger.party("customer", "Acme", terms_days=30)
    id = ledger.post("entries/invoice", ledger.invoice("2026-01-10", customer, "33.335", quantity="3", tax_rate="8.25"))
    invoice = ledger.get(f"transactions/{id}")
    # 3 at 33.335 is 100.005, which rounds up, and 8.25% of 100.01 is 8.25.
    assert (invoice["total"], invoice["due"], invoice["status"]) == (108.26, "2026-02-09", "overdue")
    assert [(l["name"], l["debit"], l["credit"]) for l in invoice["lines"]] == [
        ("1100 Accounts receivable", 108.26, None),
        ("4000 Product sales", None, 100.01),
        ("2200 Sales tax payable", None, 8.25),
    ]
    assert "Enter an amount up to that" in ledger.refused("payments/payment", ledger.payment("2026-01-20", customer, {id: 108.27}))
    assert "can't be before" in ledger.refused("payments/payment", ledger.payment("2026-01-09", customer, {id: 5}))
    first = ledger.post("payments/payment", ledger.payment("2026-01-20", customer, {id: 8.26}))
    assert ledger.get(f"transactions/{id}")["open"] == 100
    ledger.post("payments/payment", ledger.payment("2026-02-20", customer, {id: 100}))
    paid = ledger.get(f"transactions/{id}")
    assert (paid["status"], [p["label"] for p in paid["related"]]) == ("paid", ["PMT1001", "PMT1002"])
    assert "has $0.00 left" in ledger.refused("payments/payment", ledger.payment("2026-02-20", customer, {id: 1}))

    # What is paid holds the invoice in place.
    change = ledger.invoice("2026-01-10", customer, 50, id=id, version=1)
    assert "already paid" in ledger.refused("entries/invoice", change)
    assert "Void PMT1001, PMT1002 first" in ledger.refused(f"transactions/{id}/void", {"version": 1})
    ledger.post(f"transactions/{first}/void", {"version": 1})
    assert ledger.get(f"transactions/{id}")["open"] == 8.26
    assert ledger.rows("trial", last="2026-12-31")["1000 Checking"] == [100, None]


def test_bills(ledger):
    vendor, other = ledger.party("vendor", "Landlord", terms_days=10), ledger.party("vendor", "Other")
    one = ledger.post("entries/bill", ledger.bill("2026-01-01", vendor, 700))
    two = ledger.post("entries/bill", ledger.bill("2026-01-05", vendor, 300))
    theirs = ledger.post("entries/bill", ledger.bill("2026-01-05", other, 40))
    assert [b["id"] for b in ledger.get("unpaid", party=vendor, kind="bill")] == [one, two]
    assert "can't be paid here" in ledger.refused("payments/bill_payment", ledger.payment("2026-01-09", vendor, {theirs: 40}))
    assert "can't be paid here" in ledger.refused("payments/payment", ledger.payment("2026-01-09", ledger.party("customer", "C"), {one: 40}))
    id = ledger.post("payments/bill_payment", ledger.payment("2026-01-09", vendor, {one: 700, two: 100}, "2100"))
    assert [l["credit"] for l in ledger.get(f"transactions/{id}")["lines"]] == [800, None]
    people = {p["name"]: p["balance"] for p in ledger.get("basics")["parties"]}
    assert (people["Landlord"], people["Other"]) == (200, 40)


def test_changing_keeps_a_record(ledger):
    vendor = ledger.party("vendor", "Landlord")
    id = ledger.post("entries/bill", ledger.bill("2026-01-01", vendor, 700, memo="Rent"))
    ledger.post("entries/bill", ledger.bill("2026-01-02", vendor, 750, memo="Rent", id=id, version=1))
    bill = ledger.get(f"transactions/{id}")
    changes = {field: (old, new) for field, old, new in bill["notes"][1]["changes"]}
    assert changes["Total"] == ("700.00", "750.00") and changes["Date"] == ("2026-01-01", "2026-01-02")
    assert "750.00" in changes["Lines"][1]
    stale = ledger.bill("2026-01-02", vendor, 800, id=id, version=1)
    assert "Someone changed this" in ledger.refused("entries/bill", stale)
    ledger.post(f"transactions/{id}/void", {"version": 2})
    assert ledger.rows("trial", last="2026-12-31") == {"Total": [0, 0]}
    assert "voided" in ledger.refused("entries/bill", stale | {"version": 3})


def test_closed_months(ledger, pool):
    settings = {"company": "Mine", "fiscal_month": 1, "closed_through": "2026-01-31"}
    assert ledger.site.post(f"{BASE}/settings", json=settings).status_code == 403
    entry = lambda day, **more: ledger.journal(day, ("1000", 5), ("3000", -5), **more)
    old = ledger.post("entries/journal", entry("2026-01-31"))
    new = ledger.post("entries/journal", entry("2026-02-01"))
    ledger.make_admin(pool)
    ledger.post("settings", settings)
    assert "closed through January 31, 2026" in ledger.refused("entries/journal", entry("2026-01-31"))
    assert "closed" in ledger.refused("entries/journal", entry("2026-02-05", id=old, version=1))
    assert "closed" in ledger.refused("entries/journal", entry("2026-01-05", id=new, version=1))
    assert "closed" in ledger.refused(f"transactions/{old}/void", {"version": 1})
    assert ledger.get(f"transactions/{old}")["locked"]


def test_statements(ledger):
    ledger.post("entries/journal", ledger.journal("2025-06-01", ("1000", 1000), ("3000", -1000)))
    ledger.post("entries/journal", ledger.journal("2025-12-31", ("1000", 300), ("4000", -300)))
    ledger.post("entries/journal", ledger.journal("2026-01-15", ("1000", 500), ("4000", -500)))
    ledger.post("entries/journal", ledger.journal("2026-02-15", ("6200", 120), ("5000", 80), ("8000", 10), ("1000", -210)))
    income = ledger.rows("income", first="2026-01-01", last="2026-03-31", by="month")
    assert income["Net income"] == [500, -210, 0, 290]
    assert (income["Gross profit"][3], income["Operating income"][3]) == (420, 300)
    compared = ledger.rows("income", first="2026-01-01", last="2026-12-31", compare="previous")
    assert compared["Net income"][:3] == [290, 300, -10]
    balance = ledger.rows("balance", last="2026-02-28", compare="year")
    assert balance["Total assets"][:2] == balance["Total liabilities and equity"][:2] == [1590, 0]
    assert balance["3900 Retained earnings"][0] == 300 and balance["Net income this fiscal year"][0] == 290
    trial = ledger.rows("trial", last="2026-02-28")
    assert trial["Total"] == [1800, 1800]
    assert trial["3900 Retained earnings"] == [None, 300] and trial["4000 Product sales"] == [None, 500]
    register = ledger.get("register", account=ledger.accounts["1000"], first="2026-01-01")
    assert (register["opening"], [l["balance"] for l in register["lines"]]) == (1300, [1800, 1590])


def test_fiscal_year(ledger, pool):
    ledger.make_admin(pool)
    ledger.post("settings", {"company": "Mine", "fiscal_month": 7, "closed_through": None})
    ledger.post("entries/journal", ledger.journal("2026-06-30", ("1000", 10), ("4000", -10)))
    ledger.post("entries/journal", ledger.journal("2026-07-01", ("1000", 7), ("4000", -7)))
    rows = ledger.rows("balance", last="2026-08-01")
    assert (rows["3900 Retained earnings"], rows["Net income this fiscal year"]) == ([10], [7])


def test_example_ties_out(ledger):
    """Subsidiary records match the ledger on every one of many days."""
    ledger.post("example")
    assert ledger.site.post(f"{BASE}/example").status_code == 400
    basics = ledger.get("basics")
    assert basics["has_example"] and not basics["is_empty"]
    today = date.today()
    ids = ledger.accounts
    for back in range(0, 280, 23):
        day = (today - timedelta(days=back)).isoformat()
        balance, trial = ledger.get("reports/balance", last=day), ledger.get("reports/trial", last=day)
        assert not balance["warning"] and not trial["warning"]
        for name, account in (("receivable", "1100"), ("payable", "2000")):
            total = ledger.rows(name, last=day)["Total"][-1]
            assert total == ledger.get("register", account=ids[account], last=day)["closing"]
    # Every number on the income statement is what its register adds up to.
    report = ledger.get("reports/income", first=f"{today.year}-01-01", last=today.isoformat(), by="month")
    for row in report["rows"]:
        for column, value in zip(report["columns"], row["values"]):
            if row["account"] and value:
                found = ledger.get("register", account=row["account"], first=column["first"], last=column["last"])
                assert round(found["closing"] - found["opening"], 2) == value
    home = ledger.get("home", first=today.replace(day=1).isoformat(), last=today.isoformat())
    assert home["cash"] > 0 and any(r["key"] == "late_invoices" for r in home["reminders"])
    mine = ledger.post("entries/journal", ledger.journal(today.isoformat(), ("1000", 5), ("3000", -5)))
    ledger.post("example/remove")
    assert [row["id"] for row in ledger.get("transactions")["rows"]] == [mine]
    assert ledger.get("basics")["parties"] == []


def test_example_is_not_removed_from_under_a_real_payment(ledger):
    ledger.post("example")
    row = ledger.get("transactions", kind="invoice", status="unpaid")["rows"][0]
    ledger.post("payments/payment", ledger.payment(date.today().isoformat(), row["party_id"], {row["id"]: 1}))
    assert "pays an example" in ledger.refused("example/remove")


def test_lists_and_search(ledger):
    acme, zed = ledger.party("customer", "Acme 100%"), ledger.party("customer", "Zed")
    ledger.post("entries/invoice", ledger.invoice("2026-01-10", acme, 10))
    ledger.post("entries/invoice", ledger.invoice("2026-01-11", zed, 20, due="2100-01-01"))
    find = lambda **params: [row["label"] for row in ledger.get("transactions", **params)["rows"]]
    assert find() == ["INV1002", "INV1001"]
    assert find(status="overdue") == ["INV1001"] and find(status="unpaid") == ["INV1002", "INV1001"]
    assert find(q="inv: 1001") == find(q="1001") == find(q="100%") == ["INV1001"]
    assert find(q="je1001") == find(kind="bill") == []
    assert find(party=zed) == find(first="2026-01-11") == ["INV1002"]
    found = ledger.get("search", q="ac")
    assert [(f["type"], f["name"]) for f in found][:2] == [("party", "Acme 100%"), ("transaction", "INV1001")]
    assert ledger.get("search", q="checking")[0]["type"] == "account"


def test_accounts(ledger, pool):
    form = {"number": "9000", "name": "Coffee", "type_id": ledger.types["expense"]}
    assert ledger.site.post(f"{BASE}/accounts", json=form).status_code == 403
    ledger.make_admin(pool)
    id = ledger.post("accounts", form)
    assert "already has that" in ledger.refused("accounts", form | {"number": "9001"})
    assert "only be one" in ledger.refused("accounts", {"number": "9001", "name": "AR 2", "type_id": ledger.types["receivable"]})
    ledger.accounts["9000"] = id
    ledger.post("entries/journal", ledger.journal("2026-01-01", ("9000", 5), ("1000", -5)))
    assert "same place on the statements" in ledger.refused(f"accounts/{id}", form | {"type_id": ledger.types["income"]})
    assert "can't be deleted" in ledger.refused(f"accounts/{id}/delete")
    ledger.post(f"accounts/{id}", form | {"active": False})
    assert "inactive" in ledger.refused("entries/journal", ledger.journal("2026-01-01", ("9000", 5), ("1000", -5)))
    assert "stays active" in ledger.refused(
        f"accounts/{ledger.accounts['1100']}", {"number": "1100", "name": "AR", "type_id": ledger.types["receivable"], "active": False}
    )
    with pool.connection() as db:
        db.execute("TRUNCATE ledger_transactions CASCADE")
    ledger.post(f"accounts/{id}/delete")


def test_files(ledger):
    ledger.post("entries/journal", ledger.journal("2026-01-01", ("1000", 1234.5), ("3000", -1234.5), memo="=1+1"))
    get = lambda path, **params: ledger.site.get(f"{BASE}/{path}", params=params)
    trial = get("reports/trial/export", last="2026-12-31", format="csv")
    assert trial.content.decode("utf-8-sig").splitlines()[1] == "1000 Checking,1234.50,"
    # A trial balance can come back in as a journal entry.
    read = ledger.site.post(f"{BASE}/journal/read", content=trial.content).json()
    assert read["unknown"] == [] and read["difference"] == 0
    assert [(l["account"], l["debit"]) for l in read["lines"]] == [
        (ledger.accounts["1000"], 1234.5), (ledger.accounts["3000"], None),
    ]  # fmt: skip
    book = load_workbook(io.BytesIO(get("reports/trial/export", last="2026-12-31").content)).active
    assert [cell.value for cell in book[6]] == ["1000 Checking", 1234.5, None]
    again = ledger.site.post(f"{BASE}/journal/read", content=get("reports/trial/export", last="2026-12-31").content)
    assert again.json()["lines"] == read["lines"]
    register = get("register/export", account=ledger.accounts["1000"], format="csv").content.decode("utf-8-sig")
    assert "'=1+1" in register
    assert get("transactions-export").status_code == 200
    other = b"Account,Amount\nPetty cash,5\nChecking,-5\nTotal,0\n"
    read = ledger.site.post(f"{BASE}/journal/read", content=other).json()
    assert read["unknown"] == ["Petty cash"] and read["lines"][0]["account"] is None
    bad = ledger.site.post(f"{BASE}/journal/read", content=b"a,b\n1,2\n")
    assert "No header row" in bad.json()["detail"]


def test_periods():
    assert reports.before(date(2026, 3, 1), date(2026, 3, 31)) == (date(2026, 2, 1), date(2026, 2, 28))
    assert reports.before(date(2026, 1, 1), date(2026, 12, 31)) == (date(2025, 1, 1), date(2025, 12, 31))
    assert reports.before(date(2026, 3, 11), date(2026, 3, 20)) == (date(2026, 3, 1), date(2026, 3, 10))
    assert reports.add_months(date(2024, 2, 29), 12) == date(2025, 2, 28)
    assert reports.fiscal_start(date(2026, 3, 1), 7) == date(2025, 7, 1)


def test_amounts():
    assert read_amount("$1,250.50", "A") == Decimal("1250.50") and read_amount("(5)", "A") == -5
    for bad in ("1.005", "abc", "NaN", "1e30"):
        with pytest.raises(ValueError):
            read_amount(bad, "A")


# Reconciling


def start(ledger, last, closing, *lines, account="1000", first="2026-01-01"):
    typed = [{"day": day, "description": text, "amount": str(amount)} for day, text, amount in lines]
    form = {"account": ledger.accounts[account], "first": first, "last": last, "closing": str(closing), "lines": typed}
    return ledger.post("reconciliations", form)


def test_reconciling_with_a_statement(ledger, pool):
    ledger.post("entries/journal", ledger.journal("2025-12-31", ("1000", 1000), ("3000", -1000)))
    rent = ledger.post("entries/journal", ledger.journal("2026-01-05", ("6200", 300), ("1000", -300)))
    check = ledger.post("entries/journal", ledger.journal("2026-01-30", ("6500", 45), ("1000", -45)))
    for amount in (100, 60):
        ledger.post("entries/journal", ledger.journal("2026-01-10", ("1000", amount), ("4000", -amount)))
    id = start(
        ledger, "2026-01-31", 845,
        ("2026-01-07", "Rent", -300), ("2026-01-12", "Deposit", 160), ("2026-01-31", "Fee", -15),
    )  # fmt: skip
    get = lambda: ledger.get(f"reconciliations/{id}")
    now = get()
    # The rent matches by itself. Two checks in one deposit, the fee and the uncashed check don't.
    assert [m["statement"]["description"] for m in now["matched"]] == ["Rent"]
    assert [l["amount"] for l in now["only_in_ledger"]] == [100, 60, -45]
    assert [l["amount"] for l in now["only_on_statement"]] == [160, -15]
    assert (now["opening"], now["balance"], now["expected"], now["unexplained"]) == (1000, 815, 845, 0)
    deposit, fee = (line["id"] for line in now["only_on_statement"])
    one, two, late = (line["id"] for line in now["only_in_ledger"])
    path = f"reconciliations/{id}"
    assert "differ by $60.00" in ledger.refused(f"{path}/match", {"statement_line": deposit, "lines": [one]})
    assert "Choose the line of the statement" in ledger.refused(f"{path}/match", {"lines": [one]})
    ledger.post(f"{path}/match", {"statement_line": deposit, "lines": [one, two]})
    assert "aren't in your ledger" in ledger.refused(f"{path}/finish")
    added = ledger.post(f"{path}/add", {"statement_line": fee, "account": ledger.accounts["6900"]})
    assert ledger.get(f"transactions/{added}")["memo"] == "Fee"
    now = get()
    assert (now["difference"], now["can_finish"], len(now["only_in_ledger"])) == (0, True, 1)

    # One of the two checks changes, so the deposit is no longer matched at all.
    changed = next(r for r in ledger.get("transactions")["rows"] if r["total"] == 60)
    ledger.post("entries/journal", ledger.journal("2026-01-10", ("1000", 60), ("4100", -60), id=changed["id"], version=1))
    assert [l["amount"] for l in get()["only_on_statement"]] == [160]
    lines = [l["id"] for l in get()["only_in_ledger"] if l["amount"] > 0]
    ledger.post(f"{path}/match", {"statement_line": deposit, "lines": lines})
    ledger.post(f"{path}/unmatch", {"line": lines[0]})
    assert len(get()["only_in_ledger"]) == 3
    ledger.post(f"{path}/match", {"statement_line": deposit, "lines": lines})
    ledger.post(f"{path}/finish")
    assert get()["finished_by"] == SAM

    # What is reconciled stays as it is, and what isn't can still change.
    entry = ledger.journal("2026-01-05", ("6200", 301), ("1000", -301), id=rent, version=1)
    assert "finished reconciliation of Checking" in ledger.refused("entries/journal", entry)
    assert "finished reconciliation" in ledger.refused(f"transactions/{rent}/void", {"version": 1})
    assert ledger.get(f"transactions/{rent}")["reconciled"]["id"] == id
    flags = [l["reconciled"] for l in ledger.get("register", account=ledger.accounts["1000"])["lines"]]
    assert flags.count(True) == 4

    # The uncashed check carries over to the next month, and clears there.
    following = start(ledger, "2026-02-28", 800, ("2026-02-03", "Check", -45))
    now = ledger.get(f"reconciliations/{following}")
    assert (now["first"], now["opening"], now["can_finish"]) == ("2026-02-01", 845, True)
    assert [l["id"] for l in get()["only_in_ledger"]] == [late] and get()["unexplained"] == 0
    ledger.post(f"reconciliations/{following}/finish")
    assert ledger.site.post(f"{BASE}/{path}/reopen").status_code == 403
    ledger.make_admin(pool)
    assert "latest" in ledger.refused(f"{path}/reopen")
    ledger.post(f"reconciliations/{following}/reopen")
    ledger.post(f"reconciliations/{following}/delete")
    ledger.post(f"{path}/reopen")
    ledger.post(f"transactions/{check}/void", {"version": 1})
    # Something added before the start shows up instead of hiding.
    ledger.post(f"{path}/finish")
    ledger.post("entries/journal", ledger.journal("2025-06-01", ("1000", 7), ("3000", -7)))
    assert (get()["drift"], get()["unexplained"], get()["difference"]) == (7, -7, 0)


def test_reconciling_by_ticking(ledger):
    ledger.post("entries/journal", ledger.journal("2026-01-05", ("2100", -80), ("6500", 80)))
    ledger.post("entries/journal", ledger.journal("2026-01-06", ("2100", -20), ("6500", 20)))
    id = start(ledger, "2026-01-31", 80, account="2100")
    now = ledger.get(f"reconciliations/{id}")
    assert not now["has_statement"] and now["difference"] == 80
    assert "difference of $80.00" in ledger.refused(f"reconciliations/{id}/finish")
    ledger.post(f"reconciliations/{id}/match", {"lines": [now["only_in_ledger"][0]["id"]]})
    assert ledger.get(f"reconciliations/{id}")["can_finish"]
    form = {"account": ledger.accounts["2100"], "first": "2026-01-01", "last": "2026-02-28", "closing": "1"}
    assert "already a reconciliation" in ledger.refused("reconciliations", form)
    ledger.post(f"reconciliations/{id}/closing", {"closing": "100"})
    assert ledger.get(f"reconciliations/{id}")["difference"] == 20
    export = ledger.site.get(f"{BASE}/reconciliations/{id}/export", params={"format": "csv"}).content.decode("utf-8-sig")
    assert '"In the ledger, not on the statement",2026-01-06,JE1002' in export
    assert ledger.site.get(f"{BASE}/reconciliations/{id}/export").status_code == 200


def test_reconciling_the_example(ledger):
    ledger.post("example")
    account = ledger.accounts["1000"]
    last = date.today().replace(day=1) - timedelta(days=1)
    first = last.replace(day=1)
    made = ledger.get(f"reconcile/accounts/{account}/example", first=first, last=last)
    lines = [(l["day"], l["description"], l["amount"]) for l in made["lines"]]
    id = start(ledger, last.isoformat(), made["closing"], *lines, first=first.isoformat())
    now = ledger.get(f"reconciliations/{id}")
    # Two on their way, one typed wrong, a fee and interest.
    assert (len(now["only_in_ledger"]), len(now["only_on_statement"]), now["unexplained"]) == (3, 3, 0)
    fee = next(l for l in now["only_on_statement"] if "fee" in l["description"])
    ledger.post(f"reconciliations/{id}/add", {"statement_line": fee["id"], "account": ledger.accounts["6900"]})
    assert any(row["in_progress"] == id for row in ledger.get("reconcile"))
    ledger.post("example/remove")
    assert ledger.get("transactions")["count"] == 0
    assert ledger.get(f"reconcile/accounts/{account}")["past"] == []


def test_reading_statements():
    bank = Account(1, "1000", "Checking", "bank", None, True)
    card = Account(2, "2100", "Card", "credit_card", None, True)
    other = Account(3, "1300", "Inventory", "current_asset", None, True)
    read = lambda text, account=bank: files.read_statement(text.encode(), account)
    days = lambda text: [line.day.isoformat() for line in read(text)[0]]
    lines, unread = read("My bank\nDate,Description,Amount,Balance\n1/2/2026,Coffee,-4.50,10\nsoon,Tea,-1,9\n,Total,,9\n")
    assert [(l.day, l.description, l.amount) for l in lines] == [(date(2026, 1, 2), "Coffee", Decimal("-4.50"))]
    assert unread == ["Tea"]
    columns = "Date,Debit,Credit\n2026-01-02,5,\n2026-01-03,,7\n"
    # A bank's debit takes money out. On a card it is a charge, and in someone's own books it adds stock.
    assert [[int(l.amount) for l in read(columns, account)[0]] for account in (bank, card, other)] == [[-5, 7], [5, -7], [5, -7]]
    assert days("Date,Amount\n25/12/2026,1\n03/12/2026,1\n") == ["2026-12-25", "2026-12-03"]
    assert days('Date,Amount\n"Dec 25, 2026",1\n26 Dec 2026,1\n20261227,1\n12-28-26,1\n') == [
        "2026-12-25", "2026-12-26", "2026-12-27", "2026-12-28",
    ]  # fmt: skip
    with pytest.raises(ValueError, match="No header row"):
        read("a,b\n1,2\n")


def test_matching_prefers_the_closest_day():
    item = lambda id, day, amount=5: reconcile.Item(id, date(2026, 1, day), Decimal(amount))
    assert sorted(reconcile.match([item(1, 10), item(2, 12)], [item(7, 11), item(8, 10), item(9, 12, 6)])) == [(1, 8), (2, 7)]
    assert reconcile.match([item(1, 20)], [item(7, 5), item(8, 25)]) == []


def test_card_statement_that_counts_the_other_way(ledger, pool):
    ledger.post("entries/journal", ledger.journal("2026-01-05", ("2100", -80), ("6500", 80)))
    content = b"Date,Description,Amount\n01/06/2026,Train,-80\n"
    read = ledger.site.post(f"{BASE}/reconcile/accounts/{ledger.accounts['2100']}/read", content=content).json()
    assert read["turned"] and read["lines"][0]["amount"] == -80


# Cash flow


def test_cash_flow_statement(ledger, pool):
    ledger.post("entries/journal", ledger.journal("2025-12-31", ("1000", 1000), ("3000", -1000)))
    ledger.post("entries/journal", ledger.journal("2026-01-02", ("1000", 5000), ("2700", -5000)))
    ledger.post("entries/journal", ledger.journal("2026-01-31", ("2700", 80), ("8000", 20), ("1000", -100)))
    ledger.post("entries/journal", ledger.journal("2026-01-31", ("6000", 900), ("2300", -200), ("1000", -700)))
    ledger.post("entries/journal", ledger.journal("2026-01-31", ("6950", 45), ("1550", -45)))  # No cash.
    ledger.post("entries/journal", ledger.journal("2026-01-31", ("1050", 300), ("1000", -300)))  # Between banks.
    customer, vendor = ledger.party("customer", "Ann"), ledger.party("vendor", "Bob")
    invoice = ledger.post("entries/invoice", ledger.invoice("2026-01-10", customer, 1000, tax_rate="10"))
    ledger.post("payments/payment", ledger.payment("2026-02-03", customer, {invoice: 600}))
    # A bill for a machine and its paint, paid in two parts.
    lines = [{"account": ledger.accounts[n], "amount": a} for n, a in (("1500", "200"), ("6700", "100"))]
    bill = ledger.post("entries/bill", {"day": "2026-01-05", "party": vendor, "lines": lines})
    ledger.post("payments/bill_payment", ledger.payment("2026-01-20", vendor, {bill: 100}))
    # Bought on the card, which is cash only once the card is paid.
    ledger.post("payments/bill_payment", ledger.payment("2026-02-20", vendor, {bill: 200}, "2100"))

    rows = ledger.rows("cash", first="2026-01-01", last="2026-02-28", by="month")
    assert rows["Received from customers"] == [0, 600, 600]
    assert rows["Borrowed"] == [5000, 0, 5000] and rows["Loans repaid"] == [-80, 0, -80]
    assert rows["Interest paid"] == [-20, 0, -20]
    assert rows["Paid to employees and for payroll taxes"] == [-700, 0, -700]
    assert rows["Paid for long-term assets"] == [-66.67, 0, -66.67]
    assert rows["Paid to vendors and for expenses"] == [-33.33, 0, -33.33]
    assert rows["Cash at the start"] == [1000, 5100, 1000]
    assert rows["Net change in cash"] == [4100, 600, 4700]
    assert rows["Cash at the end"] == [5100, 5700, 5700]
    assert "Put in by owners" not in rows
    report = ledger.get("reports/cash", first="2026-01-01", last="2026-01-31", compare="previous")
    assert not report["warning"] and len(report["columns"]) == 4

    behind = ledger.get("cash", line="assets_out", first="2026-01-01", last="2026-01-31")
    assert behind["total"] == -66.67 and [row["label"] for row in behind["rows"]] == ["PAY1001"]
    assert ledger.site.get(f"{BASE}/cash", params={"line": "x", "first": "2026-01-01", "last": "2026-01-31"}).status_code == 400
    csv = ledger.site.get(
        f"{BASE}/reports/cash/export", params={"first": "2026-01-01", "last": "2026-02-28", "format": "csv"}
    )
    assert "Cash at the end,5700.00" in csv.content.decode("utf-8-sig")

    # An account can say what its payments are.
    ledger.make_admin(pool)
    form = {"number": "9100", "name": "Fines", "type_id": ledger.types["expense"], "cash_flow": "operating"}
    fines = ledger.post("accounts", form)
    ledger.accounts["9100"] = fines
    ledger.post("entries/journal", ledger.journal("2026-01-31", ("9100", 5), ("1000", -5)))
    assert ledger.rows("cash", first="2026-01-01", last="2026-01-31")["Other operating cash"] == [-5]
    assert ledger.site.post(f"{BASE}/accounts", json=form | {"cash_flow": "x"}).status_code == 422


def test_only_what_moved_through_the_bank_is_cash():
    split = lambda banks, *others: {
        name: int(amount) for name, amount in cashflow.split([Decimal(b) for b in banks], [(n, Decimal(a)) for n, a in others]).items()
    }
    # Opening balances with equipment in them, a fee taken out of a deposit, and a month in one entry.
    assert split([10], ("assets", 90), ("owners", -100)) == {"owners": 10}
    assert split([97], ("customers", -100), ("vendors", 3)) == {"customers": 97}
    assert split([1000, -500], ("customers", -1000), ("vendors", 500)) == {"customers": 1000, "vendors": -500}
    assert split([5, -5]) == {}


def test_example_cash_flow_ties_to_the_bank(ledger):
    ledger.post("example")
    today = date.today()
    first = reports.add_months(today.replace(day=1), -11)
    report = ledger.get("reports/cash", first=first, last=today, by="month")
    assert not report["warning"]
    rows = {row["name"]: row["values"] for row in report["rows"]}
    assert rows["Cash at the end"][-1] == ledger.get("home", first=first, last=today)["cash"]
    assert rows["Paid for long-term assets"][-1] == -27000 and rows["Borrowed"][-1] == 40000
    assert "Other operating cash" not in rows
    for row in report["rows"]:
        if row["cash"]:
            found = ledger.get("cash", line=row["cash"], first=first, last=today)
            assert round(sum(line["amount"] for line in found["rows"]), 2) == found["total"] == row["values"][-1]


# Account types


def test_account_types(ledger, pool):
    form = {"name": "Payroll costs", "base": "expense"}
    assert ledger.site.post(f"{BASE}/types", json=form).status_code == 403
    ledger.make_admin(pool)
    wages = ledger.post("types", form)
    assert "already a type" in ledger.refused("types", form | {"name": "payroll COSTS"})
    assert "only one type" in ledger.refused("types", {"name": "More owed", "base": "payable"})
    assert ledger.site.post(f"{BASE}/types", json=form | {"base": "x"}).status_code == 422
    names = lambda: [t["name"] for t in ledger.get("basics")["types"]]
    assert names().index("Payroll costs") == names().index("Expense") + 1

    # An account with transactions can move within its place on the statements, and its type then has a total.
    ledger.post("entries/journal", ledger.journal("2026-01-05", ("6000", 900), ("6050", 70), ("6500", 30), ("1000", -1000)))
    period = {"first": "2026-01-01", "last": "2026-01-31"}
    before = ledger.rows("income", **period)
    for number, name in (("6000", "Salaries"), ("6050", "Payroll taxes")):
        ledger.post(f"accounts/{ledger.accounts[number]}", {"number": number, "name": name, "type_id": wages})
    rows = ledger.get("reports/income", **period)["rows"]
    assert [(r["name"], r["depth"], r["values"]) for r in rows[1:7]] == [
        ("Operating expenses", 0, []), ("6500 Travel", 1, [30]),
        ("Payroll costs", 1, []), ("6000 Salaries", 2, [900]), ("6050 Payroll taxes", 2, [70]), ("Total Payroll costs", 1, [970]),
    ]  # fmt: skip
    after = ledger.rows("income", **period)
    assert after["Net income"] == before["Net income"] == [-1000]
    assert after["Total operating expenses"] == [1000]
    moved = {"number": "6000", "name": "Salaries", "type_id": ledger.types["other_expense"]}
    assert "same place" in ledger.refused(f"accounts/{ledger.accounts['6000']}", moved)

    # What a type in use can and can't do.
    path = f"types/{wages}"
    assert "place can't change" in ledger.refused(path, form | {"base": "income"})
    assert "has accounts" in ledger.refused(f"{path}/delete")
    ledger.post(path, {"name": "People", "base": "expense", "active": False})
    assert "Total People" in ledger.rows("income", **period)
    new = {"number": "9200", "name": "Bonuses", "type_id": wages}
    assert "is retired" in ledger.refused("accounts", new)
    ledger.post(f"accounts/{ledger.accounts['6000']}", {"number": "6000", "name": "Salaries", "type_id": wages})

    # Standard types can be renamed and retired, but not moved or deleted.
    travel = {"name": "Expenses", "base": "expense"}
    ledger.post(f"types/{ledger.types['expense']}", travel)
    assert "Expenses" in names()
    ledger.post(f"types/{ledger.types['expense']}", travel | {"name": "Expense"})
    assert "standard type" in ledger.refused(f"types/{ledger.types['expense']}", travel | {"base": "income"})
    assert "standard type" in ledger.refused(f"types/{ledger.types['expense']}/delete")
    assert "can't be retired" in ledger.refused(
        f"types/{ledger.types['payable']}", {"name": "Accounts payable", "base": "payable", "active": False}
    )

    ids = [t["id"] for t in ledger.get("basics")["types"]]
    assert "Reload" in ledger.refused("types/order", {"ids": ids[1:]})
    ids.remove(wages)
    ledger.post("types/order", {"ids": [wages, *ids]})
    assert names()[0] == "People"
    assert [r["name"] for r in ledger.get("reports/income", **period)["rows"]][2] == "People"

    # A type that is only used by accounts without transactions can change its place, and they go with it.
    grants = ledger.post("types", {"name": "Grants", "base": "income"})
    account = ledger.post("accounts", {"number": "9300", "name": "City grant", "type_id": grants})
    ledger.post(f"types/{grants}", {"name": "Grants", "base": "other_income"})
    found = next(a for a in ledger.get("basics")["accounts"] if a["id"] == account)
    assert (found["type"], found["type_name"]) == ("other_income", "Grants")
    ledger.post(f"accounts/{account}/delete")
    ledger.post(f"types/{grants}/delete")


def test_balance_sheet_with_added_types(ledger, pool):
    ledger.make_admin(pool)
    types = {base: ledger.post("types", {"name": f"My {base}", "base": base}) for base in ("bank", "equity", "fixed_asset")}
    for number, base in (("9001", "bank"), ("9002", "equity"), ("9003", "fixed_asset")):
        ledger.accounts[number] = ledger.post("accounts", {"number": number, "name": number, "type_id": types[base]})
    ledger.post("entries/journal", ledger.journal("2026-01-05", ("9001", 700), ("9003", 300), ("9002", -1000)))
    report = ledger.get("reports/balance", last="2026-01-31")
    rows = {row["name"]: row["values"] for row in report["rows"]}
    assert not report["warning"]
    assert rows["Total My bank"] == [700] and rows["Total fixed assets"] == [300]
    assert rows["Total My equity"] == rows["Total equity"] == rows["Total assets"] == [1000]
    # An added type behaves like its place: this one is cash.
    cash = ledger.rows("cash", first="2026-01-01", last="2026-01-31")
    assert cash["Cash at the end"] == [700] and cash["Put in by owners"] == [700]
