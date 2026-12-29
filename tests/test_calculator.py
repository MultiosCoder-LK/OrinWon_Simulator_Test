"""The paycheck calculator against real pay runs, and who may see whose pay."""

from datetime import date
from decimal import Decimal as D

import pytest

from sections.payroll.calculator import estimate
from sections.payroll.engine.calendars import next_pay_day
from sections.payroll.engine.periods import Settings

from .test_payroll import WEEKDAYS, payroll  # noqa: F401

CALCULATOR = "/api/sections/payroll/paycheck-and-tax-calculator"


def form(**changes):
    return {"pay_day": "2026-12-11", "frequency": "biweekly", "kind": "salary", "salary": "52,000", **changes}


def from_record(payroll, id, pay_day, **changes):
    """What the screen sends for an employee as they are."""
    found = payroll.get(f"employees/{id}", CALCULATOR)

    def text(row):
        return {name: str(value) if isinstance(value, float) else value for name, value in row.items() if value is not None}

    return form(
        employee_id=id, pay_day=pay_day, frequency=found["frequency"], kind=found["kind"], salary=str(found["salary"] or ""),
        hours=[text(row) for row in found["hours"]], benefits=[text(row) for row in found["benefits"]],
        **text(found["w4"]), **text(found["state"]),
    ) | changes  # fmt: skip


def calculate(payroll, body):
    return payroll.post("calculate", body, CALCULATOR)


def lines_of(found):
    return sorted((line["part"], line["code"], line["amount"]) for line in found["lines"] if line["amount"])


@pytest.fixture
def team(payroll):  # noqa: F811
    office = payroll.post("labor", {"code": "100", "name": "Office"})["id"]
    for state, percent in (("CA", "3.4"), ("NY", "4.1"), ("PA", "3.8")):
        payroll.post(f"state-rates/{state}", {"year": 2026, "percent": percent})
    retire = payroll.post("plans", {"name": "401(k)", "kind": "401k"})["id"]
    health = payroll.post("plans", {"name": "Medical", "kind": "health"})["id"]
    people = {
        "Ana": payroll.hire("Ana", office, "24.50", filing="head", credits="2200", state="CA", state_allowances=1),
        "Ben": payroll.hire("Ben", office, "430000", "salary", state="NY", places=[{"place": "ny-new-york-city"}]),
        "Cleo": payroll.hire("Cleo", office, "91000", "salary", state="PA", filing="joint", two_jobs=True, extra="20"),
    }
    for id in people.values():
        payroll.post(f"employees/{id}/plans/{retire}", {
            "employee_unit": "percent", "employee_value": "6", "employer_unit": "match", "employer_value": "50", "match_cap": "4",
        })  # fmt: skip
        payroll.post(f"employees/{id}/plans/{health}", {"employee_value": "120", "employer_value": "300"})
    payroll.work(people["Ana"], office, WEEKDAYS)
    payroll.office, payroll.people = office, people
    return payroll


def test_same_as_a_pay_run(team):
    """Every line, for a first paycheck of the year and for one that counts on from it."""
    team.export("2026-11-23")
    for first, pay_day in (("2026-11-23", "2026-12-11"), ("2026-12-07", "2026-12-24")):
        run = team.run(first, pay_day)
        if first == "2026-11-23":
            # Enough to pass the limits of Social Security and the 401(k).
            team.post(f"runs/{run}/additions", {"employee_id": team.people["Ben"], "code": "BONUS", "amount": "400000"})
        checks = {check["name"]: check for check in team.get(f"runs/{run}")["checks"]}
        assert "Ben" in checks and "Cleo" in checks
        for name, check in checks.items():
            bonus = [{"code": "BONUS", "amount": "400000"}] if name == "Ben" and first == "2026-11-23" else []
            found = calculate(team, from_record(team, team.people[name], pay_day, extra_pay=bonus))
            assert lines_of(found) == lines_of(check), (name, pay_day)
            assert found["check"]["net"] == check["net"] and found["notes"] == check["notes"]
        team.post(f"runs/{run}/finish")
        # Its own totals don't count against it afterwards.
        again = calculate(team, from_record(team, team.people["Cleo"], pay_day))
        assert lines_of(again) == lines_of(checks["Cleo"])


def test_what_if_by_hand(payroll):  # noqa: F811
    found = calculate(payroll, form())
    # 156.15 is the IRS worksheet's result for $2,000 every two weeks, as in test_payroll.py.
    assert found["check"]["gross"] == 2000 and found["check"]["net"] == round(2000 - 156.15 - 124 - 29, 2)
    assert found["year"]["gross"] == 52_000 and found["earlier"] == 0
    hourly = form(kind="hourly", hours=[
        {"code": "REG", "hours": "80", "rate": "20"}, {"code": "REG", "hours": "5", "rate": "30"},
        {"code": "OT", "hours": "2.5", "rate": "20"}, {"code": "DT", "hours": "", "rate": ""},
    ])  # fmt: skip
    found = calculate(payroll, hourly)
    assert [line["amount"] for line in found["lines"] if line["part"] == "pay"] == [1600, 150, 75]
    assert [line["year"] for line in found["lines"] if line["part"] == "pay"] == [1750 * 26, None, 75 * 26]
    # Another year has its own tables.
    assert calculate(payroll, form(pay_day="2027-01-08"))["check"]["taxes"] == 306.54
    nothing = calculate(payroll, form(salary=""))
    assert nothing["check"]["net"] == 0 and nothing["lines"] == [] and nothing["notes"] == []


def test_a_year_stops_at_the_limits(payroll):  # noqa: F811
    benefits = [{"name": "401(k)", "kind": "401k", "employee_unit": "percent", "employee_value": "20"}]
    extra = [{"code": "BONUS", "amount": "10,000"}]
    found = calculate(payroll, form(salary="260,000", benefits=benefits, extra_pay=extra))
    year = {line["code"]: line["year"] for line in found["lines"] if line["part"] in ("tax", "deduction", "pay")}
    assert year["SAL"] == 260_000 and year["BONUS"] == 10_000
    assert year["ss"] == pytest.approx(184_500 * 0.062, abs=0.2)
    assert year["medicare_extra"] == pytest.approx(70_000 * 0.009, abs=0.1)
    assert year["plan:-1"] == 24_500
    assert found["year"]["net"] == pytest.approx(found["year"]["gross"] - found["year"]["taxes"] - found["year"]["deductions"])


@pytest.mark.parametrize("per_year", [52, 26, 24, 12])
def test_pay_days_of_a_year(per_year):
    for year in (2024, 2026):
        days = estimate.pay_days(year, per_year)
        assert len(days) == per_year and days == sorted(set(days))
        assert {day.year for day in days} == {year} and {day.month for day in days} == set(range(1, 13))


def test_the_next_pay_day():
    settings = Settings(anchor=date(2026, 1, 5), pay_delay=5)
    # The period through January 4 is paid on the 9th.
    assert next_pay_day(settings, date(2026, 1, 9)).pay_day == date(2026, 1, 9)
    assert next_pay_day(settings, date(2026, 1, 10)).pay_day == date(2026, 1, 23)


def test_only_my_own_record(team, pool):
    with pool.connection() as db:
        db.execute("UPDATE pay_employees SET user_id = (SELECT id FROM users) WHERE id = %s", (team.people["Cleo"],))
        db.execute("UPDATE users SET admin_fl = 'N'")
    basics = team.get("basics", CALCULATOR)
    assert basics["me"] == team.people["Cleo"] and basics["employees"] == [] and not basics["sees_everyone"]
    mine = from_record(team, team.people["Cleo"], "2026-12-11")
    assert mine["salary"] == "91000.0" and calculate(team, mine)["check"]["net"] > 0
    for other in (team.people["Ana"], 999_999):
        assert team.site.get(f"{CALCULATOR}/employees/{other}").status_code == 403
        assert "Only admins" in team.refused("calculate", mine | {"employee_id": other}, CALCULATOR, 403)
    with pool.connection() as db:
        db.execute("UPDATE pay_employees SET user_id = NULL")
    # Without a record there is still what-if.
    assert team.get("basics", CALCULATOR)["me"] is None
    assert team.site.get(f"{CALCULATOR}/employees/{team.people['Cleo']}").status_code == 403
    no_rate = calculate(team, form(state="OR"))
    assert no_rate["check"]["net"] > 0 and not any("unemployment" in warning for warning in no_rate["warnings"])


def test_nothing_is_saved(team, pool):
    def everything():
        with pool.connection() as db:
            tables = [row["name"] for row in db.execute("SELECT tablename AS name FROM pg_tables WHERE schemaname = 'public' ORDER BY 1")]
            return {name: db.execute(f'SELECT count(*) AS rows, md5(string_agg(t::text, \'\' ORDER BY t::text)) FROM "{name}" t').fetchone() for name in tables if name != "sessions"}

    before = everything()
    calculate(team, from_record(team, team.people["Ana"], "2026-12-11", filing="joint", state_allowances=3))
    assert everything() == before


def test_needs_a_login(site):
    assert site.get(f"{CALCULATOR}/basics").status_code == 401
    assert site.post(f"{CALCULATOR}/calculate", json=form()).status_code == 401


def test_refuses_what_cannot_be(payroll):  # noqa: F811
    refused = lambda **changes: payroll.refused("calculate", form(**changes), CALCULATOR)
    assert "2020" in refused(pay_day="2019-12-31")
    assert "state" in refused(state="ZZ")
    assert "cities" in refused(state="PA", places=[{"place": "ny-new-york-city"}])
    assert "below zero" in refused(salary="-5")
    assert "hour" in refused(kind="hourly", hours=[{"code": "REG", "hours": "40", "rate": "52000"}])
    assert "up to 100" in refused(benefits=[{"name": "401(k)", "kind": "401k", "employee_unit": "percent", "employee_value": "101"}])
