"""The sample data has to hang together, whatever day it is made on."""

import io
from datetime import date

import pytest
from pypdf import PdfReader

from orinwon.database import connect
from orinwon.vault import Vault
from sample.build import build
from sample.company import STAFF
from sections.finance.budget import ledger
from sections.finance.budget.store import Plan
from sections.hr.populus import documents, views
from sections.payroll.engine import leave, people, periods, quarters, runs, w2

TODAY = date(2026, 12, 26)
VAULT = Vault("s" * 40)


@pytest.fixture(scope="module")
def db():
    with connect("") as pool, pool.connection() as db, db.transaction(force_rollback=True):
        db.execute(
            "INSERT INTO users (id, email_hash, email_encrypted, private_key_hash) OVERRIDING SYSTEM VALUE VALUES (7, 'n', 'x', 'x')"
        )
        build(db, VAULT, 7, TODAY)
        yield db


def one(db, query, *values):
    return next(iter(db.execute(query, values).fetchone().values()))


def test_the_ledger_balances_and_there_is_always_money(db):
    assert one(db, "SELECT count(*) FROM (SELECT FROM ledger_lines GROUP BY transaction_id HAVING sum(amount) <> 0) AS off") == 0
    least = one(
        db,
        """
        SELECT min(balance) FROM (
            SELECT sum(sum(amount)) OVER (ORDER BY day) AS balance FROM ledger_lines JOIN ledger_transactions ON ledger_transactions.id = transaction_id
            JOIN ledger_accounts ON ledger_accounts.id = account_id WHERE ledger_accounts.type = 'bank' AND NOT voided GROUP BY day
        ) AS days
        """,
    )
    assert least > 50_000


def test_payroll_paid_everyone_and_left_one_period_to_do(db):
    settings = periods.load_settings(db)
    assert one(db, "SELECT count(*) FROM pay_runs WHERE kind = 'regular' AND status = 'final'") == 25
    newest = one(db, "SELECT max(last) FROM pay_runs WHERE kind = 'regular'")
    waiting = periods.period_of(settings, newest + periods.timedelta(days=1))
    assert waiting.last < TODAY and one(db, "SELECT count(*) FROM pay_exports WHERE first = %s", waiting.first) == 0
    # Nothing from an exported period is unpaid, and what was accrued was paid out.
    assert one(db, "SELECT count(*) FROM pay_export_lines WHERE run_id IS NULL") == 0
    assert one(db, "SELECT sum(amount) FROM ledger_lines JOIN pay_accounts USING (account_id) WHERE key = 'accrued'") == 0
    assert one(db, "SELECT count(DISTINCT employee_id) FROM pay_checks") == len(STAFF)
    run = runs.find(db, runs.start(db, 7, "regular", waiting.first, waiting.pay_day))
    assert not [problem for problem in runs.problems_of(db, run, runs.draft_checks(db, run)[0]) if "tax" in problem.lower()]


def test_returns_are_filed_and_w2s_can_be_made(db):
    for number in (1, 2, 3):
        overview = quarters.overview(db, quarters.read(db, 2026, number), TODAY)
        assert len(overview["forms"]) == 5 and all(form["filed"] for form in overview["forms"])
        assert overview["waiting"] == [] and overview["schedule"]["kind"] == "monthly"
        assert all(not form["problems"] for form in overview["forms"])
    assert len(w2._forms(db, 2026)) == len(STAFF)


def test_the_budget_ends_with_the_cash_that_the_ledger_has(db):
    plan = Plan(db, one(db, "SELECT min(id) FROM plans"))
    model = plan.load_model()
    names = {item.name: item.id for item in model.accounts.items.values()}
    versions = {version.kind: version for version in plan.load_versions().values()}
    cube = plan.load_planner(model, versions["actual"], 2026).cube
    query = """
        SELECT sum(amount) FROM ledger_lines JOIN ledger_transactions ON ledger_transactions.id = transaction_id
        JOIN ledger_accounts ON ledger_accounts.id = account_id WHERE type = ANY(%s) AND NOT voided AND day <= '2026-11-30'
    """
    assert cube.value(names["Cash at the end"], (11,)) == one(db, query, ["bank"])
    year = tuple(range(1, 12))
    assert cube.value(names["Operating income"], year) == -one(db, query, ["income", "cost_of_sales", "expense"])
    assert cube.value(names["Gross profit"], year) == -one(db, query, ["income", "cost_of_sales"])
    assert plan.load_planner(model, versions["forecast"], 2026).cube.value(names["Cash at the end"], (12,)) > 0


def test_actuals_from_accounting_are_the_same(db):
    """What the budget suggests for each account gives the numbers that the sample was made with."""
    plan = Plan(db, one(db, "SELECT min(id) FROM plans"))
    actual = next(version for version in plan.load_versions().values() if version.kind == "actual")
    before = plan.load_cells(actual.id, 2026)
    with db.transaction(force_rollback=True):
        report = ledger.bring_in(plan, 7, ledger.Months(2026, 1, 11), {}, True)
        after = plan.load_cells(actual.id, 2026)
    assert {leaf: (before.get(leaf), after.get(leaf)) for leaf in before | after if before.get(leaf) != after.get(leaf)} == {}
    assert report["cells"] == 0 and report["added"] == report["skipped"] == []
    assert [check["books"] for check in report["checks"]] == [check["plan"] for check in report["checks"]]


def test_bank_statements_are_reconciled(db):
    rows = db.execute("SELECT finished FROM ledger_reconciliations ORDER BY last").fetchall()
    assert [row["finished"] for row in rows] == [True] * 10 + [False]


def test_people_are_complete_and_made_up(db):
    employees = people.load_employees(db)
    assert len(employees) == len(STAFF) and sum(1 for one in employees.values() if one["ended"]) == 2
    for row in db.execute("SELECT ssn_encrypted, email, phone, personal_email FROM pay_employees JOIN hr_people ON employee_id = id"):
        assert VAULT.decrypt(row["ssn_encrypted"]).startswith("90000")
        assert row["email"].endswith(".example") and row["personal_email"].endswith("@example.com") and row["phone"].startswith("555-01")
    row = db.execute("SELECT id, employee_id FROM hr_documents WHERE kind = 'w4' ORDER BY id LIMIT 1").fetchone()
    name, media, content = documents.open_file(db, VAULT, 7, row["employee_id"], row["id"], TODAY)
    text = PdfReader(io.BytesIO(content)).pages[0].extract_text()
    assert media == "application/pdf" and "Grace Holloway" in text and "SAMPLE" in text


def test_records_show_the_overtime_of_the_timecards(db):
    tanya = next(id for id, employee in people.load_employees(db).items() if employee["name"] == "Tanya Brooks")
    rows = views.person(db, tanya, TODAY, {})["time"]["periods"]
    assert any(row["overtime"] == 90 for row in rows) and all(row["overtime"] < row["worked"] / 5 for row in rows if row["worked"])


def test_pay_types_are_in_the_paychecks(db):
    rows = db.execute("SELECT type.name, sum(amount) AS amount FROM pay_types AS type JOIN pay_export_lines ON right(code, -1) = type.id::text GROUP BY 1")
    paid = {row["name"]: row["amount"] for row in rows}
    assert all(paid[name] > 0 for name in ("Night differential", "Saturday pay", "Hazard pay"))
    assert one(db, "SELECT count(*) FROM pay_export_lines WHERE code = '+OT'") > 0


def test_leave_grows_with_the_months_worked(db):
    employees = {employee["name"]: employee for employee in people.load_employees(db).values()}
    rates = {}
    for name in ("Tyrell Jackson", "Sofia Alvarez", "Rachel Kim", "Owen Murphy", "Grace Holloway"):
        found = leave.of_person(db, employees[name], TODAY, {})
        rates[name] = next(type for type in found["balances"] if type["code"] == "PTO")["rate"]
    assert [rate.split(" h")[0] for rate in rates.values()] == ["3.08", "3.7", "4.62", "4.62", "6.16"]
