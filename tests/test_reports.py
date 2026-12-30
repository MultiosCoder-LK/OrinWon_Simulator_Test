"""The reporting tool: its fields and formulas, who sees what, and saved reports."""

import json
from io import BytesIO

import pytest
from openpyxl import load_workbook

from orinwon.access import Access
from sections.reporting.tool.automatic import private_name
from sections.reporting.tool.catalog import TABLES
from sections.reporting.tool.data import Store
from sections.reporting.tool.formulas import Compiler, FormulaError
from sections.reporting.tool.known import KNOWN
from sections.reporting.tool.ready import REPORTS

from .test_ledger import Books
from .test_payroll import payroll  # noqa: F401
from .test_travel import company  # noqa: F401

TOOL = "/api/sections/reporting/reporting-tool"


class Reader:
    """The reporting tool as one person uses it."""

    def __init__(self, site):
        self.site = site

    def send(self, path, body=None, status=200):
        response = self.site.post(f"{TOOL}/{path}", json=body or {})
        assert response.status_code == status, response.text
        return response.json() if response.content else None

    def get(self, path, status=200):
        response = self.site.get(f"{TOOL}/{path}")
        assert response.status_code == status, response.text
        return response.json()

    def ask(self, *values, groups=(), status=200, **more):
        values = [value if isinstance(value, dict) else {"field": value, "agg": "" if value.startswith("#") else "sum"} for value in values]
        return self.send("query", {"groups": list(groups), "values": values, "filters": [], **more}, status)

    def rows(self, *values, groups, **more):
        found = self.ask(*values, groups=groups, **more)
        return {key[0] if len(key) == 1 else tuple(key): cells[0][0] if len(values) == 1 else tuple(cells[0]) for key, cells in zip(found["keys"], found["cells"], strict=True)}

    def try_out(self, formula, kind="measure", table="Ledger", **more):
        return self.send("check", {"kind": kind, "name": "Try", "table": table, "formula": formula, **more})

    def value(self, formula):
        found = self.try_out(formula)
        assert not found["error"], found["error"]
        return found["value"]

    def make(self, name, formula, kind="measure", table="Ledger", id=None, version=0, status=200, **more):
        return self.send(f"fields/{id[1:]}" if id else "fields", {"kind": kind, "name": name, "table": table, "formula": formula, "version": version, **more}, status)

    def tables(self):
        return {table["name"]: {field["name"] for field in table["fields"]} for table in self.get("model")["tables"]}


def report(*visuals, filters=(), **more):
    shown = [{"id": f"v{n}", "kind": "table", "x": 0, "y": n * 8, "w": 12, "h": 8, **visual} for n, visual in enumerate(visuals)]
    page = {"id": "p", "name": "Page", "filters": [], "visuals": shown}
    return {"name": "Mine", "summary": "", "shared": False, "definition": {"filters": list(filters), "pages": [page]}, **more}


@pytest.fixture
def tool(payroll):  # noqa: F811
    """An admin with a few entries in two years."""
    with payroll.pool.connection() as db:
        db.execute("TRUNCATE report_reports, report_fields")
    books = Books(payroll.site)
    ada = books.post("parties", {"kind": "customer", "name": "Ada Co"})
    bee = books.post("parties", {"kind": "customer", "name": "Bee Co"})
    for day, customer, amount in (("2025-02-10", ada, 100), ("2026-01-15", ada, 200), ("2026-02-10", ada, 150), ("2026-02-20", bee, 50)):
        books.post("entries/invoice", books.invoice(day, customer, amount))
    books.post("entries/journal", books.journal("2026-02-28", ("6200", 80), ("1000", -80)))
    made = Reader(payroll.site)
    made.books, made.payroll = books, payroll
    made.ada = ada
    yield made
    with payroll.pool.connection() as db:
        db.execute("TRUNCATE report_reports, report_fields")


# Numbers


def test_totals_match_the_books(tool):
    assert tool.value("[Revenue]") == 500
    income = tool.books.rows("income", first="2026-01-01", last="2026-12-31")
    this_year = [{"field": "Date[Year]", "op": "in", "values": [2026]}]
    assert tool.ask("#revenue", "#net-income", filters=this_year)["cells"][0][0] == [400, 320]
    assert {400, 320} <= {value for values in income.values() for value in values}
    assert tool.rows("#revenue", groups=["Customers and Vendors[Name]"]) == {"Ada Co": 450, "Bee Co": 50}
    assert tool.rows("Invoices[Total]", groups=["Date[Year]"]) == {2025: 100, 2026: 400}


def test_a_total_is_worked_out_again_and_not_added_up(tool):
    average = {"field": "Invoices[Total]", "agg": "average"}
    found = tool.ask(average, groups=["Customers and Vendors[Name]"], totals=True)
    assert found["total"] == [125] and [row[0][0] for row in found["cells"]] == [150, 50]


def test_filters_order_and_the_first_few(tool):
    names = ["Customers and Vendors[Name]"]
    contains = [{"field": names[0], "op": "contains", "text": "bee"}]
    assert tool.rows("Invoices[Total]", groups=names, filters=contains) == {"Bee Co": 50}
    above = [{"field": "Invoices[Total]", "op": "compare", "sign": ">", "low": 100}]
    assert tool.rows("Invoices[Total]", groups=names, filters=above) == {"Ada Co": 450}
    first = tool.ask("Invoices[Total]", groups=names, sort={"by": "value", "index": 0, "down": False}, limit=1)
    assert first["keys"] == [["Bee Co"]] and first["more"] == 1
    top = [{"field": names[0], "op": "top", "count": 1, "by": {"field": "Invoices[Total]", "agg": "sum"}}]
    assert tool.rows("Invoices[Total]", groups=names, filters=top) == {"Ada Co": 450}


def test_formulas(tool):
    assert tool.value("DIVIDE([Net income], [Revenue])") == pytest.approx(0.84)
    assert tool.value("CALCULATE([Revenue], 'Date'[Year] = 2025)") == 100
    assert tool.value("CALCULATE(CALCULATE([Revenue], SAMEPERIODLASTYEAR('Date'[Date])), 'Date'[Year] = 2026)") == 100
    assert tool.value("SUMX(Invoices, Invoices[Total] * 2)") == 1000
    assert tool.value("VAR all = [Revenue] VAR ada = CALCULATE([Revenue], 'Customers and Vendors'[Name] = \"Ada Co\") RETURN ada / all") == pytest.approx(0.9)
    assert tool.value("COUNTROWS(FILTER('Customers and Vendors', [Revenue] > 100))") == 1
    assert tool.value('IF([Revenue] > 1, "Good", "Bad") & "!"') == "Good!"
    share = tool.make("Share", "DIVIDE([Revenue], CALCULATE([Revenue], ALL('Customers and Vendors')))")["id"]
    assert tool.rows(share, groups=["Customers and Vendors[Name]"]) == {"Ada Co": 0.9, "Bee Co": 0.1}
    running = tool.make("Running", "TOTALYTD([Revenue], 'Date'[Date])")["id"]
    months = tool.rows(running, groups=["Date[Year and month]"], filters=[{"field": "Date[Date]", "op": "between", "low": "2026-01-01", "high": "2026-02-28"}])
    assert list(months.values()) == [200, 400]


@pytest.mark.parametrize("formula, says", [
    ("SUM(Ledger[Amount]", "closed"),
    ("SUM(Ledger[Nope])", "no field named Nope"),
    ("NOPE(1)", "NOPE"),
    ("[Try]", "circle"),
    ("Ledger[Amount]", "Ledger[Amount]"),
])  # fmt: skip
def test_mistakes_are_explained(tool, formula, says):
    assert says in tool.try_out(formula)["error"]


def test_a_formula_cannot_run_forever(tool):
    deep = "COUNTROWS(" + "CROSSJOIN('Date', " * 4 + "'Date'" + ")" * 5
    assert tool.try_out(deep)["error"]
    assert tool.try_out("(" * 2900 + "1" + ")" * 2900)["error"]


# Custom fields


def test_columns_and_functions(tool):
    size = tool.make("Size", 'IF(Invoices[Total] >= 150, "Large", "Small")', "column", "Invoices")["id"]
    assert tool.rows("Invoices[Total]", groups=[size]) == {"Large": 350, "Small": 150}
    inputs = [{"name": "part", "how": "value"}, {"name": "whole", "how": "value"}]
    tool.make("Portion", "DIVIDE(part, whole)", "function", "", inputs=inputs)
    assert tool.value("Portion(1, 4)") == 0.25
    assert "Portion" in tool.make("Portion", "part", "function", "", inputs=inputs, status=400)["detail"]


def test_a_new_name_goes_into_the_formulas_that_use_it(tool):
    base = tool.make("Base", "SUM(Invoices[Total])", table="Invoices")["id"]
    double = tool.make("Double", "[Base] * 2", table="Invoices")["id"]
    assert tool.get(f"fields/{base[1:]}")["fields"] == ["Double"]
    tool.make("Billed", "SUM(Invoices[Total])", table="Invoices", id=base, version=1)
    custom = {one["id"]: one for one in tool.get("model")["custom"]}
    assert custom[double]["formula"] == "[Billed] * 2" and not custom[double]["error"]
    assert "Double" in tool.send(f"fields/{base[1:]}/delete", {"version": 2}, 400)["detail"]
    # Someone else changed it in the meantime.
    tool.make("Billed", "1", table="Invoices", id=base, version=1, status=400)
    # A circle is refused.
    assert tool.make("Billed", "[Double]", table="Invoices", id=base, version=2, status=400)
    tool.send(f"fields/{double[1:]}/delete", {"version": custom[double]["version"]})
    tool.send(f"fields/{base[1:]}/delete", {"version": 2})
    assert not [one for one in tool.get("model")["custom"] if not one["ready"]]


# Who sees what


def test_nothing_private_is_a_field():
    names = {f"{table.name} {column.name}".lower() for table in TABLES.values() for column in table.columns}
    for word in ("ssn", "social", "taxpayer", "passcode", "private", "password", "routing", "bank account", "birth", "street", "email", "hash", "encrypted"):
        assert not [name for name in names if word in name], word


def test_people_only_get_the_data_of_their_group(company):  # noqa: F811
    pat, ann, admin = Reader(company.pat.site), Reader(company.ann.site), Reader(company.admin.site)
    with company.pool.connection() as db:
        db.execute("TRUNCATE report_reports, report_fields")
        for group in ("Accounts Payable", "Travelers"):
            db.execute("UPDATE user_groups SET access = access || '{\"reporting\": \"full\"}' WHERE name = %s", (group,))
    everything = admin.tables()
    assert set(everything) == set(TABLES)
    assert "Paychecks" not in pat.tables() and "Employees" not in ann.tables() and "Ledger" not in ann.tables()
    # Not by asking for it either, nor through a formula, a list of values, or a file.
    for one in (pat, ann):
        assert "Paychecks" in one.ask("Paychecks[Net pay]", status=400)["detail"]
        assert one.try_out("SUM(Paychecks[Net pay])")["error"]
        one.send("values", {"field": "Paychecks[Net pay]"}, 400)
        one.send("export", {"query": {"groups": [], "values": [{"field": "Paychecks[Net pay]", "agg": "sum"}], "filters": []}, "title": "x", "format": "csv"}, 400)
    # A shared measure over them says that it doesn't work, without its number.
    made = admin.make("Net paid", "SUM(Paychecks[Net pay])", table="Paychecks")["id"]
    assert ann.ask(made, status=400)["detail"]
    assert next(one for one in ann.get("model")["custom"] if one["id"] == made)["error"]
    with company.pool.connection() as db:
        db.execute("TRUNCATE report_reports, report_fields")


def test_pay_of_people_needs_payroll(company):  # noqa: F811
    with company.pool.connection() as db:
        db.execute("UPDATE user_groups SET access = '{\"travel\": \"own\", \"reporting\": \"read\", \"hr\": \"own\", \"payroll\": \"own\"}' WHERE name = 'Travelers'")
    ann = Reader(company.ann.site)
    assert not {"Employees", "Paychecks", "Hours", "Leave Balances"} & set(ann.tables())
    # Reading reports isn't building them.
    assert not ann.get("model")["can"]["build"]
    assert ann.site.post(f"{TOOL}/reports", json=report()).status_code == 403
    assert ann.site.post(f"{TOOL}/fields", json={"kind": "measure", "name": "A", "table": "Date", "formula": "1"}).status_code == 403


def test_no_access_without_the_section(newcomer, site):
    assert newcomer[0].get(f"{TOOL}/model").status_code in (403, 404)


# Reports


def test_ready_made_reports_work(tool):
    listed = {one["id"] for one in tool.get("reports")["ready"]}
    assert listed == set(REPORTS)
    for id in listed:
        opened = tool.get(f"reports/{id}")
        for page in opened["definition"]["pages"]:
            for visual in page["visuals"]:
                if visual["values"]:
                    filters = opened["definition"]["filters"] + page["filters"] + visual["filters"]
                    tool.send("query", {"groups": visual["groups"], "series": visual["series"], "values": visual["values"], "filters": filters, "totals": True})


def test_reports_are_private_until_shared(company):  # noqa: F811
    with company.pool.connection() as db:
        db.execute("TRUNCATE report_reports, report_fields")
        db.execute("UPDATE user_groups SET access = access || '{\"reporting\": \"full\"}' WHERE name IN ('Accounts Payable', 'Travelers')")
    pat, ann, admin = Reader(company.pat.site), Reader(company.ann.site), Reader(company.admin.site)
    visual = {"groups": ["Customers and Vendors[Name]"], "values": [{"field": "Ledger[Amount]", "agg": "sum"}]}
    only_one = {"field": "Customers and Vendors[Name]", "op": "in", "values": ["Secret Co"]}
    id = pat.send("reports", report(visual, filters=[only_one]))["id"]
    assert ann.get("reports")["reports"] == [] and "shared" in ann.get(f"reports/{id}", 400)["detail"]
    admin.get(f"reports/{id}", 400)
    pat.send(f"reports/{id}", report(visual, filters=[only_one], shared=True, version=1))
    seen = ann.get(f"reports/{id}")
    # The values of a filter are data too.
    assert seen["hidden"] and "Secret Co" not in json.dumps(seen) and not seen["can_change"]
    ann.send(f"reports/{id}", report(visual, version=2), 400)
    ann.send(f"reports/{id}/delete", {}, 400)
    # The filter still counts: without what it was, there is no number, and not another one.
    filters = seen["definition"]["filters"]
    ann.send("query", {"groups": [], "values": [{"field": "Expenses[Amount]", "agg": "sum"}], "filters": filters}, 400)
    # An old copy doesn't overwrite a newer one.
    assert "changed" in pat.send(f"reports/{id}", report(visual, version=1), 400)["detail"]
    pat.send(f"reports/{id}/delete")
    pat.get(f"reports/{id}", 400)


def test_a_report_has_limits(tool):
    many = [{"kind": "text", "text": "x"}] * 500
    assert tool.site.post(f"{TOOL}/reports", json=report(*many)).status_code in (400, 422)
    assert tool.send("reports", report(name=" "), 400)["detail"] == "Give the report a name."


def test_files(tool):
    query = {"groups": ["Customers and Vendors[Name]"], "values": [{"field": "Invoices[Total]", "agg": "sum"}], "filters": [], "totals": True}
    made = tool.site.post(f"{TOOL}/export", json={"query": query, "title": "Sales", "format": "xlsx"})
    cells = [cell for row in load_workbook(BytesIO(made.content)).active.iter_rows(values_only=True) for cell in row]
    assert {"Ada Co", 450, 500} <= set(cells)
    text = tool.site.post(f"{TOOL}/export", json={"query": query, "title": "Sales", "format": "csv"}).text
    assert "Ada Co" in text and "450" in text


def test_a_name_cannot_become_a_formula_in_excel(tool):
    party = tool.books.post("parties", {"kind": "customer", "name": "=HYPERLINK(1)"})
    tool.books.post("entries/invoice", tool.books.invoice("2026-03-01", party, 10))
    query = {"groups": ["Customers and Vendors[Name]"], "values": [{"field": "Invoices[Total]", "agg": "sum"}], "filters": []}
    made = tool.site.post(f"{TOOL}/export", json={"query": query, "title": "Sales", "format": "xlsx"})
    kinds = {cell.value: cell.data_type for row in load_workbook(BytesIO(made.content)).active.iter_rows() for cell in row}
    assert kinds.get("=HYPERLINK(1)", "s") == "s"


def test_new_entries_show_at_once(tool):
    assert tool.value("[Revenue]") == 500
    tool.books.post("entries/invoice", tool.books.invoice("2026-03-01", tool.ada, 25))
    assert tool.value("[Revenue]") == 525


# New tables and columns of the database

NEW = """
CREATE TABLE fleet_vehicles (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY, name text NOT NULL, bought date NOT NULL, price numeric(12,2), miles numeric,
    employee_id integer REFERENCES pay_employees, driver_ssn text, note text, papers text, photo bytea, home_street text, api_token text, vin text
);
COMMENT ON COLUMN fleet_vehicles.papers IS 'Private';
COMMENT ON COLUMN fleet_vehicles.price IS 'What it cost to buy';
CREATE TABLE fleet_trips (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY, vehicle_id integer REFERENCES fleet_vehicles, day date, "tripCost" numeric, user_id bigint REFERENCES users
);
CREATE TABLE employee_bank_details (id integer PRIMARY KEY, city text, amount numeric);
ALTER TABLE ledger_parties ADD COLUMN region text, ADD COLUMN bank_name text;
ALTER TABLE ledger_transactions ADD COLUMN sales_channel text;
ALTER TABLE hr_grades ADD COLUMN bonus_percent numeric;
"""
GONE = """
DROP TABLE IF EXISTS fleet_trips, fleet_vehicles, employee_bank_details;
ALTER TABLE ledger_parties DROP COLUMN IF EXISTS region, DROP COLUMN IF EXISTS bank_name;
ALTER TABLE ledger_transactions DROP COLUMN IF EXISTS sales_channel;
ALTER TABLE hr_grades DROP COLUMN IF EXISTS bonus_percent;
TRUNCATE report_openings;
"""


@pytest.fixture
def changed(tool):
    """The database after someone added tables and columns to it."""
    pool = tool.payroll.pool
    try:
        tool.before = tool.tables()
        with pool.connection() as db:
            db.execute(NEW)
            db.execute(
                "INSERT INTO fleet_vehicles (name, bought, price, miles, note, vin) VALUES "
                "('Van', '2026-01-05', 30000, 'NaN', 'Red', 'A1'), ('Truck', '2026-02-05', 50000, 12, 'His number is 123-45-6789', 'B2')"
            )
            db.execute("INSERT INTO fleet_trips (vehicle_id, day, \"tripCost\") SELECT id, bought + 1, price / 1000 FROM fleet_vehicles")
            db.execute("UPDATE ledger_parties SET region = 'North' WHERE name = 'Ada Co'")
            db.execute("UPDATE ledger_transactions SET sales_channel = 'Web' WHERE kind = 'invoice' AND total = 50")
        yield tool
    finally:
        with pool.connection() as db:
            db.execute(GONE)


def test_new_tables_and_columns_become_fields(changed):
    after = changed.tables()
    assert after["Fleet Vehicles"] == {"Name", "Bought", "Price", "Miles", "Vin"}
    assert after["Fleet Trips"] == {"Vehicle", "Day", "Trip cost"}
    assert after["Customers and Vendors"] - changed.before["Customers and Vendors"] == {"Region"}
    assert after["Invoices"] - changed.before["Invoices"] == {"Sales channel"} == after["Ledger"] - changed.before["Ledger"]
    assert after["Grades"] == {"Name", "Bonus percent"}
    # They work like every other field: with the calendar, and with the tables that they joined.
    assert changed.rows("Fleet Vehicles[Price]", groups=["Date[Year and month]"]) == {"Jan 2026": 30000, "Feb 2026": 50000}
    assert changed.rows("Fleet Trips[Trip cost]", groups=["Fleet Trips[Vehicle]"]) == {"Van": 30, "Truck": 50}
    assert changed.rows("Invoices[Total]", groups=["Customers and Vendors[Region]"]) == {"North": 450, None: 50}
    assert changed.rows("Invoices[Total]", groups=["Invoices[Sales channel]"]) == {"Web": 50, None: 450}
    assert changed.value("SUMX('Fleet Vehicles', 'Fleet Vehicles'[Price] / 1000)") == 80
    assert changed.value("SUM('Fleet Vehicles'[Miles])") == 12
    assert changed.value("[Revenue]") == 500


def test_private_data_in_new_columns_is_left_out(changed):
    found = changed.get("new")
    why = {(one["table"], one["column"]): one["why"] for one in found["left_out"]}
    for column in ("driver_ssn", "note", "papers", "photo", "home_street", "api_token", "id"):
        assert ("fleet_vehicles", column) in why
    assert "Social Security" in why["fleet_vehicles", "note"] and "Bank" in why["ledger_parties", "bank_name"]
    assert ("employee_bank_details", "amount") in why and "login" in why["fleet_trips", "user_id"]
    assert "123-45-6789" not in json.dumps([found, changed.get("model")])
    changed.ask({"field": "Fleet Vehicles[Note]", "agg": "count"}, status=400)


@pytest.mark.parametrize("name", [
    "ssn", "SSN", "ssn_last4", "employeeSSN", "social_security_number", "socialSecurityNo", "tax_id", "tin", "ein", "itin_encrypted", "bank_account",
    "bankAccountNumber", "routing_number", "routing", "account_number", "iban", "card_number", "password", "password_hash", "userPassword", "passcode",
    "private_key", "api_key", "accessToken", "client_secret", "pin", "date_of_birth", "dob", "birth_date", "birthday", "drivers_license", "passport_no",
])  # fmt: skip
def test_names_of_private_columns(name):
    assert private_name(name)


@pytest.mark.parametrize("name", ["class_name", "business_name", "shipping_cost", "opinion", "spinning", "meeting", "accounts", "key_date", "hashtag", "reinvested", "card_color"])
def test_names_that_only_look_private(name):
    assert not private_name(name)


def test_admins_choose_who_sees_new_fields(changed):
    pool = changed.payroll.pool
    with pool.connection() as db:
        group = db.execute(
            "INSERT INTO user_groups (name, access) VALUES ('Fleet', '{\"reporting\": \"full\", \"accounting\": \"read\"}') RETURNING id"
        ).fetchone()["id"]
    try:
        store = Store(pool)
        inside = Access(groups=({"reporting": "full", "accounting": "read"},), ids=frozenset({group}))
        outside = Access(groups=inside.groups, ids=frozenset({group + 1}))
        no_books = Access(groups=({"reporting": "full"},), ids=frozenset({group}))

        def seen(access):
            return {f"{table}[{column.name}]" for table, columns in store.dataset(access).visible.items() for column in columns}

        assert not any("Fleet" in field or "Region" in field for field in seen(inside))
        with pytest.raises(FormulaError, match="access"):
            Compiler(store.dataset(inside), []).table_named("Fleet Vehicles")
        fields = [["fleet_vehicles", "name"], ["fleet_vehicles", "price"], ["ledger_parties", "region"]]
        changed.send("new", {"fields": fields, "group": group, "on": True})
        chosen = {"Fleet Vehicles[Name]", "Fleet Vehicles[Price]", "Customers and Vendors[Region]"}
        assert {field for field in seen(inside) if "Fleet" in field or "Region" in field} == chosen
        assert not chosen & seen(outside)
        # Choosing a field doesn't open the table of another section that it is in.
        assert chosen & seen(no_books) == {"Fleet Vehicles[Name]", "Fleet Vehicles[Price]"}
        changed.send("new", {"fields": fields[:2], "group": group, "on": False})
        assert chosen & seen(inside) == {"Customers and Vendors[Region]"}
        changed.send("new", {"fields": [["users", "email_encrypted"]], "group": group, "on": True}, 400)
        changed.send("new", {"fields": [["fleet_vehicles", "driver_ssn"]], "group": group, "on": True}, 400)
    finally:
        with pool.connection() as db:
            db.execute("DELETE FROM user_groups WHERE id = %s", (group,))


def test_only_admins_choose(company):  # noqa: F811
    with company.pool.connection() as db:
        db.execute("UPDATE user_groups SET access = access || '{\"reporting\": \"full\"}' WHERE name = 'Accounts Payable'")
    pat = Reader(company.pat.site)
    pat.get("new", 403)
    pat.send("new", {"fields": [], "group": 1, "on": True}, 403)


def test_nothing_is_new_that_was_looked_at(pool):
    """known.py is about this database, and a table of reports finds new columns by the key it says."""
    with pool.connection() as db:
        rows = db.execute("SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = current_schema()").fetchall()
    there = {(row["table_name"], row["column_name"]) for row in rows}
    assert {(table, column) for table, columns in KNOWN.items() for column in columns.split()} <= there
    for table in TABLES.values():
        assert set(table.sources) <= set(KNOWN) and set(table.sources.values()) <= {column.name for column in table.columns if column.hidden}
