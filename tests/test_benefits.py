"""Benefit plans: coverage levels, costs and enrollments by date, limits of the law, and the W-2."""

from decimal import Decimal as D

import pytest

from sections.payroll.engine.federal import W4, YEARS
from sections.payroll.engine.paycheck import Enrollment, work_out

from .test_payroll import WEEKDAYS, payroll, salary  # noqa: F401


def pay(kind, before=None, year=2026, gross=5000, **more):
    plan = Enrollment(1, "Plan", kind, "amount", **{name: D(value) for name, value in more.items()})
    return work_out(YEARS[year], 26, W4(), [salary(gross)], [plan], [], before or {})


def took(check, part="deduction"):
    return check.total(part)


def test_limits_of_the_law():
    assert took(pay("fsa", {("deduction", "plan:1"): (D(0), D(3350))}, employee_value=100)) == 50
    assert took(pay("fsa", {("deduction", "plan:1"): (D(0), D(3350))}, 2027, employee_value=100)) == 100
    # What the employer puts in counts for dependent care and HSAs too.
    before = {("deduction", "plan:1"): (D(0), D(5000)), ("contribution", "plan:1"): (D(0), D(2300))}
    assert took(pay("dcfsa", before, employee_value=300, employer_value=50)) == 150
    assert took(pay("hsa", {("deduction", "plan:1"): (D(0), D(8700))}, employee_value=100, employer_value=20)) == 30
    # A limit on the plan or the enrollment counts instead.
    assert took(pay("fsa", {("deduction", "plan:1"): (D(0), D(990))}, employee_value=100, annual_limit=1000)) == 10


@pytest.mark.parametrize("kind", ["fsa", "dcfsa"])
def test_flexible_spending_is_before_every_tax(kind):
    check = pay(kind, employee_value=100)
    assert {line.base for line in check.lines if line.part == "tax"} == {D(4900)}


@pytest.fixture
def staff(payroll):  # noqa: F811
    office = payroll.post("labor", {"code": "100", "name": "Office"})["id"]
    payroll.ann = payroll.hire("Ann", office, "104,000", "salary", state="TX")
    return payroll


def medical(staff, id="", **more):
    levels = [{"name": "Employee only", "employee": "130", "employer": "390"}, {"name": "Family", "employee": "325", "employer": "975"}]
    form = {"name": "Medical", "kind": "health", "on_w2": True, "cost_per": "month", "costs_from": "2026-01-01", "levels": levels} | more
    id = staff.post(f"plans/{id}".rstrip("/"), form)["id"]
    return next(plan for plan in staff.get("plans") if plan["id"] == id)


def enroll(staff, plan, **more):
    staff.post(f"employees/{staff.ann}/plans/{plan}", more)


def plan_lines(staff, run):
    check = staff.get(f"runs/{run}")["checks"][0]
    return {line["part"]: line["amount"] for line in check["lines"] if line["code"].startswith("plan:")}


def test_a_coverage_level_decides_the_cost(staff):
    plan = medical(staff)
    enroll(staff, plan["id"], level_id=plan["levels"][0]["id"])
    # $130 and $390 a month are 12 times that over 26 paychecks.
    first = staff.run()
    assert plan_lines(staff, first) == {"deduction": 60, "contribution": 180}
    # New costs from January, and the old ones for pay days before that.
    levels = [
        {"id": level["id"], "name": level["name"], "employee": employee, "employer": "390"}
        for level, employee in zip(plan["levels"], ("143", "325"))
    ]
    plan = medical(staff, plan["id"], levels=levels, costs_from="2027-01-01")
    assert [cost["employee"] for cost in plan["levels"][0]["costs"]] == [143, 130]
    late = staff.run("2026-12-21", "2027-01-08")
    assert (plan_lines(staff, first)["deduction"], plan_lines(staff, late)["deduction"]) == (60, 66)
    assert "Give them another" in staff.refused(f"plans/{plan['id']}", {"name": "Medical", "kind": "health", "levels": levels[1:]})
    assert "same name" in staff.refused("plans", {"name": "Dental", "kind": "health", "levels": [levels[0], levels[0]]})
    assert "costs the employee" in staff.refused("plans", {"name": "Dental", "kind": "health", "levels": [{"name": "All"}]})


def test_enrollments_by_date(staff):
    plan = medical(staff)
    one, family = (level["id"] for level in plan["levels"])
    enroll(staff, plan["id"], level_id=one, starts="2026-06-01")
    enroll(staff, plan["id"], level_id=family, starts="2026-12-12")
    rows = staff.get(f"employees/{staff.ann}")["enrollments"]
    assert [(row["level"], row["starts"], row["ends"]) for row in rows] == [
        ("Family", "2026-12-12", None), ("Employee only", "2026-06-01", "2026-12-11"),
    ]  # fmt: skip
    early, late = staff.run(), staff.run("2026-12-07", "2026-12-24")
    assert (plan_lines(staff, early)["deduction"], plan_lines(staff, late)["deduction"]) == (60, 150)
    assert "already" in staff.refused(f"employees/{staff.ann}/plans/{plan['id']}", {"level_id": one, "starts": "2026-01-10"})
    # Ending it stops the deductions, and what was before stays on record.
    enroll(staff, plan["id"], id=rows[0]["id"], level_id=family, starts="2026-12-12", ends="2026-12-20")
    assert plan_lines(staff, late) == {}
    assert staff.get("plans")[0]["enrolled"][0]["employee"] == "Ann"
    staff.post(f"employees/{staff.ann}/enrollments/{rows[0]['id']}/delete")
    assert len(staff.get(f"employees/{staff.ann}")["enrollments"]) == 1


def test_benefits_on_the_w2_and_in_the_reports(staff):
    plan = medical(staff)
    enroll(staff, plan["id"], level_id=plan["levels"][0]["id"])
    care = staff.post("plans", {"name": "Dependent care", "kind": "dcfsa"})["id"]
    enroll(staff, care, employee_value="100", employer_value="20")
    done = staff.post(f"runs/{staff.run()}/finish")
    lines = staff.lines(done["transaction"])
    assert lines["Medical withheld from pay"] == -60 and lines["Dependent care contributions"] == 20
    form = staff.get(f"w2s/2026/{staff.ann}")["form"]
    assert form["boxes"]["10"] == 120 and form["boxes"]["1"] == form["boxes"]["5"] == 4000 - 160
    assert {"code": "DD", "amount": 240} in form["box12"]
    report = staff.get("reports/benefits", first="2026-01-01", last="2026-12-31")
    assert report["rows"] == [["Dependent care", "Ann", 100, 20, 120], ["Medical", "Ann", 60, 180, 240]]
    bridge = staff.get("quarters/2026/4/941")
    assert WEEKDAYS and bridge["lines"]["5c.1"] == 3840


def test_people_see_their_own_benefits(staff):
    plan = medical(staff)
    enroll(staff, plan["id"], level_id=plan["levels"][1]["id"], starts="2026-06-01")
    with staff.pool.connection() as db:
        db.execute("UPDATE pay_employees SET user_id = (SELECT id FROM users ORDER BY id LIMIT 1) WHERE id = %s", (staff.ann,))
        db.execute("UPDATE users SET admin_fl = 'N'")
    mine = staff.get("me/benefits")
    assert [(row["plan"], row["level"], row["employee_value"], row["employer_value"]) for row in mine] == [("Medical", "Family", 150, 450)]
