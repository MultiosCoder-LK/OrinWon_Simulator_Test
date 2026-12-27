"""State and local taxes, against the examples that the states publish."""

from datetime import date
from decimal import Decimal as D

import pytest

from orinwon.pages import InputError
from sections.payroll.engine import places
from sections.payroll.engine.places import Month, Person, Wages, built_in, yearly_tax

BASE = "/api/sections/payroll/payroll"


def formula(state, year):
    return built_in("withholding")[state][str(year)]


def per_check(state, year, pay, periods, filing="single", allowances=0, federal=0):
    own = formula(state, year)
    tax, _ = yearly_tax(own, filing, allowances, D(pay) * periods, D(federal))
    return tax / periods


@pytest.mark.parametrize(
    ("state", "year", "pay", "periods", "filing", "allowances", "tax", "within"),
    [
        # California EDD, Method B for 2027, examples A and C to E. Its tables per period are rounded.
        ("ca", 2027, 210, 52, "single", 1, "0", "0"),
        ("ca", 2027, 5500, 12, "joint", 5, "5.97", "0.05"),
        ("ca", 2027, 950, 52, "head", 3, "1.02", "0.05"),
        ("ca", 2027, 2400, 24, "joint", 4, "2.52", "0.005"),
        # Oklahoma's 2027 tables: $1,825 twice a month, married, two allowances.
        ("ok", 2027, 1825, 24, "joint", 2, "36.67", "0.7"),
        # Montana's 2027 guide, examples 1 to 3, and Illinois IL-700-T for 2027 with its tables' midpoint.
        ("mt", 2027, 1375, 24, "single", 0, "33", "1"),
        ("mt", 2027, 3642, 26, "single", 0, "145", "1"),
        ("mt", 2027, 475, 52, "single", 0, "7", "0.5"),
        ("il", 2027, 301, 52, "single", 2, "9.14", "0.02"),
        # New York NYS-50-T-Y (1/26), method II, examples 1 and 3, before Yonkers' share of it.
        ("ny", 2026, 400, 52, "single", 3, "8.01", "0.02"),
        ("ny", 2026, 50000, 12, "single", 3, "3576.63", "0.02"),
    ],
)
def test_published_examples(state, year, pay, periods, filing, allowances, tax, within):
    assert abs(per_check(state, year, pay, periods, filing, allowances) - D(tax)) <= D(within)


def test_oregon_example():
    # Oregon's formulas for 2027, example 1: $25,000 a year with $1,000 of federal tax is $1,780.
    tax, _ = yearly_tax(formula("or", 2027), "single", 0, D(25_000), D(1_000))
    assert round(tax) == 1780


def test_every_formula_grows_with_pay():
    """More pay is never less tax, for every state, year and filing status. A mistyped number shows here."""
    for state, years in built_in("withholding").items():
        for year, own in years.items():
            if "elected" in own:
                continue
            for filing in ("single", "joint", "head"):
                before = D(0)
                for wages in range(2_000, 1_500_000, 6_500):
                    tax, _ = yearly_tax(own, filing, 0, D(wages), D(wages) / 10)
                    assert before - 40 <= tax < D(wages) * D("0.13") + 300, (state, year, filing, wages)
                    before = tax


def test_figures_are_complete_and_sourced():
    law, unemployment = built_in("law"), built_in("unemployment")
    assert len(law) == 52 and len(unemployment) == 51
    for state, about in law.items():
        if about.get("none"):
            continue
        for year in range(2020, 2028):
            own = about["years"][str(year)]
            if own.get("rates"):
                assert own["sources"], (state, year)
                for filing, rows in own["rates"].items():
                    starts = [row[0] for row in rows]
                    assert starts[0] == 0 and starts == sorted(set(starts)), (state, year, filing)
                    assert state == "us" or all(0 <= row[1] < 15 for row in rows)
            else:
                assert own["missing"], (state, year)
        if state != "us":
            assert "2026" in built_in("withholding")[state]
    for state, years in unemployment.items():
        for year in range(2020, 2027):
            assert years[str(year)]["base"] >= 7000 and years[str(year)]["max"] > years[str(year)]["min"], (state, year)
    for group in built_in("programs").values():
        for program in group.values():
            assert program["sources"]
    for place in built_in("local").values():
        assert place["sources"] and set(place["years"]) == {str(year) for year in range(2020, 2028)}


# Paychecks


class Plain(places.Figures):
    """The built-in figures without a database."""

    def __init__(self, day, headcount=100, rates=None):
        self.day, self.headcount, self.changed, self.rates = day, headcount, {}, rates or {}


def pay(state, gross, day=date(2026, 6, 5), before=None, month=None, headcount=100, rates=None, bonus=0, health=0,
        put=0, regular=True, **about):  # fmt: skip
    wages = Wages(D(gross), D(health), D(0), D(put), D(bonus), D(0))
    figures = Plain(day, headcount, rates or {(state.lower(), day.year): D("2.7")})
    lines, warnings = places.work_out(
        figures, Person(state, **about), 26, wages, before or {}, month or Month(), regular
    )  # fmt: skip
    return {(line.part, line.code): line.amount for line in lines}, warnings


def test_california_paycheck():
    lines, warnings = pay("CA", 2000)
    assert lines["tax", "state:ca:sdi"] == 26  # 1.3%
    assert lines["employer_tax", "state:ca:unemployment"] == 54
    assert lines["employer_tax", "state:ca:ett"] == 2
    assert lines["tax", "state:ca:income"] > 0 and not warnings
    # The unemployment wage base of $7,000 is almost used up.
    before = {("employer_tax", "state:ca:unemployment"): (D(6900), D("186.30"))}
    assert pay("CA", 2000, before=before)[0]["employer_tax", "state:ca:unemployment"] == D("2.70")


def test_pennsylvania_and_philadelphia():
    """Pennsylvania taxes what goes into a 401(k), and Philadelphia's rate changes on July 1."""
    home, away = (("pa-philadelphia", True),), (("pa-philadelphia", False),)
    lines, _ = pay("PA", 2000, put=200, places=home)
    assert lines["tax", "state:pa:income"] == D("61.40")
    assert lines["tax", "local:pa-philadelphia"] == D("74.80")
    assert pay("PA", 2000, places=away)[0]["tax", "local:pa-philadelphia"] == D("68.60")
    assert pay("PA", 2000, day=date(2026, 7, 3), places=home)[0]["tax", "local:pa-philadelphia"] == D("74.70")


def test_maryland_and_indiana_counties_share_the_state_base():
    lines, _ = pay("MD", 2000, places=(("md-howard", True),))
    left = D(2000 * 26 - 3400)
    assert lines["tax", "local:md-howard"] == round(left * D("0.032") / 26, 2)
    lines, _ = pay("IN", 2000, allowances=1, places=(("in-marion", True),))
    rate = built_in("local")["in-marion"]["years"]["2026"]["resident"]
    assert lines["tax", "local:in-marion"] == round((D(2000) - D(1000) / 26) * rate / 100, 2)


def test_new_york_city_and_yonkers():
    lines, _ = pay("NY", 2000, places=(("ny-new-york-city", True),))
    # 52,000 less 5,000 is 47,000: 783 + 4.15% of 22,000.
    assert lines["tax", "local:ny-new-york-city"] == round((783 + D(22_000) * D("0.0415")) / 26, 2)
    assert lines["tax", "state:ny:sdi"] == D("1.20")
    assert lines["tax", "state:ny:pfl"] == D("8.64")
    income = lines["tax", "state:ny:income"]
    lives = pay("NY", 2000, places=(("ny-yonkers", True),))[0]["tax", "local:ny-yonkers"]
    assert abs(lives - income * D("0.1675")) < D("0.01")
    assert pay("NY", 2000, places=(("ny-yonkers", False),))[0]["tax", "local:ny-yonkers"] == 10


def test_monthly_and_employer_taxes():
    denver = (("co-denver", True),)
    lines, _ = pay("CO", 2000, places=denver)
    assert (lines["tax", "local:co-denver"], lines["employer_tax", "local:co-denver"]) == (D("5.75"), 4)
    assert ("tax", "local:co-denver") not in pay("CO", 2000, places=denver, month=Month(D(2000), {"local:co-denver"}))[0]
    assert ("tax", "local:co-denver") not in pay("CO", 400, places=denver)[0]
    assert pay("OR", 2000, places=(("or-trimet", True),))[0]["employer_tax", "local:or-trimet"] == D("16.47")


def test_small_employers_and_programs_that_start():
    assert ("employer_tax", "state:wa:pfml") not in pay("WA", 2000, headcount=5)[0]
    assert ("employer_tax", "state:wa:pfml") in pay("WA", 2000, headcount=60)[0]
    assert ("tax", "state:wa:income") not in pay("WA", 2000)[0]
    assert ("tax", "state:md:famli") not in pay("MD", 2000)[0]
    assert pay("MD", 2000, day=date(2027, 1, 8))[0]["tax", "state:md:famli"] == 9


def test_arizona_rate_and_state_exemption():
    assert pay("AZ", 2000)[0]["tax", "state:az:income"] == 40
    assert pay("AZ", 2000, percent=D("3.5"), extra=D(10))[0]["tax", "state:az:income"] == 80
    assert ("tax", "state:az:income") not in pay("AZ", 2000, exempt=True)[0]


def test_bonus_adds_its_share():
    plain, with_bonus = pay("GA", 2000)[0], pay("GA", 3000, bonus=1000)[0]
    assert with_bonus["tax", "state:ga:income"] - plain["tax", "state:ga:income"] == D("49.90")
    # On its own, a bonus is taxed on top of what someone usually earns.
    assert pay("GA", 1000, bonus=1000, regular=False, usual=D(52_000))[0]["tax", "state:ga:income"] == D("49.90")


def test_warnings_when_figures_are_missing():
    _, warnings = pay("GA", 2000, day=date(2027, 1, 8))
    assert any("2026 were used" in warning for warning in warnings)
    _, warnings = pay("GA", 2000, rates={("tx", 2026): D(1)})
    assert any("Georgia unemployment was left out" in warning for warning in warnings)
    lines, warnings = pay("CA", 2000, day=date(2023, 3, 3))
    assert lines["tax", "state:ca:income"] > 0 and any("brackets of its yearly tax" in warning for warning in warnings)


def test_new_york_city_before_its_built_in_table():
    lines, warnings = pay("NY", 2000, day=date(2024, 3, 1), places=(("ny-new-york-city", True),))
    # 52,000 less 8,000: 3.078% to 12,000, 3.762% to 25,000 and 3.819% of the rest.
    assert lines["tax", "local:ny-new-york-city"] == round((D("369.36") + D("489.06") + D("725.61")) / 26, 2)
    assert any("yearly brackets" in warning for warning in warnings)


# On the site


@pytest.fixture
def boss(sam, pool):
    with pool.connection() as db:
        db.execute("UPDATE users SET admin_fl = 'Y'")
    return sam[0]


def test_looking_up_and_correcting(boss):
    listed = boss.get(f"{BASE}/taxes").json()
    assert len(listed["places"]) == 52 and [year["year"] for year in listed["federal"]] == list(range(2020, 2028))
    shown = boss.get(f"{BASE}/tax-figures/ga/2027").json()
    income = shown["topics"][0]
    assert income["figures"] is None and income["used"] == 2026
    changed = income["start"]
    changed["rates"] = {filing: [[0, 4.79]] for filing in changed["rates"]}
    url = f"{BASE}/tax-figures/ga/withholding/2027"
    assert boss.post(url, json={"figures": changed, "source": ""}).status_code == 400
    assert boss.post(url, json={"figures": {"rates": "x"}, "source": "x"}).status_code == 400
    wrong = changed | {"rates": {"single": [[5, 1]], "joint": [[0, 1]], "head": [[0, 1]]}}
    assert boss.post(url, json={"figures": wrong, "source": "x"}).status_code == 400
    assert boss.post(url, json={"figures": changed, "source": "Georgia guide 2027"}).status_code == 204
    income = boss.get(f"{BASE}/tax-figures/ga/2027").json()["topics"][0]
    assert income["figures"]["rates"]["single"] == [[0, 4.79]] and income["changed"]["source"] == "Georgia guide 2027"
    assert boss.post(f"{url}/reset").status_code == 204
    assert boss.get(f"{BASE}/tax-figures/ga/2027").json()["topics"][0]["figures"] is None
    assert boss.post(f"{BASE}/state-rates/GA", json={"year": 2026, "percent": "2.64"}).status_code == 204
    assert boss.get(f"{BASE}/taxes").json()["rates"] == {"GA": [{"state": "GA", "year": 2026, "percent": 2.64}]}


def test_no_such_place(pool):
    with pool.connection() as db, pytest.raises(InputError):
        places.describe(db, "zz", 2026)
