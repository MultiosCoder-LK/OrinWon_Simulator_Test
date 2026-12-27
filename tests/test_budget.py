import io
from datetime import date
from decimal import Decimal

import pytest
from openpyxl import load_workbook

from orinwon.pages import InputError
from sections.finance.budget import files
from sections.finance.budget.cube import YEAR, Account, Cube, Model, Planner, Tree
from sections.finance.budget.formulas import parse, with_ids, with_names, work_out
from sections.finance.budget.templates import TEMPLATES

from .conftest import SAM
from .test_ledger import Books

PLANS = "/api/sections/finance/budget-and-forecast/plans"
BASE = f"{PLANS}/1"  # The company plan, which is there from the start.
ACTUAL, BUDGET, FORECAST = 1, 2, 3
INCOME, GROSS, REVENUE, PRODUCT, SERVICE = 1, 2, 3, 4, 5
EXPENSES, PEOPLE, SALARIES, TAXES, BENEFITS, ADVERTISING, MARGIN, TAX_RATE = 10, 11, 12, 13, 14, 15, 20, 22
JANUARY = (1,)


def money(id, name, parent=None, weight=1, month_rule=None, total_rule=None, format="money"):
    return Account(id, name, parent, weight, format, month_rule, total_rule, False)


@pytest.fixture
def model():
    accounts = [
        money(1, "Profit"),
        money(2, "Revenue", 1),
        money(3, "Costs", 1, -1),
        money(4, "Salaries", 3),
        money(5, "Taxes", 3, month_rule="{4} * {8}"),
        money(6, "Rent", 3),
        money(7, "Margin", month_rule="{1} / {2}", total_rule="{1} / {2}", format="percent"),
        money(8, "Tax rate", total_rule="{5} / {4}", format="percent"),
    ]
    return Model(Tree(accounts))


def planner(model, cells=None, closed=()):
    return Planner(Cube(model, {k: Decimal(str(v)) for k, v in (cells or {}).items()}, closed), frozenset(closed))


def test_formulas():
    def result(text):
        return work_out(parse(text), {1: Decimal(10), 2: Decimal(4)}.get)

    assert result("{1} - {2} - 1") == 5
    assert result("-{1} + 2 * ({2} + .5)") == -1
    assert result("{1} / ({2} - 4)") is None
    assert with_ids("[ big   Rent ] * 2", {"big rent": 7}) == "{7} * 2"
    assert with_names("{7} * 2", {7: "Rent"}) == "[Rent] * 2"
    for bad in ("{1} {2}", "({1}", "{1} +", "* 2", "__import__('os')", "1 ** 2", "()"):
        with pytest.raises(InputError):
            parse(bad)
    for bad in ("[Nope]", "{1} + 2", "[Rent"):
        with pytest.raises(InputError):
            with_ids(bad, {"rent": 1})


def test_totals_and_rules(model):
    cells = {(2, 1): 1000, (2, 2): 500, (4, 1): 300, (4, 2): 100, (8, 1): 0.1, (8, 2): 0.2}
    cube = planner(model, cells).cube
    assert cube.value(5, YEAR) == 50  # Each month at its own rate, then added up.
    assert cube.value(1, YEAR) == 1500 - 400 - 50
    assert cube.value(7, YEAR) == Decimal(1050) / 1500  # The ratio of totals, not a total of ratios.
    assert cube.value(8, YEAR) == Decimal("0.125")
    assert cube.value(7, (3,)) is None


def test_actuals_ignore_month_rules_but_not_ratios(model):
    cube = planner(model, {(2, 1): 1000, (4, 1): 300, (5, 1): 33, (8, 1): 0.5}, closed=(1,)).cube
    assert cube.value(5, YEAR) == 33
    assert cube.value(8, JANUARY) == Decimal("0.11")


def spread_value(plan, account, months, typed):
    return plan.with_cells(plan.spread(account, months, typed)).cube.value(account, months)


def test_typing_on_a_total_spreads_it(model):
    equal = planner(model).spread(2, YEAR, "100")
    assert len(equal) == 12 and sum(equal.values()) == 100
    assert max(equal.values()) - min(equal.values()) <= Decimal("0.01")
    plan = planner(model, {(4, 1): 300, (6, 1): 100})
    assert plan.spread(3, JANUARY, "+50%") == {(4, 1): 450, (6, 1): 150}
    assert plan.spread(3, JANUARY, "2k")[4, 1] == 1500


@pytest.mark.parametrize("typed", ["1000", "12345.67", "0.01", "0", "-50", "1m"])
def test_spreading_hits_the_number_through_rules(model, typed):
    cells = {(a, m): 97.31 * a + m for a in (4, 6) for m in YEAR} | {(8, m): 0.0765 for m in YEAR}
    expected = Decimal("1000000") if typed == "1m" else Decimal(typed)
    assert spread_value(planner(model, cells), 3, YEAR, typed) == expected
    only_rates = {key: value for key, value in cells.items() if key[0] == 8}
    assert abs(spread_value(planner(model, only_rates), 3, YEAR, typed) - expected) <= Decimal("0.5")


def test_closed_months_stay_put(model):
    plan = planner(model, {(2, m): 100 for m in YEAR}, closed=(1, 2, 3))
    assert plan.spread(2, YEAR, "2100") == {(2, month): 200 for month in range(4, 13)}
    assert plan.why_locked(2, JANUARY) == "closed"


def test_what_is_locked(model):
    plan = planner(model)
    assert [plan.why_locked(a, YEAR) for a in range(1, 9)] == ["mixed", "", "", "", "rule", "", "rule", ""]
    with pytest.raises(InputError, match="formula"):
        plan.spread(5, YEAR, "5")
    assert plan.spread(8, YEAR, "7.65%") == {(8, month): Decimal("0.0765") for month in YEAR}


@pytest.mark.parametrize("typed", ["abc", "10%", "NaN", "Infinity", "1e30", "+%", "k", "()"])
def test_bad_numbers(model, typed):
    with pytest.raises(InputError):
        planner(model).spread(2, JANUARY, typed)


def test_circles_are_refused(model):
    changed = [*model.accounts.items.values(), money(9, "A", month_rule="{10}"), money(10, "B", month_rule="{9} + 1")]
    with pytest.raises(InputError, match="circle"):
        Model(Tree(changed)).check_rules()
    model.check_rules()


# Through the website


def grid(site, version=BUDGET, year=2030, **more):
    params = {"version": version, "year": year} | more
    response = site.get(f"{BASE}/grid", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def year_total(site, account, **more):
    return next(row for row in grid(site, **more)["rows"] if row["id"] == account)["values"][-1]


def type_in(site, account, typed, version=BUDGET, months=YEAR, year=2030, status=204):
    entry = {"account": account, "months": list(months), "typed": typed}
    response = site.post(f"{BASE}/cells", json={"year": year, "version": version, "entries": [entry]})
    assert response.status_code == status, response.text
    return response


@pytest.fixture
def admin(sam, accounts):
    accounts.set_admin(accounts.find_id(SAM), True)
    return sam[0]


def test_needs_a_login(site):
    assert site.get(PLANS).status_code == 401
    for path in ("model", f"grid?year=2030&version={BUDGET}", f"compare?year=2030&left={ACTUAL}&right={BUDGET}"):
        assert site.get(f"{BASE}/{path}").status_code == 401
    assert site.post(f"{BASE}/undo").status_code == 401


def test_grid_and_undo(sam):
    site, _ = sam
    type_in(site, REVENUE, "120k")
    type_in(site, SALARIES, "24000")
    type_in(site, TAX_RATE, "10")
    assert year_total(site, INCOME) == 120_000 - 26_400
    assert year_total(site, MARGIN) == 1
    assert len(grid(site, by="quarter")["columns"]) == 5
    assert site.get(f"{BASE}/model").json()["undo"] == "Payroll tax rate, Budget 2030"
    site.post(f"{BASE}/undo")
    assert year_total(site, INCOME) == 120_000 - 24_000
    for _ in range(2):
        assert site.post(f"{BASE}/undo").status_code == 204
    assert year_total(site, INCOME) == 0
    assert site.post(f"{BASE}/undo").status_code == 400


def test_pasted_cells_are_one_change(sam):
    site, _ = sam
    entries = [
        {"account": PRODUCT, "months": [1], "typed": "$1,000"},
        {"account": SERVICE, "months": [1], "typed": "(200)"},
        {"account": REVENUE, "months": [1], "typed": "+100%"},
    ]
    assert site.post(f"{BASE}/cells", json={"year": 2030, "version": BUDGET, "entries": entries}).status_code == 204
    assert year_total(site, REVENUE) == 1600
    entries[1]["typed"] = "oops"
    assert site.post(f"{BASE}/cells", json={"year": 2030, "version": BUDGET, "entries": entries}).status_code == 400
    assert year_total(site, REVENUE) == 1600
    site.post(f"{BASE}/undo")
    assert year_total(site, REVENUE) == 0


def test_undo_leaves_later_changes_alone(sam, pool):
    site, _ = sam
    type_in(site, PRODUCT, "100", months=(1, 2))
    with pool.connection() as db:
        db.execute("UPDATE plan_cells SET value = 7 WHERE month = 2")
    site.post(f"{BASE}/undo")
    assert year_total(site, PRODUCT) == 7


def test_forecast_uses_actuals_for_closed_months(admin):
    type_in(admin, PRODUCT, "300", version=ACTUAL, months=(1, 2, 3))
    type_in(admin, TAXES, "30", version=ACTUAL, months=(1, 2, 3))
    type_in(admin, PRODUCT, "1200", version=FORECAST)
    assert admin.post(f"{BASE}/closed-months", json={"year": 2030, "months": 3}).status_code == 204
    assert year_total(admin, PRODUCT, version=FORECAST) == 300 + 900
    assert year_total(admin, TAXES, version=FORECAST) == 30
    assert "closed" in type_in(admin, PRODUCT, "5", version=FORECAST, months=(2,), status=400).json()["detail"]
    type_in(admin, PRODUCT, "2100", version=FORECAST)
    assert year_total(admin, PRODUCT, version=FORECAST) == 2100
    assert year_total(admin, PRODUCT, version=ACTUAL) == 300


def test_scenarios(sam):
    site, _ = sam
    type_in(site, PRODUCT, "1200")
    scenario = site.post(f"{BASE}/scenarios", json={"name": "Good year", "base": BUDGET}).json()["id"]
    type_in(site, REVENUE, "+10%", version=scenario)
    result = grid(site, scenario)
    row = next(row for row in result["rows"] if row["id"] == PRODUCT)
    assert (row["values"][-1], all(row["changed"]), result["reference"]) == (1320, True, "Budget")
    assert (result["headlines"][0]["value"], result["headlines"][0]["reference"]) == (1320, 1200)
    # The budget doesn't change, and changes to it show up in cells the scenario left alone.
    assert year_total(site, REVENUE) == 1200
    type_in(site, SERVICE, "50")
    assert year_total(site, REVENUE, version=scenario) == 1370
    # Emptying a cell brings the budget's number back.
    type_in(site, PRODUCT, "", version=scenario, months=(1,))
    assert year_total(site, PRODUCT, version=scenario) == 1310
    assert site.post(f"{BASE}/scenarios/{scenario}/apply").status_code == 204
    assert year_total(site, PRODUCT) == 1310
    site.post(f"{BASE}/undo")
    assert (year_total(site, PRODUCT), year_total(site, PRODUCT, version=scenario)) == (1200, 1310)
    assert site.post(f"{BASE}/scenarios", json={"name": "good YEAR", "base": BUDGET}).status_code == 400
    assert site.post(f"{BASE}/scenarios", json={"name": "Nested", "base": scenario}).status_code == 400
    assert site.post(f"{BASE}/scenarios/{BUDGET}/delete").status_code == 400
    assert site.post(f"{BASE}/scenarios/{scenario}/delete").status_code == 204


def test_fill(admin):
    type_in(admin, PRODUCT, "1200", version=ACTUAL)
    type_in(admin, SALARIES, "600", version=ACTUAL)
    type_in(admin, TAXES, "60", version=ACTUAL)
    form = {"year": 2031, "version": BUDGET, "account": None, "source": "version"}
    form |= {"source_version": ACTUAL, "source_year": 2030, "percent": "5"}
    assert admin.post(f"{BASE}/fill", json=form).status_code == 204
    # Growth applies to amounts. The tax rate comes from the actual taxes and salaries.
    assert year_total(admin, PRODUCT, year=2031) == 1260
    assert year_total(admin, TAX_RATE, year=2031) == 0.1
    assert year_total(admin, TAXES, year=2031) == 63
    assert "no average" in admin.post(f"{BASE}/fill", json=form | {"source": "average"}).json()["detail"]
    admin.post(f"{BASE}/closed-months", json={"year": 2030, "months": 6})
    average = form | {"source": "average", "account": REVENUE, "version": FORECAST, "percent": ""}
    assert admin.post(f"{BASE}/fill", json=average).status_code == 204
    assert year_total(admin, INCOME, year=2031, version=FORECAST) == 1200
    assert admin.post(f"{BASE}/fill", json=form | {"version": ACTUAL}).status_code == 400
    assert admin.post(f"{BASE}/fill", json=form | {"source": "nothing"}).status_code == 204
    assert year_total(admin, PRODUCT, year=2031) == 0


def test_compare(admin):
    type_in(admin, PRODUCT, "1200")
    type_in(admin, PRODUCT, "250", version=ACTUAL, months=(1, 2))
    admin.post(f"{BASE}/closed-months", json={"year": 2030, "months": 2})
    params = {"year": 2030, "left": ACTUAL, "right": BUDGET, "last": 2}
    rows = {row["id"]: row for row in admin.get(f"{BASE}/compare", params=params).json()}
    assert rows[REVENUE]["values"] == [250, 200]
    assert rows[REVENUE]["monthly"][0] == [125, 125] + [None] * 10
    assert [rows[a]["good"] for a in (INCOME, REVENUE, 7, SALARIES, MARGIN, TAX_RATE)] == [1, 1, -1, -1, 1, 0]


ACCOUNT = {"name": "Podcast", "parent_id": 10, "weight": 1, "format": "money", "month_rule": "", "total_rule": "", "headline": False}


def find(site, name, kind="accounts"):
    return next((item for item in site.get(f"{BASE}/model").json()[kind] if item["name"] == name), None)


def test_only_admins_set_up(sam):
    assert sam[0].post(PLANS, json={"name": "Mine", "template": "blank"}).status_code == 403
    for path in ("rename", "delete", "accounts", "accounts/12", "accounts/12/delete", "clear", "closed-months"):
        assert sam[0].post(f"{BASE}/{path}", json=ACCOUNT | {"year": 2030, "months": 1}).status_code == 403


def test_set_up_accounts(admin):
    type_in(admin, ADVERTISING, "120")
    path = f"{BASE}/accounts"
    assert admin.post(path, json=ACCOUNT | {"parent_id": ADVERTISING}).status_code == 204
    podcast = find(admin, "Podcast")["id"]
    assert year_total(admin, podcast) == 120  # The numbers moved to the new line.
    refused = [
        (path, ACCOUNT, "already"),
        (path, ACCOUNT | {"name": "X", "parent_id": TAXES}, "formula"),
        (path, ACCOUNT | {"name": "X", "month_rule": "[Nope]"}, "no account"),
        (path, ACCOUNT | {"name": "X", "format": "percent"}, "part of a total"),
        (path, ACCOUNT | {"name": "[X]"}, "name"),
        (f"{path}/{SALARIES}", ACCOUNT | {"name": "Salaries", "month_rule": "[Payroll taxes] * 2"}, "circle"),
        (f"{path}/{PEOPLE}", ACCOUNT | {"name": "People", "parent_id": SALARIES}, "itself"),
        (f"{path}/{SALARIES}/delete", {}, "uses Salaries"),
        (f"{path}/{PEOPLE}/delete", {}, "below it"),
    ]
    for address, form, reason in refused:
        response = admin.post(address, json=form)
        assert (response.status_code, reason in response.json()["detail"]) == (400, True), response.text
    assert admin.post(f"{path}/{podcast}", json=ACCOUNT | {"month_rule": "[salaries] * 0.5"}).status_code == 204
    assert find(admin, "Podcast")["month_rule"] == "[Salaries] * 0.5"
    assert admin.post(f"{path}/{podcast}/delete").status_code == 204
    assert year_total(admin, EXPENSES) == 0


def test_example_numbers(admin):
    def add(version=BUDGET, status=204):
        response = admin.post(f"{BASE}/example", json={"year": 2030, "version": version})
        assert response.status_code == status, response.text

    assert admin.get(f"{BASE}/model").json()["is_empty"] is True
    add()
    for version in (ACTUAL, BUDGET, FORECAST):
        assert 0 < year_total(admin, INCOME, version=version) < year_total(admin, REVENUE, version=version)
        assert grid(admin, version)["is_empty"] is False
        add(version, status=400)
    assert year_total(admin, TAX_RATE) == 0.0765
    assert admin.post(f"{BASE}/clear").status_code == 204
    assert admin.get(f"{BASE}/model").json()["is_empty"] is True
    add()
    assert year_total(admin, REVENUE) > 0


@pytest.mark.parametrize("version", [BUDGET, FORECAST])
def test_example_numbers_come_back_for_a_cleared_version(admin, version):
    admin.post(f"{BASE}/example", json={"year": 2030, "version": BUDGET})
    before = {v: year_total(admin, INCOME, version=v) for v in (ACTUAL, BUDGET, FORECAST)}
    fill = {"year": 2030, "version": version, "account": None, "source_version": ACTUAL, "source_year": 2030}
    fill |= {"percent": "0", "source": "nothing"}
    for how in (("example", {"year": 2030, "version": version}), ("fill", fill | {"source": "example"})):
        assert admin.post(f"{BASE}/fill", json=fill).status_code == 204
        assert grid(admin, version)["is_empty"] is True
        assert year_total(admin, INCOME, version=version) != before[version]
        assert admin.post(f"{BASE}/{how[0]}", json=how[1]).status_code == 204
        assert {v: year_total(admin, INCOME, version=v) for v in before} == before


def test_example_actuals_follow_the_closed_months(admin):
    type_in(admin, PRODUCT, "5")
    admin.post(f"{BASE}/closed-months", json={"year": 2030, "months": 2})
    assert admin.post(f"{BASE}/example", json={"year": 2030, "version": ACTUAL}).status_code == 204
    revenue = next(row for row in grid(admin, ACTUAL)["rows"] if row["id"] == REVENUE)["values"]
    assert [value > 0 for value in revenue[:12]] == [True] * 2 + [False] * 10


# Cash flow


def cash(site, base=BASE, kind="budget", year=2030):
    version = next(v["id"] for v in load(site, base)["versions"] if v["kind"] == kind)
    params = {"year": year, "version": version, "statement": "cash"}
    return {row["name"]: row for row in site.get(f"{base}/grid", params=params).json()["rows"]}


def account_id(site, name, base=BASE):
    return next(account["id"] for account in load(site, base)["accounts"] if account["name"] == name)


def test_cash_flow(admin):
    start = account_id(admin, "Cash at the start")
    type_in(admin, PRODUCT, "1200")
    type_in(admin, start, "5000", months=(1,))
    type_in(admin, account_id(admin, "Equipment bought"), "600", months=(2,))
    rows = cash(admin)
    assert rows["Cash from operating income"]["values"] == [100] * 12 + [1200]
    assert rows["Change in cash"]["values"][:3] == [100, -500, 100]
    assert rows["Cash at the start"]["values"][:4] == [5000, 5100, 4600, 4700]
    assert rows["Cash at the end"]["values"][:3] == [5100, 4600, 4700]
    # The year starts with January's amount and ends with December's.
    assert (rows["Cash at the start"]["values"][-1], rows["Cash at the end"]["values"][-1]) == (5000, 5600)
    assert rows["Cash at the start"]["locked"] == [""] + ["carried"] * 11 + [""]
    assert "carries over" in type_in(admin, start, "5", months=(2,), status=400).json()["detail"]
    assert "Change in cash" not in {row["name"] for row in grid(admin)["rows"]}
    params = {"year": 2030, "version": BUDGET, "statement": "cash", "by": "quarter"}
    quarters = {row["name"]: row["values"] for row in admin.get(f"{BASE}/grid", params=params).json()["rows"]}
    assert quarters["Cash at the start"] == [5000, 4700, 5000, 5300, 5000]
    assert quarters["Cash at the end"] == [4700, 5000, 5300, 5600, 5600]


def test_cash_flow_follows_actuals(admin):
    """The link to the income statement works for actuals, although other monthly formulas don't."""
    type_in(admin, PRODUCT, "300", version=ACTUAL, months=(1, 2, 3))
    type_in(admin, account_id(admin, "Cash at the start"), "1000", version=ACTUAL, months=(1,))
    admin.post(f"{BASE}/closed-months", json={"year": 2030, "months": 3})
    type_in(admin, PRODUCT, "900", version=FORECAST, months=(4,))
    assert cash(admin, kind="actual")["Cash at the end"]["values"][2] == 1300
    forecast = cash(admin, kind="forecast")["Cash at the end"]["values"]
    assert (forecast[2], forecast[3], forecast[-1]) == (1300, 2200, 2200)
    params = {"year": 2030, "left": ACTUAL, "right": FORECAST, "last": 3, "statement": "cash"}
    rows = {row["name"]: row for row in admin.get(f"{BASE}/compare", params=params).json()}
    assert rows["Cash at the end"]["values"] == [1300, 1300]
    # There are no actuals after March, so the balance doesn't run on.
    assert rows["Cash at the end"]["monthly"][0] == [1100, 1200, 1300] + [None] * 9


def test_a_new_year_starts_with_last_years_cash(admin):
    type_in(admin, account_id(admin, "Cash at the start"), "1000", months=(1,))
    type_in(admin, PRODUCT, "1200")
    form = {"year": 2031, "version": BUDGET, "account": None, "source": "version", "source_version": BUDGET}
    form |= {"source_year": 2030, "percent": "10", "statement": None}
    assert admin.post(f"{BASE}/fill", json=form).status_code == 204
    assert cash(admin, year=2031)["Cash at the start"]["values"][0] == 2200
    assert cash(admin, year=2031)["Cash at the end"]["values"][-1] == 2200 + 1320


def test_example_numbers_for_cash_alone(admin):
    type_in(admin, PRODUCT, "1200")
    form = {"year": 2030, "version": BUDGET, "statement": "cash"}
    assert admin.post(f"{BASE}/example", json=form).status_code == 204
    assert cash(admin)["Cash at the start"]["values"][0] == 180_000
    assert year_total(admin, REVENUE) == 1200
    assert admin.post(f"{BASE}/example", json=form).status_code == 400


def test_setting_up_a_balance(admin):
    start, end = account_id(admin, "Cash at the start"), account_id(admin, "Cash at the end")
    account = find(admin, "Cash at the start")
    for change in ({"carries_from": start}, {"carries_from": 9999}, {"month_rule": "1"}, {"parent_id": REVENUE}):
        assert admin.post(f"{BASE}/accounts/{start}", json=account | change).status_code == 400
    assert admin.post(f"{BASE}/accounts/{start}", json=account).status_code == 204
    below = ACCOUNT | {"parent_id": start}
    assert "carries over" in admin.post(f"{BASE}/accounts", json=below).json()["detail"]
    assert admin.post(f"{BASE}/accounts/{end}/delete").status_code == 400


# Files

MONTHLY = "Jan,Feb,Mar,Apr,May,Jun,Jul,Aug,Sep,Oct,Nov,Dec"


def read_file(site, content, base=BASE, status=200):
    response = site.post(f"{base}/import/read", content=content if isinstance(content, bytes) else content.encode())
    assert response.status_code == status, response.text
    return response.json()


def import_file(site, content, version=BUDGET, base=BASE, year=2030, check=False, status=200, **changed):
    sheets = read_file(site, content, base)
    choices = {
        f"{s}.{r}": row["choice"]
        for s, sheet in enumerate(sheets)
        for r, row in enumerate(sheet["rows"])
        if not row["account"]
    }
    choices |= {key.replace("_", ".").lstrip("."): value for key, value in changed.items()}
    form = {"version": version, "year": year, "check": check, "sheets": sheets, "choices": choices}
    response = site.post(f"{base}/import", json=form)
    assert response.status_code == status, response.text
    return response.json()


@pytest.mark.parametrize(
    ("header", "year", "months"),
    [
        ("Jan", None, (1,)),
        ("September", None, (9,)),
        ("Sept 2026", 2026, (9,)),
        ("Mar-26", 2026, (3,)),
        ("May '27", 2027, (5,)),
        ("2026 Feb", 2026, (2,)),
        ("2026-02", 2026, (2,)),
        ("02/2026", 2026, (2,)),
        ("1/31/2026", 2026, (1,)),
        (date(2026, 4, 30), 2026, (4,)),
        ("Q2", None, (4, 5, 6)),
        ("Q4 2026", 2026, (10, 11, 12)),
        ("2026 Q1", 2026, (1, 2, 3)),
        ("FY 2026", 2026, YEAR),
        (2026.0, 2026, YEAR),
        ("Total", None, YEAR),
    ],
)
def test_headers(header, year, months):
    assert files.read_period(header) == files.Period(year, months)


@pytest.mark.parametrize("header", ["", None, "Notes", "Ma", "13/2026", "Budget", 7, "Q5", "Market", "YTD"])
def test_other_headers(header):
    assert files.read_period(header) is None


def test_numbers_in_files():
    texts = ["$1,200.50", "(500)", "-", "7.65%", " 3 ", "−4", "", None, 0.1, "$(20)"]
    numbers = ["1200.5", "-500", "0", "0.0765", "3", "-4", None, None, "0.1", "-20"]
    assert [value and str(float(value)).removesuffix(".0") for value in map(files.read_number, texts)] == numbers
    for bad in ("n/a", "1.2.3", "NaN", "Infinity"):
        with pytest.raises(ValueError):
            files.read_number(bad)


@pytest.mark.parametrize("format", ["xlsx", "csv"])
@pytest.mark.parametrize("version", [ACTUAL, BUDGET, FORECAST])
def test_export_and_import_come_back_the_same(admin, version, format):
    admin.post(f"{BASE}/example", json={"year": 2030, "version": BUDGET})

    def everything():
        params = {"year": 2030, "version": version}
        return [admin.get(f"{BASE}/grid", params=params | {"statement": s}).json()["rows"] for s in ("income", "cash")]

    exported = [
        admin.get(f"{BASE}/export", params={"year": 2030, "version": version, "format": format, "statement": statement})
        for statement in ("income", "cash")
    ]
    assert exported[0].headers["content-disposition"].startswith('attachment; filename="Company plan ')
    before = everything()
    assert admin.post(f"{BASE}/clear").status_code == 204
    if version == FORECAST:  # Its closed months are the actuals.
        admin.post(f"{BASE}/closed-months", json={"year": 2030, "months": 0})
    # An Excel file has both statements.
    reports = [import_file(admin, file.content, version) for file in (exported[:1] if format == "xlsx" else exported)]
    assert not any(report["skipped"] or report["added"] or report["repeated"] for report in reports)
    if version != FORECAST:  # There, actual payroll taxes aren't exactly what the formula gives.
        assert not any(report["differences"] for report in reports[-1:])
        assert [[row["values"] for row in rows] for rows in everything()] == [[row["values"] for row in rows] for rows in before]


def test_export_is_safe_to_open(admin):
    for name in ("=1+1", "+Ads"):
        assert admin.post(f"{BASE}/accounts", json=ACCOUNT | {"name": name}).status_code == 204
    params = {"year": 2030, "version": BUDGET}
    book = load_workbook(io.BytesIO(admin.get(f"{BASE}/export", params=params).content))
    assert book.sheetnames == ["Income statement", "Cash flow"]
    cell = next(cell for (cell,) in book["Income statement"].iter_rows(max_col=1) if cell.value == "=1+1")
    assert cell.data_type != "f"
    text = admin.get(f"{BASE}/export", params=params | {"format": "csv"}).content
    assert b"  '=1+1," in text
    names = [row for row in read_file(admin, text)[0]["rows"] if row["name"] in ("=1+1", "+Ads")]
    assert len(names) == 2 and all(row["account"] for row in names)


STATEMENT = f"""My shop,,
Account,{MONTHLY},Total,Notes
Revenue,,,
Product sales,{"100," * 12}1200,fine
Gift cards,{"10," * 12}120,
Total revenue,{"110," * 12}1320,
Operating expenses,,,
Salaries,{"(50)," * 12}(600),
Office,{"(5)," * 12}(60),
Total operating expenses,{"(60)," * 12}(720),
Net income,{"50," * 12}600,
"""


def test_import_a_statement(admin):
    sheet = read_file(admin, STATEMENT)[0]
    assert len(sheet["columns"]) == 12 and sheet["ignored"] == ["Notes"]
    choices = {row["name"]: row["choice"] for row in sheet["rows"]}
    assert choices["Gift cards"] == f"add:{REVENUE}"
    assert choices["Office"] == f"add:{EXPENSES}"
    assert choices["Net income"] == "skip"
    # Checking says what would happen and changes nothing.
    checked = import_file(admin, STATEMENT, check=True)
    assert find(admin, "Gift cards") is None and load(admin, BASE)["is_empty"] is True
    report = import_file(admin, STATEMENT)
    assert report == checked
    assert (report["added"], report["skipped"]) == (["Gift cards", "Office"], ["Net income"])
    assert (report["lines"], report["cells"], report["turned"], report["years"]) == (4, 48, True, [2030])
    # Costs are positive here. The file's total is 5 more than its lines, which is pointed out.
    assert year_total(admin, REVENUE) == 1320
    assert year_total(admin, EXPENSES) == 660
    assert {(d["name"], d["file"], d["plan"]) for d in report["differences"]} == {("Operating expenses", 60, 55)}
    assert load(admin, BASE)["undo"] == "Imported into Budget"
    admin.post(f"{BASE}/undo")
    assert year_total(admin, INCOME) == 0


def test_import_builds_a_setup_in_an_empty_plan(admin):
    base = new_plan(admin, "Bakery", template="blank")
    file = "Account,2030\nIncome,\n  Bread,1200\n  Cakes,600\nCosts,\n  Kitchen,\n    Flour,240\n    Gas,120\n  Rent,480\nProfit,960\n"
    budget = next(v["id"] for v in load(admin, base)["versions"] if v["kind"] == "budget")
    report = import_file(admin, file, budget, base)
    assert report["added"] == ["Bread", "Cakes", "Kitchen", "Flour", "Gas", "Rent"]
    numbers = shown(admin, base)
    assert (numbers["Income"], numbers["Kitchen"], numbers["Costs"], numbers["Result"]) == (1800, 360, 840, 960)


def test_import_years_quarters_and_totals(admin):
    file = "x;2029;Q1 2030;Q2 2030\nProduct sales;1.200;300;600\nPeople;1200;;\nPayroll tax rate;7,65;10%;8\n"
    file = file.replace("1.200", "1200").replace("7,65", "7.65")
    report = import_file(admin, file)
    assert report["years"] == [2029, 2030]
    sales = [grid(admin, year=y)["rows"][3]["values"] for y in (2029, 2030)]
    assert (sales[0][:2], sales[1][:7]) == ([100, 100], [100, 100, 100, 200, 200, 200, 0])
    # A total without its lines is shared out over them.
    assert year_total(admin, PEOPLE, year=2029) == 1200
    assert year_total(admin, TAX_RATE, year=2029) == pytest.approx(0.0765, abs=0.0001)
    # Every year is one change.
    admin.post(f"{BASE}/undo")
    assert load(admin, BASE)["is_empty"] is True


def test_import_says_what_it_left_out(admin):
    type_in(admin, PRODUCT, "300", version=ACTUAL, months=(1, 2, 3))
    admin.post(f"{BASE}/closed-months", json={"year": 2030, "months": 3})
    file = f"x,{MONTHLY}\nProduct sales,{'5,' * 12}\nPayroll taxes,{'9,' * 12}\nProduct Sales,{'7,' * 12}\n"
    report = import_file(admin, file, FORECAST)
    assert (report["closed"], report["repeated"], report["cells"]) == (6, ["Product Sales"], 9)
    assert {d["name"] for d in report["differences"]} == {"Payroll taxes"}
    assert year_total(admin, PRODUCT, version=FORECAST) == 300 + 45
    sheet = read_file(admin, "x,Jan,Jan,Feb\nRent,abc,2,3\n")[0]
    assert (len(sheet["columns"]), sheet["ignored"]) == (2, ["Jan (the second one)"])
    assert sheet["unreadable"] == ["Rent, Jan (row 2)"]


def test_several_lines_can_go_into_one_account(admin):
    file = "x,Jan\nAds online,10\nAds on paper,5\n"
    changed = {"_0_0": f"use:{ADVERTISING}", "_0_1": f"use:{ADVERTISING}"}
    assert import_file(admin, file, **changed)["added"] == []
    assert year_total(admin, ADVERTISING) == 15


def test_only_admins_add_accounts_by_importing(sam):
    site, _ = sam
    assert import_file(site, STATEMENT)["added"] == []
    assert year_total(site, PRODUCT) == 1200
    response = import_file(site, STATEMENT, status=400, _0_2=f"add:{REVENUE}")
    assert "admins" in response["detail"]


def test_import_refuses(admin):
    refused = [
        ("", "header"),
        ("Rent,5\n", "header"),
        ("x,Jan\nRent,\n", "no numbers"),
        (b"PK\x03\x04 nonsense", "can't be read"),
        (b"\xd0\xcf\x11\xe0", "older"),
        (b"\x00\x01\x02", "isn't"),
        (b"a" * 5_000_001, "larger"),
    ]
    for content, reason in refused:
        assert reason in read_file(admin, content, status=400)["detail"]
    file = "x,Jan\nAds,5\nOther,1\n"
    for choice in ("use:9999", "add:9999", "row:5", "nope", f"add:{TAXES}", "use:x"):
        import_file(admin, file, status=400, _0_1=choice)
    other = new_plan(admin, "Second", template="blank")
    import_file(admin, file, status=400, _0_0=f"add:{account_id(admin, 'Costs', other)}")
    assert "Nothing" in import_file(admin, "x,Jan\nNet income,5\n", status=400)["detail"]
    assert load(admin, BASE)["is_empty"] is True


# Several plans


def new_plan(site, name, **form):
    response = site.post(PLANS, json={"name": name} | form)
    assert response.status_code == 200, response.text
    return f"{PLANS}/{response.json()['id']}"


def load(site, base):
    return site.get(f"{base}/model").json()


def shown(site, base, kind="budget", year=2030):
    """Every line's total for the year, by name."""
    version = next(v["id"] for v in load(site, base)["versions"] if v["kind"] == kind)
    rows = site.get(f"{base}/grid", params={"year": year, "version": version}).json()["rows"]
    return {row["name"]: row["values"][-1] for row in rows}


@pytest.mark.parametrize("key", TEMPLATES)
def test_every_template_works(admin, key):
    base = new_plan(admin, "Another", template=key)
    lines = {line.name: line for line, *_ in TEMPLATES[key].flat()}
    assert [account["name"] for account in load(admin, base)["accounts"]] == list(lines)
    # Saving an account unchanged goes through every check on the setup.
    for account in load(admin, base)["accounts"]:
        response = admin.post(f"{base}/accounts/{account['id']}", json=account)
        assert response.status_code == 204, response.text
    assert admin.post(f"{base}/example", json={"year": 2030, "version": 0}).status_code == 204
    for kind in ("actual", "budget", "forecast"):
        numbers = shown(admin, base, kind)
        assert not [name for name, value in numbers.items() if not value]
        result = numbers[next(iter(lines))]
        assert 0 < result < next(numbers[name] for name in ("Revenue", "Income") if name in numbers)
    for name, line in lines.items():
        if line.total and not line.month:
            assert shown(admin, base)[name] == pytest.approx(line.amount, rel=0.001)


def test_the_first_plan_is_the_company_template(admin):
    """The first plan is set up in SQL, and the template has to stay the same."""

    def setup(base):
        kept = ("name", "depth", "weight", "format", "month_rule", "total_rule", "headline", "statement")
        return [{key: account[key] for key in kept} for account in load(admin, base)["accounts"]]

    assert setup(BASE) == setup(new_plan(admin, "Twin", template="company"))


def test_plans_are_apart(admin):
    type_in(admin, PRODUCT, "1200")
    admin.post(f"{BASE}/closed-months", json={"year": 2030, "months": 3})
    other = new_plan(admin, "Second", template="company")
    model = load(admin, other)
    assert (model["is_empty"], model["undo"], len(model["versions"])) == (True, None, 3)
    assert not any(year["closed_months"] for year in model["years"])
    budget = next(v["id"] for v in model["versions"] if v["kind"] == "budget")
    product = next(a["id"] for a in model["accounts"] if a["name"] == "Product sales")

    # Neither plan can be used to reach the other's versions or accounts.
    entry = {"account": PRODUCT, "months": [1], "typed": "5"}
    calls = [
        ("cells", {"year": 2030, "version": BUDGET, "entries": [entry]}),
        ("cells", {"year": 2030, "version": budget, "entries": [entry]}),
        ("scenarios", {"name": "X", "base": BUDGET}),
        (f"accounts/{PRODUCT}", ACCOUNT),
        (f"accounts/{PRODUCT}/delete", {}),
        ("accounts", ACCOUNT | {"parent_id": EXPENSES}),
        ("undo", {}),
    ]
    for path, form in calls:
        assert admin.post(f"{other}/{path}", json=form).status_code == 400, path
    assert admin.get(f"{other}/grid", params={"year": 2030, "version": BUDGET}).status_code == 400

    own = {"year": 2030, "version": budget, "entries": [entry | {"account": product}]}
    assert admin.post(f"{other}/cells", json=own).status_code == 204
    assert admin.post(f"{other}/scenarios", json={"name": "Budget 2", "base": budget}).status_code == 200
    assert admin.post(f"{BASE}/scenarios", json={"name": "Budget 2", "base": BUDGET}).status_code == 200
    assert (shown(admin, other)["Revenue"], shown(admin, BASE)["Revenue"]) == (5, 1200)
    assert admin.post(f"{other}/clear").status_code == 204
    assert (load(admin, other)["is_empty"], shown(admin, BASE)["Revenue"]) == (True, 1200)
    assert next(y for y in load(admin, BASE)["years"] if y["year"] == 2030)["closed_months"] == 3
    # Undo takes back changes to the plan it is used in.
    assert admin.post(f"{BASE}/undo").status_code == 204
    assert shown(admin, BASE)["Revenue"] == 0
    assert admin.post(f"{other}/undo").status_code == 204
    assert shown(admin, other)["Revenue"] == 5


def test_a_plan_can_copy_the_setup_of_another(admin):
    first = new_plan(admin, "Shop", template="store")
    orders = next(a for a in load(admin, first)["accounts"] if a["name"] == "Orders")
    assert admin.post(f"{first}/accounts/{orders['id']}", json=orders | {"name": "Baskets"}).status_code == 204
    form = ACCOUNT | {"parent_id": None, "month_rule": "[Baskets] * 2"}
    assert admin.post(f"{first}/accounts", json=form).status_code == 204
    admin.post(f"{first}/example", json={"year": 2030, "version": 0})

    second = new_plan(admin, "Shop 2", copy_of=int(first.rsplit("/", 1)[1]))
    accounts = [load(admin, base)["accounts"] for base in (first, second)]
    same = ("name", "depth", "weight", "format", "month_rule", "total_rule", "headline", "statement")
    assert [[a[key] for key in same] for a in accounts[0]] == [[a[key] for key in same] for a in accounts[1]]
    assert not {a["id"] for a in accounts[0]} & {a["id"] for a in accounts[1]}
    assert load(admin, second)["is_empty"] is True
    # The copy stays as it is when the first one changes, and its example numbers fit it.
    assert admin.post(f"{first}/delete").status_code == 204
    assert admin.post(f"{second}/example", json={"year": 2030, "version": 0}).status_code == 204
    assert shown(admin, second)["Average order"] is None  # Without orders, because that line was renamed.
    assert shown(admin, second)["Advertising"] > 0


def test_naming_and_deleting_plans(admin):
    assert "only plan" in admin.post(f"{BASE}/delete").json()["detail"]
    other = new_plan(admin, "  Side   business ", template="blank")
    listed = admin.get(PLANS).json()
    assert [plan["name"] for plan in listed["plans"]] == ["Company plan", "Side business"]
    assert [template["key"] for template in listed["templates"]] == list(TEMPLATES)
    refused = [
        (PLANS, {"name": "side BUSINESS", "template": "blank"}, "already"),
        (PLANS, {"name": " ", "template": "blank"}, "name"),
        (PLANS, {"name": "X", "template": "nope"}, "template"),
        (PLANS, {"name": "X"}, "Choose"),
        (PLANS, {"name": "X", "copy_of": 9999}, "exist"),
        (f"{other}/rename", {"name": "Company plan"}, "already"),
    ]
    for path, form, reason in refused:
        response = admin.post(path, json=form)
        assert (response.status_code, reason in response.json()["detail"]) == (400, True), response.text
    assert admin.post(f"{other}/rename", json={"name": "Bakery"}).status_code == 204
    admin.post(f"{other}/example", json={"year": 2030, "version": 0})
    admin.post(f"{BASE}/example", json={"year": 2030, "version": 0})
    before = shown(admin, BASE)
    assert admin.post(f"{other}/delete").status_code == 204
    assert [plan["name"] for plan in admin.get(PLANS).json()["plans"]] == ["Company plan"]
    assert admin.get(f"{other}/model").status_code == 400
    assert shown(admin, BASE) == before


# Actuals from Accounting


@pytest.fixture
def books(admin, pool):
    """An admin with a few entries in the ledger for the last weeks of 2030 and the start of 2031."""
    with pool.connection() as db:
        db.execute("TRUNCATE ledger_transactions, ledger_parties, ledger_reconciliations CASCADE")
    books = Books(admin)
    customer = {"party": books.party("customer", "Test customer")}
    entries = (
        ("2030-12-30", ("1000", 50_000), ("3000", -50_000)),
        ("2031-01-05", ("1000", 20_000), ("2700", -20_000)),
        ("2031-01-10", ("1100", 9_000, customer), ("4100", -9_000)),
        ("2031-01-20", ("6000", 3_000), ("6050", 300), ("2300", -300), ("1000", -3_000)),
        ("2031-01-31", ("2700", 500), ("8000", 100), ("1000", -600)),
        ("2031-02-03", ("6800", 750), ("1000", -750)),
        ("2031-02-28", ("1000", 9_000), ("1100", -9_000, customer)),
    )
    for day, *lines in entries:
        books.post("entries/journal", books.journal(day, *lines))
    yield books
    with pool.connection() as db:
        db.execute("TRUNCATE ledger_transactions CASCADE")


def from_accounting(site, status=200, base=BASE, **changed):
    form = {"year": 2031, "first": 1, "last": 2, "check": False, "choices": {}} | changed
    response = site.post(f"{base}/accounting", json=form)
    assert response.status_code == status, response.text
    return response.json()


def ledger_choices(site, first=1, last=2, base=BASE):
    data = site.get(f"{base}/accounting", params={"year": 2031, "first": first, "last": last}).json()
    return {account["label"][:4]: account for account in data["accounts"]}


def actuals(site, statement="income"):
    rows = grid(site, ACTUAL, 2031, statement=statement)["rows"]
    return {row["name"]: row["values"][:2] for row in rows if any(row["values"][:2])}


def test_actuals_from_accounting(books, admin):
    choices = ledger_choices(admin)
    assert "1000" not in choices and choices["2700"]["amount"] == 19_500 and choices["6000"]["amount"] == 3_000
    # Nothing is saved by looking.
    report = from_accounting(admin, check=True)
    assert report["added"] == ["Insurance"] and report["skipped"] == [] and not actuals(admin)
    assert from_accounting(admin) == report
    assert [(c["books"], c["plan"]) for c in report["checks"]] == [(4_950, 4_950), (74_650, 74_650)]

    income, cash = actuals(admin), actuals(admin, "cash")
    assert income["Service revenue"] == [9_000, 0] and income["Payroll taxes"] == [300, 0]
    assert income["Insurance"] == [0, 750] and income["Operating income"] == [5_700, -750]
    assert cash["Loans received"] == [20_000, 0] and cash["Loans paid back"] == [500, 0]
    assert cash["Increase in unpaid customer invoices"] == [9_000, -9_000] and cash["Interest paid"] == [100, 0]
    assert cash["Cash at the start"] == [50_000, 66_400] and cash["Cash at the end"] == [66_400, 74_650]

    # Again changes nothing, and the new line is remembered.
    assert ledger_choices(admin)["6800"]["is_saved"]
    again = from_accounting(admin)
    assert again["cells"] == 0 and again["added"] == []
    assert admin.post(f"{BASE}/undo").status_code == 204
    assert not actuals(admin)


def test_only_the_chosen_months_change(books, admin):
    type_in(admin, SERVICE, "77", ACTUAL, [1], 2031)
    from_accounting(admin, first=2)
    assert actuals(admin)["Service revenue"] == [77, 0]
    assert actuals(admin)["Insurance"] == [0, 750]
    # The opening cash belongs to January, so it isn't touched.
    assert actuals(admin, "cash")["Cash at the start"][0] == 0


def test_changing_where_an_account_goes_moves_its_amounts(books, admin):
    from_accounting(admin)
    accounts = ledger_choices(admin)
    travel = account_id(admin, "Travel")
    from_accounting(admin, choices={accounts["6800"]["id"]: f"use:{travel}", accounts["8000"]["id"]: "skip"})
    income = actuals(admin)
    assert income["Travel"] == [0, 750] and "Insurance" not in income
    assert "Interest paid" not in actuals(admin, "cash")
    assert ledger_choices(admin)["8000"]["choice"] == "skip"
    report = from_accounting(admin)
    assert report["skipped"] == ["8000 Interest expense"]
    assert report["checks"][1]["plan"] - report["checks"][1]["books"] == 100
    # A copy of the plan starts with the same choices.
    copy = admin.post(PLANS, json={"name": "Copy", "copy_of": 1}).json()["id"]
    copied = ledger_choices(admin, base=f"{PLANS}/{copy}")
    assert copied["8000"]["choice"] == "skip" and copied["6800"]["is_saved"]
    assert from_accounting(admin, base=f"{PLANS}/{copy}")["cells"] > 0


def test_voided_and_changed_entries_follow(books, admin):
    from_accounting(admin)
    entry = books.post("entries/journal", books.journal("2031-02-10", ("6500", 40), ("1000", -40)))
    assert from_accounting(admin)["cells"] == 1
    books.post(f"transactions/{entry}/void", {"version": 1})
    from_accounting(admin)
    assert "Travel" not in actuals(admin)


def test_choices_that_cannot_be_used(books, admin):
    account = ledger_choices(admin)["6800"]["id"]
    for choice in ("use:1", "use:999999", "use:x", "use:12/13", "add:12", "add:", "row:1", f"use:{MARGIN}"):
        from_accounting(admin, 400, choices={account: choice})
    from_accounting(admin, 400, first=2, last=1)
    assert "no transactions" in from_accounting(admin, 400, year=2029)["detail"]
    assert not actuals(admin)


def test_closing_months_with_actuals(books, admin):
    from_accounting(admin, close=True, check=True)
    closed = {year["year"]: year["closed_months"] for year in load(admin, BASE)["years"]}
    assert closed.get(2031, 0) == 0
    from_accounting(admin, close=True)
    forecast = {row["name"]: row["values"][:2] for row in grid(admin, FORECAST, 2031)["rows"]}
    assert forecast["Operating income"] == [5_700, -750]


def test_others_use_the_admins_choices(books, admin, accounts):
    accounts.set_admin(accounts.find_id(SAM), False)
    account = ledger_choices(admin)["6800"]
    assert account["choice"] == "skip"
    report = from_accounting(admin, choices={account["id"]: f"use:{account_id(admin, 'Travel')}"})
    assert report["skipped"] == ["6800 Insurance"] and "Travel" not in actuals(admin)
    assert not ledger_choices(admin)["6800"]["is_saved"]
    from_accounting(admin, 403, close=True)


@pytest.mark.parametrize("template", ["store", "services", "subscriptions", "household", "blank"])
def test_every_template_can_take_actuals(books, admin, template):
    plan = admin.post(PLANS, json={"name": template, "template": template}).json()["id"]
    report = from_accounting(admin, base=f"{PLANS}/{plan}")
    assert report["skipped"] == []
    result, cash = report["checks"]
    assert cash["books"] == cash["plan"] == 74_650
    # A household's spending has its interest too, which the books have below operating income.
    assert result["plan"] == result["books"] - (100 if template == "household" else 0)


def test_accounting_needs_a_login(site):
    assert site.get(f"{BASE}/accounting?year=2031&first=1&last=2").status_code == 401
    assert site.post(f"{BASE}/accounting", json={}).status_code == 401
