from datetime import date
from decimal import Decimal

import pytest

from orinwon.catalog import load_sections
from orinwon.pages import Choice, Day, InputError, Number, money

LOAN = "/api/sections/finance/loan-payment"


@pytest.mark.parametrize("path", ["/api/sections", LOAN])
def test_pages_need_a_login(site, path):
    assert site.get(path).status_code == 401
    assert site.post(LOAN, json={}).status_code == 401


def test_tabs(sam):
    names = [s["name"] for s in sam[0].get("/api/sections").json()]
    assert names == ["Finance", "Accounting", "Payroll", "Travel & Expense", "Reporting", "HR"]


def test_loan_payment(sam):
    site, _ = sam
    assert [f["name"] for f in site.get(LOAN).json()] == ["amount", "rate", "years"]
    figures, table = site.post(LOAN, json={"amount": "250,000", "rate": "6", "years": "30"}).json()
    assert figures["values"][0] == {"label": "Monthly payment", "value": "$1,498.88"}
    assert len(table["rows"]) == 30
    assert table["rows"][-1][-1] == "$0.00"


def test_loan_totals_add_up():
    run = load_sections()["finance"].pages["loan-payment"].run
    for amount, rate, years in ((250000, 6, 30), (1200, 0, 1), (1, 5, 50), (999.99, 99, 2)):
        figures, table = run(Decimal(str(amount)), Decimal(rate), years)
        principal = sum(Decimal(row[1].replace("$", "").replace(",", "")) for row in table.rows)
        assert principal == Decimal(str(amount))
        assert table.rows[-1][-1] == "$0.00"


def test_bad_input_is_explained(sam):
    response = sam[0].post(LOAN, json={"amount": "lots", "rate": "6", "years": "30"})
    assert (response.status_code, response.json()["detail"]) == (400, "Loan amount: enter a number.")


def test_planned_and_missing_pages(sam):
    for path in ("reporting/reporting-tool", "finance/nope", "nope/nope"):
        assert sam[0].get(f"/api/sections/{path}").status_code == 404


def test_fields_read_what_was_typed():
    assert Number(label="N", whole=True).read("1,200") == 1200
    assert Day(label="D").read("2026-12-25") == date(2026, 12, 25)
    assert Choice(label="C", options=["a", "b"]).read("b") == "b"
    bad = [(Number(label="N"), "NaN"), (Number(label="N"), "-1"), (Number(label="N", whole=True), "1.5")]
    bad += [(Day(label="D"), "soon"), (Choice(label="C", options=["a"]), "z")]
    for item, typed in bad:
        with pytest.raises(InputError):
            item.read(typed)


def test_money():
    assert (money(Decimal("1234.5")), money(Decimal(-3))) == ("$1,234.50", "-$3.00")
