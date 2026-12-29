import io
from datetime import date

import pytest
from pypdf import PdfReader

from sections.accounting.ledger import forms_1099, rules_1099
from sections.accounting.ledger.vendor_1099s import read_tin

from .test_ledger import BASE, ledger  # noqa: F401

PAYER = {
    "name": "Example Co", "ein": "123456789", "phone": "410-555-0100", "street": "100 Main Street", "room": "Suite 4",
    "city": "Columbia", "state": "MD", "zip": "21044", "states": {"MD": "98765432"},
}  # fmt: skip
W9 = {
    "box": "services", "name": "Dana Example", "kind": "individual", "tin_kind": "ssn", "tin": "123-45-6789",
    "street": "22 Oak Lane", "city": "Baltimore", "state": "MD", "zip": "21201",
}  # fmt: skip


@pytest.fixture
def books(ledger, pool):  # noqa: F811
    with pool.connection() as db:
        db.execute("DELETE FROM ledger_1099_accounts")
        db.execute("UPDATE pay_employer SET name = '', ein = '', address = ''")
    ledger.post("1099-payer", PAYER)
    yield ledger
    with pool.connection() as db:
        db.execute("DELETE FROM ledger_1099_accounts")
        db.execute("DELETE FROM ledger_1099_payer")
        db.execute("INSERT INTO ledger_1099_payer DEFAULT VALUES")


def paid(books, name, amount, year=2026, account="6200", by="1000", tax=W9):
    vendor = books.party("vendor", name)
    if tax:
        books.post(f"parties/{vendor}/tax", tax | {"name": name})
    pay(books, vendor, amount, year, account, by)
    return vendor


def pay(books, vendor, amount, year=2026, account="6200", by="1000"):
    bill = books.post("entries/bill", books.bill(f"{year}-01-05", vendor, amount, account))
    return books.post("payments/bill_payment", books.payment(f"{year}-02-05", vendor, {bill: amount}, by))


def row(books, vendor, year=2026):
    return next(row for row in books.get("1099s", year=year)["rows"] if row["party_id"] == vendor)


@pytest.mark.parametrize(
    ("year", "limit"), [(2020, 600), (2021, 600), (2022, 600), (2023, 600), (2024, 600), (2025, 600), (2026, 2000), (2027, 2100)]
)
def test_limits(books, year, limit):
    below, at = paid(books, "Below", limit - 0.01, year), paid(books, "At", limit, year)
    assert (row(books, below, year)["status"], row(books, below, year)["why"]) == ("none", "Below the limit")
    assert row(books, at, year)["forms"]["nec"]["boxes"] == {"services": limit}


def test_due_dates():
    # January 31, 2021 was a Sunday, and February 15, 2027 is Presidents' Day.
    assert rules_1099.due(2020)["nec"] == date(2021, 2, 1)
    assert rules_1099.due(2026) == {
        "nec": date(2027, 2, 1), "misc": date(2027, 2, 1), "misc_attorney": date(2027, 2, 16),
        "misc_paper": date(2027, 3, 1), "misc_online": date(2027, 3, 31),
    }  # fmt: skip
    assert (rules_1099.online_from(2022), rules_1099.online_from(2023)) == (250, 10)


def test_who_gets_one(books):
    company = {"tin_kind": "ein", "tin": "98-7654321"}
    assert row(books, paid(books, "A Corp", 9000, tax=W9 | company | {"kind": "c_corporation"}))["why"] == "A corporation"
    assert "nec" in row(books, paid(books, "Law Corp", 9000, tax=W9 | company | {"kind": "c_corporation", "attorney": True}))["forms"]
    clinic = paid(books, "Clinic Inc", 2000, tax=W9 | company | {"kind": "s_corporation", "box": "medical"})
    assert row(books, clinic)["forms"]["misc"]["boxes"] == {"medical": 2000}
    assert "Form 1042-S" in row(books, paid(books, "Abroad", 9000, tax=W9 | {"kind": "foreign"}))["why"]
    assert "never" in row(books, paid(books, "Parts", 9000, tax=W9 | {"box": "none"}))["why"]
    assert "by card" in row(books, paid(books, "Card", 9000, by="2100"))["why"]
    assert row(books, paid(books, "Settled", 600, tax=W9 | {"box": "attorney"}))["forms"]["misc"]["boxes"] == {"attorney": 600}
    assert row(books, paid(books, "Author", 10, tax=W9 | {"box": "royalties"}))["forms"]["misc"]["boxes"] == {"royalties": 10}
    unknown = row(books, paid(books, "Unknown", 5000, tax=None))
    assert "Say what you pay them for." in unknown["problems"] and "W-9" in unknown["warnings"][0]


def test_partial_payments_add_up_to_the_bill(books):
    vendor = books.party("vendor", "Mixed")
    books.post(f"parties/{vendor}/tax", W9)
    accounts = books.accounts
    lines = [{"account": accounts["6200"], "amount": "3333.33"}, {"account": accounts["6400"], "amount": "3333.33"}, {"account": accounts["1500"], "amount": "3333.34"}]
    books.post("1099-accounts", {"accounts": {accounts["6200"]: "rents"}})
    bill = books.post("entries/bill", {"day": "2025-12-01", "party": vendor, "lines": lines})
    for day, amount in (("2025-12-20", 3000.01), ("2026-01-10", 3500), ("2026-02-10", 3499.99)):
        books.post("payments/bill_payment", books.payment(day, vendor, {bill: amount}))
    years = [books.get(f"1099s/{year}/{vendor}") for year in (2025, 2026)]
    sums = {}
    for found in years:
        for line in found["lines"]:
            sums[line["box"]] = round(sums.get(line["box"], 0) + line["amount"], 2)
    # Furniture is kept, so it is left out.
    assert sums == {"rents": 3333.33, "services": 3333.33, "none": 3333.34}
    assert [found["total"] for found in years] == [3000.01, 6999.99]


def test_voided_payments_do_not_count(books):
    vendor = books.party("vendor", "Voided")
    payment = pay(books, vendor, 5000)
    books.post(f"transactions/{payment}/void", {"version": 1})
    assert all(row["party_id"] != vendor for row in books.get("1099s", year=2026)["rows"])


def test_tax_that_was_withheld(books):
    vendor = paid(books, "Small", 100)
    here = f"1099s/2026/{vendor}"
    books.post(f"{here}/entries", {"box": "withheld", "amount": "24"})
    form = books.get(here)["forms"]["nec"]
    assert form["boxes"] == {"services": 100, "withheld": 24}
    books.post(f"{here}/entries/{books.get(here)['entries'][0]['id']}/delete")
    assert books.get(here)["status"] == "none"
    assert "Choose a box" in books.refused("1099s/2025/%s/entries" % vendor, {"box": "tips", "amount": "5"})
    assert "2020 to 2027" in books.refused(f"1099s/2019/{vendor}/entries", {"box": "withheld", "amount": "5"})


def test_issue_correct_and_take_back(books):
    vendor = paid(books, "Dana Example", 2500)
    here = f"1099s/2026/{vendor}"
    assert books.site.post(f"{BASE}/1099s/2026/issue", json={"parties": [vendor]}).json() == {"issued": 1}
    assert books.site.post(f"{BASE}/1099s/2026/issue", json={"parties": [vendor]}).json() == {"issued": 0}
    assert books.get(here)["status"] == "issued"
    more = pay(books, vendor, 500)
    assert books.get(here)["status"] == "changed"
    assert books.get(here)["issued"]["nec"]["form"]["boxes"] == {"services": 2500}
    books.site.post(f"{BASE}/1099s/2026/issue", json={"parties": [vendor]})
    found = books.get(here)
    assert (found["status"], found["issued"]["nec"]["corrected"]) == ("issued", True)
    books.post(f"{here}/withdraw")
    assert books.get(here)["status"] == "draft"
    books.site.post(f"{BASE}/1099s/2026/issue", json={"parties": [vendor]})
    assert books.get(here)["issued"]["nec"]["corrected"] is False
    # What turned out not to be reported is corrected down to nothing.
    books.post(f"transactions/{more}/void", {"version": 1})
    books.post(f"parties/{vendor}/tax", W9 | {"box": "none", "tin": ""})
    assert books.get(here)["status"] == "changed"
    books.site.post(f"{BASE}/1099s/2026/issue", json={"parties": [vendor]})
    found = books.get(here)
    assert (found["status"], found["issued"]["nec"]["form"]["boxes"]) == ("issued", {})
    assert "1099s, so they can't be deleted" in books.refused(f"parties/{vendor}/delete")


def test_needs_the_payer(books):
    vendor = paid(books, "Dana Example", 2500)
    books.post("1099-payer", PAYER | {"phone": ""})
    assert "phone number" in books.refused("1099s/2026/issue", {"parties": [vendor]})
    assert "12-3456789" in books.refused("1099-payer", PAYER | {"ein": "12"})


def test_full_numbers_are_for_admins(books, pool):
    vendor = paid(books, "Dana Example", 2500)
    with pool.connection() as db:
        kept = db.execute("SELECT tin_last4, tin_encrypted FROM ledger_vendor_tax WHERE party_id = %s", (vendor,)).fetchone()
    assert kept["tin_last4"] == "6789" and b"123456789" not in kept["tin_encrypted"]
    books.site.post(f"{BASE}/1099s/2026/issue", json={"parties": [vendor]})
    assert books.get(f"parties/{vendor}/tax")["tax"]["tin"] == "XXX-XX-6789"
    asks = ("1099-file?year=2026&format=csv&full=true", "1099-pdf?year=2026&for_state=true")
    assert all(books.site.get(f"{BASE}/{ask}").status_code == 403 for ask in asks)
    assert books.site.post(f"{BASE}/1099-numbers?party={vendor}").status_code == 403
    assert "123-45-6789" not in books.site.get(f"{BASE}/1099-file?year=2026&format=csv").text
    books.make_admin(pool)
    assert "123-45-6789" in books.site.get(f"{BASE}/{asks[0]}").text
    assert "123-45-6789" in text(books.site.get(f"{BASE}/{asks[1]}").content)[0]
    assert books.site.post(f"{BASE}/1099-numbers?party={vendor}").json() == {"tin": "123-45-6789"}
    # Another kind of number can't be the same digits.
    books.post(f"parties/{vendor}/tax", W9 | {"tin": "", "tin_kind": "ein"})
    assert books.get(f"parties/{vendor}/tax")["tax"]["has_tin"] is False


def text(content):
    return [page.extract_text() for page in PdfReader(io.BytesIO(content)).pages]


def test_prints_the_copy_for_the_vendor(books):
    vendor = paid(books, "Dana Example", 2500)
    books.site.post(f"{BASE}/1099s/2026/issue", json={"parties": [vendor]})
    answer = books.site.get(f"{BASE}/1099-pdf?year=2026&party={vendor}")
    assert answer.headers["content-type"] == "application/pdf" and answer.headers["cache-control"] == "no-store"
    copy_b, instructions, copy_2 = text(answer.content)
    assert "Copy B" in copy_b and "Instructions for Recipient" in instructions and "Copy 2" in copy_2
    assert all(words in copy_b for words in ("XXX-XX-6789", "2,500.00", "Example Co", "12-3456789", "410-555-0100", "2026"))
    assert "123-45-6789" not in "".join((copy_b, copy_2))


@pytest.mark.parametrize("year", rules_1099.YEARS)
@pytest.mark.parametrize("kind", ["nec", "misc"])
def test_every_box_has_a_place_on_the_form(year, kind):
    amounts = {box.key: 1000.0 + number for number, box in enumerate(rules_1099.boxes(year).values()) if box.form == kind}
    vendor = {"id": 1, "name": "Dana Example", "tin": "XXX-XX-6789", "street": "22 Oak Lane", "room": "", "city": "Baltimore", "state": "MD", "zip": "21201"}
    form = {
        "year": year, "kind": kind, "payer": PAYER, "vendor": vendor, "boxes": amounts, "tip_code": "101", "corrected": True,
        "state": {"state": "MD", "number": "98765432", "income": 5000.0},
    }  # fmt: skip
    pages = text(forms_1099.printed([form], {}))
    for page in (pages[0], pages[2]):
        assert all(f"{amount:,.2f}" in page for key, amount in amounts.items() if key != "sales")
        assert "MD 98765432" in page and "Dana Example" in page


def test_reading_numbers():
    from orinwon.pages import InputError

    assert read_tin("ein", "12-3456789") == "123456789"
    assert read_tin("ssn", "912 34 5678") == "912345678"
    for kind, typed in (("ssn", "000-12-3456"), ("ein", "12345"), ("ein", "111111111")):
        with pytest.raises(InputError):
            read_tin(kind, typed)
