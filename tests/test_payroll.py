import io
from datetime import date, datetime, timedelta
from decimal import Decimal as D

import pytest
from openpyxl import load_workbook

from orinwon.pages import InputError
from sections.payroll.engine import timecards
from sections.payroll.engine.federal import PERCENTS, W4, YEARS, income_tax, supplemental_tax
from sections.payroll.engine.paycheck import Enrollment, Line, LocalTax, work_out
from sections.payroll.engine.people import find_employee
from sections.payroll.engine.periods import Settings, period_of

from .conftest import join_everyday

BASE = "/api/sections/payroll/payroll"
LEDGER = "/api/sections/accounting/accounting-system"
PEOPLE = "/api/sections/hr/populus"
PERSONAL = ("name", "email", "street", "city", "home_state", "zip", "user_id", "ssn", "birth_date")
JOB = ("labor_id", "state", "hired", "job_title", "manager_id", "location_id", "grade_id", "union_id", "sca_id", "sca_wage", "schedule", "weekly_hours")


# Federal tables


@pytest.mark.parametrize("year", YEARS)
@pytest.mark.parametrize("kind", ["standard", "two_jobs"])
def test_tax_tables_add_up(year, kind):
    """The tax at the start of each row is the tax of the rows below it, so a mistyped number shows."""
    for table in getattr(YEARS[year], kind).values():
        tax = D(0)
        for place in range(1, 8):
            tax += (table[place][0] - table[place - 1][0]) * PERCENTS[place - 1]
            # Step 2 wages are half of the standard ones and rounded to a dollar, which leaves a little.
            assert abs(tax - table[place][1]) < 1, (year, kind, place)
            tax = table[place][1]


def test_income_tax_by_the_worksheet():
    year = YEARS[2026]
    # $2,000 every two weeks is 52,000 a year, less 8,600: 1,240 + 12% of 23,500, over 26.
    assert income_tax(year, W4(), D(2000), 26) == D("156.15")
    # Married: 52,000 less 12,900 is 39,100, so 10% of 19,800. Credits of 2,000 leave nothing.
    assert income_tax(year, W4("joint"), D(2000), 26) == D("76.15")
    assert income_tax(year, W4("joint", credits=D(2000)), D(2000), 26) == 0
    # The box in step 2 has a table of its own and no allowance: 2,900 + 22% of 18,750.
    assert income_tax(year, W4(two_jobs=True), D(2000), 26) == D("270.19")
    assert income_tax(year, W4(extra=D(25)), D(2000), 26) == D("181.15")
    assert income_tax(year, W4(exempt=True), D(2000), 26) == 0
    # 1,280 + 12% of 22,600.
    assert income_tax(YEARS[2027], W4(), D(2000), 26) == D("153.54")


def test_supplemental_tax():
    year = YEARS[2026]
    assert supplemental_tax(year, W4(), D(1000), D(0)) == 220
    assert supplemental_tax(year, W4(), D(1000), D(999_500)) == 110 + 185


# Paychecks


def salary(amount):
    return Line("pay", "SAL", "Salary", D(amount), labor_id=1)


def amounts(check):
    return {(line.part, line.code): line.amount for line in check.lines}


def test_which_taxes_a_deduction_lowers():
    plans = [
        Enrollment(1, "401(k)", "401k", "percent", D(5), "match", D(50), D(4)),
        Enrollment(2, "Medical", "health", "amount", D(100), "amount", D(300)),
        Enrollment(3, "Life", "after_tax", "amount", D(10)),
        Enrollment(4, "Roth", "roth", "percent", D(2)),
    ]
    check = work_out(YEARS[2026], 26, W4(), [salary(2000)], plans, [], {})
    found = amounts(check)
    bases = {(line.part, line.code): line.base for line in check.lines}
    # Medical lowers every tax, the 401(k) only income tax, and the others none.
    assert bases["tax", "ss"] == bases["tax", "medicare"] == bases["employer_tax", "futa"] == 1900
    assert bases["tax", "fit"] == 1800
    assert found["tax", "ss"] == found["employer_tax", "ss"] == D("117.80")
    assert found["employer_tax", "futa"] == D("11.40")
    # Half of the first 4% of pay.
    assert (found["deduction", "plan:1"], found["contribution", "plan:1"]) == (100, 40)
    assert found["deduction", "plan:4"] == 40
    assert check.net == 2000 - 250 - found["tax", "fit"] - D("117.80") - D("27.55")


def test_yearly_limits():
    year = YEARS[2026]
    before = {
        ("tax", "ss"): (D(184_000), D(0)), ("employer_tax", "ss"): (D(184_000), D(0)),
        ("tax", "medicare"): (D(199_000), D(0)), ("employer_tax", "futa"): (D(7000), D(42)),
        ("deduction", "plan:1"): (D(0), D(24_400)), ("tax", "tax:5"): (D(9_000), D(0)),
    }  # fmt: skip
    plans = [Enrollment(1, "401(k)", "401k", "amount", D(500))]
    taxes = [LocalTax(5, "State insurance", "employee", "fica", D("1.2"), D(10_000))]
    check = work_out(year, 26, W4(), [salary(4000)], plans, taxes, before)
    found = amounts(check)
    assert found["tax", "ss"] == found["employer_tax", "ss"] == 31  # 6.2% of the last $500
    assert found["tax", "medicare_extra"] == 27  # 0.9% of what is over $200,000
    assert ("employer_tax", "medicare_extra") not in found and ("employer_tax", "futa") not in found
    assert found["deduction", "plan:1"] == 100
    assert "reached its limit" in check.notes[0]
    assert found["tax", "tax:5"] == 12


def test_bonus_and_money_paid_back():
    lines = [Line("pay", "BONUS", "Bonus", D(1000)), Line("pay", "REIMB", "Expenses paid back", D(80))]
    plans = [Enrollment(1, "Medical", "health", "amount", D(100)), Enrollment(2, "401(k)", "401k", "percent", D(10))]
    check = work_out(YEARS[2026], 26, W4(), lines, plans, [], {}, regular=False)
    found = amounts(check)
    assert ("deduction", "plan:1") not in found and found["deduction", "plan:2"] == 100
    assert found["tax", "fit"] == 198  # 22% of 900
    assert check.net == 1080 - 100 - 198 - D("62") - D("14.50")


def test_deductions_stop_at_the_pay():
    plans = [Enrollment(1, "Loan", "after_tax", "amount", D(500))]
    check = work_out(YEARS[2026], 26, W4(), [salary(300)], plans, [], {})
    assert check.net == 0 and "short" in check.notes[0] and not check.problems
    greedy = [Enrollment(1, "401(k)", "401k", "percent", D(100))]
    assert work_out(YEARS[2026], 26, W4(), [salary(300)], greedy, [], {}).problems


# Hours


def shift(day, start, stop, labor=1):
    first = datetime.fromisoformat(f"{day} {start}")
    last = datetime.fromisoformat(f"{day} {stop}")
    return {"labor_id": labor, "starts": first, "stops": last if last > first else last + timedelta(days=1)}


def by_code(pieces):
    found = {}
    for piece in pieces:
        found[piece.code] = found.get(piece.code, 0) + piece.minutes / 60
    return found


def test_weekly_overtime():
    week = [shift(f"2026-12-{day:02}", "08:00", "17:00") for day in range(7, 12)]  # 45 hours
    assert by_code(timecards.split(week, Settings())) == {"REG": 40, "OT": 5}
    # A new workweek starts over, also in the middle of a pay period.
    assert by_code(timecards.split([*week, shift("2026-12-14", "08:00", "12:00")], Settings())) == {"REG": 44, "OT": 5}


def test_daily_overtime_isnt_counted_twice():
    settings = Settings(daily_overtime=D(8), daily_double=D(12), seventh_day=True)
    week = [shift(f"2026-12-{day:02}", "07:00", "17:00") for day in range(7, 12)]
    assert by_code(timecards.split(week, settings)) == {"REG": 40, "OT": 10}
    assert by_code(timecards.split([shift("2026-12-07", "06:00", "20:00")], settings)) == {"REG": 8, "OT": 4, "DT": 2}
    every_day = [shift(f"2026-12-{day:02}", "08:00", "12:00") for day in range(7, 13)]
    every_day.append(shift("2026-12-13", "08:00", "17:00"))
    assert by_code(timecards.split(every_day, settings)) == {"REG": 24, "OT": 8, "DT": 1}


def test_overtime_goes_to_the_labor_account_it_was_worked_for():
    week = [shift(f"2026-12-{day:02}", "08:00", "18:00") for day in range(7, 11)] + [shift("2026-12-11", "08:00", "10:00", 2)]
    last = timecards.split(week, Settings())[-1]
    assert (last.labor_id, last.code, last.minutes) == (2, "OT", 120)


def test_rounding_and_night_shifts():
    night = shift("2026-12-07", "22:07", "06:08")
    assert timecards.minutes_of(night, Settings()) == 481
    assert timecards.minutes_of(night, Settings(rounding=15)) == 495  # 22:00 to 06:15
    assert timecards.rounded(datetime(2026, 12, 7, 8, 7), 15) == datetime(2026, 12, 7, 8, 0)
    assert timecards.rounded(datetime(2026, 12, 7, 23, 58), 5) == datetime(2026, 12, 8)


def test_periods():
    def span(frequency, day):
        period = period_of(Settings(frequency=frequency), date.fromisoformat(day))
        return str(period.first), str(period.last)

    assert span("biweekly", "2026-12-26") == ("2026-12-21", "2027-01-03")
    assert span("biweekly", "2025-12-26") == ("2025-12-22", "2026-01-04")
    assert span("weekly", "2026-12-27") == ("2026-12-21", "2026-12-27")
    assert span("semimonthly", "2027-02-20") == ("2027-02-16", "2027-02-28")
    assert span("monthly", "2027-02-20") == ("2027-02-01", "2027-02-28")


# The whole way through the website


class Payroll:
    def __init__(self, site, pool):
        self.site, self.pool = site, pool
        self.accounts = {a["number"]: a["id"] for a in site.get(f"{LEDGER}/basics").json()["accounts"]}

    def get(self, path, base=BASE, **params):
        response = self.site.get(f"{base}/{path}", params=params)
        assert response.status_code == 200, response.text
        return response.json()

    def post(self, path, body=None, base=BASE):
        response = self.site.post(f"{base}/{path}", json=body or {})
        assert response.status_code in (200, 204), response.text
        return response.json() if response.content else None

    def refused(self, path, body=None, base=BASE, status=400):
        response = self.site.post(f"{base}/{path}", json=body or {})
        assert response.status_code == status, response.text
        return response.json()["detail"]

    def hire(self, name, labor, rate="20", kind="hourly", **more):
        """Populus adds people, and payroll decides their taxes."""
        details = {"name": name, "labor_id": labor, "hired": "2026-01-05", "job_title": "Worker", **more}
        personal = {field: details.pop(field) for field in PERSONAL if field in details}
        job = {field: details.pop(field) for field in JOB if field in details}
        id = self.post("people", {"personal": personal, "job": job, "pay": {"kind": kind, "rate": rate}}, PEOPLE)["id"]
        if details:
            self.post(f"employees/{id}", details)
        return id

    def personal(self, id, **changes):
        """The form for someone's personal details as it is now, with changes."""
        person = self.get(f"people/{id}", PEOPLE)
        return {field: person[field] for field in PERSONAL if field != "ssn"} | changes

    def job(self, id, **changes):
        person = self.get(f"people/{id}", PEOPLE)
        found = {field: person[field] for field in JOB} | {"starts": person["hired"], **changes}
        return found | {field: str(found[field] or "") for field in ("weekly_hours", "sca_wage")}

    def work(self, employee, labor, days, starts="08:00", stops="16:00"):
        for day in days:
            shifts = [{"labor_id": labor, "starts": starts, "stops": stops}]
            self.post(f"timecards/{employee}/day", {"day": day, "shifts": shifts})

    def export(self, first, calendar=None):
        self.post("approve-all", {"first": first, "calendar": calendar})
        return self.post("exports", {"first": first, "calendar": calendar})

    def run(self, first="2026-11-23", pay_day="2026-12-11", calendar=None):
        return self.post("runs", {"kind": "regular", "first": first, "pay_day": pay_day, "calendar": calendar})["id"]

    def pay_every(self, frequency, id=None, **changes):
        """Change the pay period code that is there already."""
        row = next(row for row in self.get("calendars") if id in (None, row["id"]))
        form = {name: row[name] for name in ("code", "name", "anchor", "pay_delay", "active")} | {"frequency": frequency, **changes}
        return self.post(f"calendars/{row['id']}", form)["id"]

    def lines(self, transaction):
        """What an entry did, by account name. Debits are above zero."""
        entry = self.get(f"transactions/{transaction}", LEDGER)
        return {line["name"].split(" ", 1)[1]: (line["debit"] or 0) - (line["credit"] or 0) for line in entry["lines"]}

    def account_numbers(self):
        return {a["name"]: a["number"] for a in self.get("basics", LEDGER)["accounts"]}


@pytest.fixture
def payroll(sam, pool):
    with pool.connection() as db:
        db.execute("TRUNCATE ledger_transactions, ledger_parties, ledger_reconciliations CASCADE")
        db.execute("TRUNCATE pay_employees, pay_labor, pay_plans, pay_taxes, pay_runs, pay_exports CASCADE")
        db.execute("TRUNCATE hr_locations, hr_grades, hr_agreements, pay_types CASCADE")
        join_everyday(db)  # Emptying the employees empties the groups too.
        db.execute("DELETE FROM ledger_accounts WHERE id IN (SELECT account_id FROM pay_accounts)")
        db.execute("DELETE FROM pay_leave_types WHERE code LIKE 'L%'")
        db.execute("DELETE FROM pay_leave_rules")
        db.execute("UPDATE pay_leave_types SET active = true, paid = true, name = CASE code WHEN 'PTO' THEN 'PTO' WHEN 'SICK' THEN 'Sick' ELSE 'Holiday' END")
        db.execute("UPDATE ledger_settings SET closed_through = NULL")
        db.execute("DELETE FROM pay_settings")
        db.execute("INSERT INTO pay_settings DEFAULT VALUES")
        db.execute("DELETE FROM pay_calendar_days")
        db.execute("DELETE FROM pay_calendars WHERE id > (SELECT min(id) FROM pay_calendars)")
        db.execute(
            "UPDATE pay_calendars SET code = 'BIWEEKLY', name = 'Every two weeks', frequency = 'biweekly', anchor = '2026-01-05', "
            "pay_delay = 5, active = true"
        )
        db.execute("UPDATE users SET admin_fl = 'Y'")
    yield Payroll(sam[0], pool)
    # Leave the chart of accounts as other tests expect it.
    with pool.connection() as db:
        db.execute("TRUNCATE ledger_transactions, pay_runs, pay_exports CASCADE")
        db.execute("DELETE FROM ledger_accounts WHERE id IN (SELECT account_id FROM pay_accounts)")


WEEKDAYS = [f"2026-11-{day}" for day in (23, 24, 25, 26, 27, 30)] + [f"2026-12-0{day}" for day in range(1, 5)]


def test_only_admins_see_everyone(payroll):
    with payroll.pool.connection() as db:
        db.execute("UPDATE users SET admin_fl = 'N'")
    for path in ("employees", "runs", "owed", "accounts", "plans", "taxes", "timecards?first=2026-11-23"):
        assert payroll.site.get(f"{BASE}/{path}").status_code == 403, path
    assert "An admin can" in payroll.refused("example", status=403)
    basics = payroll.get("basics")
    assert basics["me"] is None and "employees" not in basics and basics["labor"] == []
    assert payroll.site.get(f"{BASE}/me").status_code == 400


def test_needs_a_login(site):
    assert site.get(f"{BASE}/basics").status_code == 401


def test_from_hours_to_the_ledger(payroll):
    shop = payroll.post("labor", {"code": "200", "name": "Shop", "direct": True})["id"]
    office = payroll.post("labor", {"code": "100", "name": "Office"})["id"]
    ann, bob = payroll.hire("Ann", shop), payroll.hire("Bob", office, "52,000", "salary")
    payroll.work(ann, shop, WEEKDAYS[:9])
    payroll.work(ann, office, WEEKDAYS[9:], stops="18:00")  # The last two of 42 hours are overtime.

    first = {"first": "2026-11-23"}
    assert "isn't approved" in payroll.refused("exports", first)
    before = payroll.account_numbers()
    preview = payroll.get("timecards", **first)["preview"]
    done = payroll.export("2026-11-23")
    assert done["accounts"] == [
        "501200 Regular wages, Shop", "601100 Regular wages, Office", "602100 Overtime wages, Office", "2310 Accrued wages",
    ]  # fmt: skip
    assert payroll.lines(done["transaction"]) == {
        "Regular wages, Shop": 1440, "Regular wages, Office": 160, "Overtime wages, Office": 60, "Accrued wages": -1660,
    }  # fmt: skip
    assert {(line["number"], line["amount"]) for line in preview} == {
        ("501200", 1440), ("601100", 160), ("602100", 60), ("2310", -1660)
    }
    assert payroll.account_numbers().keys() - before.keys() == {
        "Regular wages, Shop", "Regular wages, Office", "Overtime wages, Office", "Accrued wages",
    }  # fmt: skip
    assert "exported" in payroll.refused(f"timecards/{ann}/day", {"day": "2026-11-23", "shifts": []})

    plan = payroll.post("plans", {"name": "Medical", "kind": "health"})["id"]
    payroll.post(f"employees/{ann}/plans/{plan}", {"employee_value": "50", "employer_value": "200"})
    tax = {"name": "TX unemployment", "state": "TX", "payer": "employer", "base": "fica", "year": 2026, "percent": "2.7", "wage_cap": "9000"}
    payroll.post("taxes", tax)
    run = payroll.run()
    draft = payroll.get(f"runs/{run}")
    assert draft["problems"] == [] and [check["gross"] for check in draft["checks"]] == [1660, 2000]
    finished = payroll.post(f"runs/{run}/finish")
    lines = payroll.lines(finished["transaction"])
    assert lines == {line["name"]: line["amount"] for line in draft["posting"]}
    assert sum(D(str(amount)) for amount in lines.values()) == 0
    # The export's debt to employees is paid off, and only the salary is a new cost.
    assert lines["Accrued wages"] == 1660 and lines["Salary, Office"] == 2000
    assert lines["Medical withheld from pay"] == -50 and lines["Medical contributions payable"] == -200
    assert lines["Social Security payable"] == -2 * lines["Social Security, employer"] == -447.64
    assert "TX unemployment payable" not in lines  # Nobody works in Texas.
    checks = payroll.get(f"runs/{run}")["checks"]
    assert [c["net"] for c in checks] == [c["net"] for c in draft["checks"]]
    assert lines["Checking"] == pytest.approx(-sum(c["net"] for c in checks))
    accrued = next(a for a in payroll.get("basics", LEDGER)["accounts"] if a["name"] == "Accrued wages")
    assert accrued["balance"] == 0
    cash = payroll.get("reports/cash", LEDGER, first="2026-12-01", last="2026-12-31")["rows"]
    assert next(r for r in cash if r["name"].startswith("Paid to employees"))["values"][0] == lines["Checking"]
    assert bob


def test_payroll_entries_only_change_in_payroll(payroll):
    office = payroll.post("labor", {"code": "100", "name": "Office"})["id"]
    ann = payroll.hire("Ann", office)
    payroll.work(ann, office, WEEKDAYS)
    export = payroll.export("2026-11-23")["transaction"]
    assert "Undo the export" in payroll.refused(f"transactions/{export}/void", {"version": 1}, LEDGER)
    run = payroll.run()
    entry = payroll.post(f"runs/{run}/finish")["transaction"]
    assert "Void the pay run" in payroll.refused(f"transactions/{entry}/void", {"version": 1}, LEDGER)
    line = {"account": payroll.accounts["1000"]}
    form = {"id": entry, "version": 1, "day": "2026-12-11", "lines": [line | {"debit": "1"}, line | {"credit": "1"}]}
    assert "Void the pay run" in payroll.refused("entries/journal", form, LEDGER)

    first = {"first": "2026-11-23"}
    assert "PR1001" in payroll.refused("exports/undo", first)
    payroll.post(f"runs/{run}/void")
    assert payroll.get(f"transactions/{entry}", LEDGER)["status"] == "voided"
    payroll.post("exports/undo", first)
    assert payroll.get(f"transactions/{export}", LEDGER)["status"] == "voided"
    # The accounts stay, and are used again.
    assert payroll.export("2026-11-23")["accounts"] == []
    again = payroll.run()
    payroll.post(f"runs/{again}/finish")
    assert [run["label"] for run in payroll.get("runs")] == ["PR1002", "PR1001"]


def test_year_to_date_and_voiding_in_order(payroll):
    office = payroll.post("labor", {"code": "100", "name": "Office"})["id"]
    payroll.hire("Eve", office, "4,800,000", "salary")
    one = payroll.run()
    payroll.post(f"runs/{one}/finish")
    two = payroll.run("2026-12-07", "2026-12-24")
    payroll.post(f"runs/{two}/finish")
    check = payroll.get(f"runs/{two}")["checks"][0]
    assert not any(line["code"] in ("ss", "futa") for line in check["lines"])
    statement = payroll.get(f"statements/{check['id']}")
    assert statement["year"]["gross"] == 2 * check["gross"]
    assert payroll.get(f"statements/{payroll.get(f'runs/{one}')['checks'][0]['id']}")["year"]["gross"] == check["gross"]
    assert "PR1002 first" in payroll.refused(f"runs/{one}/void")
    # A new year starts over.
    three = payroll.run("2026-12-21", "2027-01-08")
    assert any(line["code"] == "ss" for line in payroll.get(f"runs/{three}")["checks"][0]["lines"])


def test_left_out_time_is_paid_later(payroll):
    office = payroll.post("labor", {"code": "100", "name": "Office"})["id"]
    ann, ben = payroll.hire("Ann", office), payroll.hire("Ben", office)
    for person in (ann, ben):
        payroll.work(person, office, WEEKDAYS)
    assert "isn't exported" in payroll.get(f"runs/{payroll.run()}")["problems"][-1]
    payroll.export("2026-11-23")
    run = payroll.get("runs")[0]["id"]
    payroll.post(f"runs/{run}/leave-out", {"employee_id": ben, "out": True})
    payroll.post(f"runs/{run}/finish")
    later = payroll.get(f"runs/{payroll.run('2026-12-07', '2026-12-24')}")
    assert [(check["name"], check["gross"]) for check in later["checks"]] == [("Ben", 1600)]


def test_hours_stay_with_the_run_of_their_period(payroll):
    office = payroll.post("labor", {"code": "100", "name": "Office"})["id"]
    ann = payroll.hire("Ann", office)
    payroll.hire("Eve", office, "52000", "salary")
    payroll.work(ann, office, WEEKDAYS)
    payroll.export("2026-11-23")
    early, late = payroll.run(), payroll.run("2026-12-07", "2026-12-24")

    def paid(run):
        return [check["name"] for check in payroll.get(f"runs/{run}")["checks"]]

    # The later run doesn't take the hours, whether it is finished before or after.
    assert (paid(early), paid(late)) == (["Ann", "Eve"], ["Eve"])
    assert any("PR1001 pays them" in warning for warning in payroll.get(f"runs/{late}")["warnings"])
    payroll.post(f"runs/{late}/finish")
    assert paid(early) == ["Ann", "Eve"]
    payroll.post(f"runs/{early}/finish")
    # Hours that another run took are named, and come back when it is voided.
    with payroll.pool.connection() as db:
        db.execute("UPDATE pay_runs SET status = 'draft' WHERE id = %s", (early,))
        db.execute("UPDATE pay_export_lines SET run_id = %s", (late,))
    assert any("paid with PR1002" in warning for warning in payroll.get(f"runs/{early}")["warnings"])
    payroll.post(f"runs/{late}/void")
    assert paid(early) == ["Ann", "Eve"]


def test_halfway_salary_and_raises(payroll):
    office = payroll.post("labor", {"code": "100", "name": "Office"})["id"]
    payroll.hire("New", office, "52,000", "salary", hired="2026-11-30")
    raised = payroll.hire("Raised", office, "20")
    payroll.work(raised, office, WEEKDAYS)
    form = {"kind": "hourly", "rate": "25", "starts": "2026-11-30", "reason": "Raise"}
    payroll.post(f"people/{raised}/pay", form, PEOPLE)
    payroll.export("2026-11-23")
    salary = form | {"kind": "salary", "rate": "60,000"}
    assert "hourly pay and a salary" in payroll.refused(f"people/{raised}/pay", salary, PEOPLE)
    checks = payroll.get(f"runs/{payroll.run()}")["checks"]
    assert [check["gross"] for check in checks] == [1000, 40 * 20 + 40 * 25]


def test_timecard_rules(payroll):
    office = payroll.post("labor", {"code": "100", "name": "Office"})["id"]
    ann = payroll.hire("Ann", office)
    path = f"timecards/{ann}/day"

    def day(*shifts, day="2026-11-24", **more):
        return {"day": day, "shifts": [{"labor_id": office, "starts": a, "stops": b} for a, b in shifts], **more}

    assert "overlaps" in payroll.refused(path, day(("08:00", "12:00"), ("11:00", "13:00")))
    payroll.post(path, day(("20:00", "04:00")))
    assert "overlaps" in payroll.refused(path, day(("03:00", "12:00"), day="2026-11-25"))
    payroll.post(path, day(("08:00", "12:00"), ("13:00", "")))
    row = payroll.get("timecards", first="2026-11-23")["rows"][0]
    assert row["problems"] == ["No punch out on Nov 24"] and row["total"] == 240
    assert "Correct this first" in payroll.refused(f"timecards/{ann}/approve", {"first": "2026-11-23"})
    payroll.post(path, day(("08:00", "12:00"), time_off=[{"code": "PTO", "hours": "4"}]))
    payroll.post(f"timecards/{ann}/approve", {"first": "2026-11-23"})
    card = payroll.get(f"timecards/{ann}", first="2026-11-23")
    assert "manager" in card["approvals"] and [line["code"] for line in card["lines"]] == ["REG", "PTO"]
    payroll.post(path, day(("08:00", "12:30")))
    assert payroll.get(f"timecards/{ann}", first="2026-11-23")["approvals"] == {}


def test_my_own_time_and_pay(payroll, pool):
    office = payroll.post("labor", {"code": "100", "name": "Office"})["id"]
    shop = payroll.post("labor", {"code": "200", "name": "Shop"})["id"]
    with pool.connection() as db:
        me = db.execute("SELECT id FROM users").fetchone()["id"]
    ann, ben = payroll.hire("Ann", office, "52000", "salary", user_id=me), payroll.hire("Ben", office, "52000", "salary")
    run = payroll.run()
    payroll.post(f"runs/{run}/finish")
    mine, other = (check["id"] for check in payroll.get(f"runs/{run}")["checks"])
    with pool.connection() as db:
        db.execute("UPDATE users SET admin_fl = 'N'")
    assert payroll.get(f"statements/{mine}")["name"] == "Ann"
    assert payroll.site.get(f"{BASE}/statements/{other}").status_code == 404
    assert [check["number"] for check in payroll.get("me/pay")] == [1001]
    assert "salary" in payroll.refused("me/punch")

    with pool.connection() as db:
        db.execute("UPDATE pay_rates SET kind = 'hourly', rate = 20 WHERE employee_id = %s", (ann,))
        now = datetime(2026, 12, 14, 8, 0, 20)
        timecards.punch(db, me, find_employee(db, ann), None, now)
        timecards.punch(db, me, find_employee(db, ann), shop, now + timedelta(hours=2))
        timecards.punch(db, me, find_employee(db, ann), None, now + timedelta(hours=5))
        with pytest.raises(InputError, match="salary"):
            timecards.punch(db, me, find_employee(db, ben), None, now)
    card = payroll.get("me", first="2026-12-07")
    shifts = [(s["labor_id"], s["starts"], s["stops"]) for d in card["card"]["days"] for s in d["shifts"]]
    assert shifts == [(office, "08:00", "10:00"), (shop, "10:00", "13:00")] and card["now"] is None
    payroll.post("me/approve", {"first": "2026-12-07"})
    assert "employee" in payroll.get("me", first="2026-12-07")["card"]["approvals"]


def test_paying_what_is_owed(payroll):
    office = payroll.post("labor", {"code": "100", "name": "Office"})["id"]
    payroll.hire("Eve", office, "52000", "salary")
    payroll.post(f"runs/{payroll.run()}/finish")
    owed = {row["name"]: row for row in payroll.get("owed")}
    assert set(owed) == {
        "Federal income tax payable", "Social Security payable", "Medicare payable", "Federal unemployment payable",
    }  # fmt: skip
    medicare = owed["Medicare payable"]
    assert medicare["balance"] == 58
    form = {"day": "2026-12-15", "amounts": {medicare["id"]: "58.01"}}
    assert "up to that" in payroll.refused("owed", form)
    payroll.post("owed", form | {"amounts": {medicare["id"]: "58"}})
    assert {row["name"]: row["balance"] for row in payroll.get("owed")}["Medicare payable"] == 0


def test_accounts_can_go_elsewhere(payroll):
    office = payroll.post("labor", {"code": "100", "name": "Office"})["id"]
    payroll.hire("Eve", office, "52000", "salary")
    run = payroll.run()
    payroll.post(f"runs/{run}/finish")
    form = {"key": f"wages:SAL:{office}", "account_id": payroll.accounts["6000"]}
    payroll.post("accounts", form)
    assert "liability" in payroll.refused("accounts", {"key": "taxpay:fit", "account_id": payroll.accounts["6000"]})
    second = payroll.post(f"runs/{payroll.run('2026-12-07', '2026-12-24')}/finish")
    assert payroll.lines(second["transaction"])["Salaries"] == 2000 and second["accounts"] == []
    with payroll.pool.connection() as db:
        db.execute("TRUNCATE ledger_transactions, pay_runs CASCADE")
        db.execute("DELETE FROM ledger_accounts WHERE name = 'Salary, Office'")
        db.execute("DELETE FROM pay_accounts WHERE key LIKE 'wages:%'")


def test_a_taken_number_or_name(payroll):
    types = {t["base"]: t["id"] for t in payroll.get("basics", LEDGER)["types"] if t["standard"]}
    made = [("601100", "Something else", "expense"), ("9999", "Accrued wages", "current_liability")]
    for number, name, base in made:
        payroll.post("accounts", {"number": number, "name": name, "type_id": types[base]}, LEDGER)
    office = payroll.post("labor", {"code": "100", "name": "Office"})["id"]
    payroll.work(payroll.hire("Ann", office), office, WEEKDAYS)
    assert payroll.export("2026-11-23")["accounts"] == ["601101 Regular wages, Office", "2310 Accrued wages 2"]
    with payroll.pool.connection() as db:
        db.execute("DELETE FROM ledger_accounts WHERE number IN ('601100', '9999')")


def test_closed_books_stop_payroll(payroll):
    office = payroll.post("labor", {"code": "100", "name": "Office"})["id"]
    payroll.hire("Eve", office, "52000", "salary")
    run = payroll.run()
    with payroll.pool.connection() as db:
        db.execute("UPDATE ledger_settings SET closed_through = '2026-12-11'")
    assert "closed through" in payroll.refused(f"runs/{run}/finish")
    # Nothing is left half done.
    assert payroll.get(f"runs/{run}")["status"] == "draft"
    assert "Salary, Office" not in payroll.account_numbers()


def test_setup_rules(payroll):
    settings = {"week_start": 6, "rounding": 15, "weekly_overtime": "40"}
    payroll.post("settings", settings | {"daily_overtime": "8", "daily_double": "12"})
    assert payroll.get("basics")["settings"]["daily_overtime"] == 8
    assert "after overtime" in payroll.refused("settings", settings | {"daily_overtime": "8", "daily_double": "8"})
    office = payroll.post("labor", {"code": "100", "name": "Office"})["id"]
    assert "three digits" in payroll.refused("labor", {"code": "1", "name": "Shop"})
    payroll.hire("Eve", office, "52000", "salary")
    payroll.run("2026-12-07", "2026-12-25")
    assert "tax tables" in payroll.refused("runs", {"kind": "extra", "pay_day": "2031-01-01"})


def test_example_and_reports(payroll):
    payroll.post("example")
    done = payroll.get("basics")
    periods = [p for p in done["periods"] if p["last"] <= done["today"]][:2]
    for period in reversed(periods):
        payroll.export(period["first"])
        run = payroll.run(period["first"], period["last"])
        shown = payroll.get(f"runs/{run}")
        assert shown["problems"] == []
        assert any("California unemployment was left out" in warning for warning in shown["warnings"])
        payroll.post(f"runs/{run}/finish")
    span = {"first": "2020-01-01", "last": "2030-01-01"}
    register = payroll.get("reports/register", **span)
    assert len(register["rows"]) == 10
    totals = {run: sum(run["totals"][k] for run in payroll.get("runs")) for run, k in {"net": "net", "gross": "gross"}.items()}
    assert register["total"][6] == pytest.approx(totals["net"])
    labor = payroll.get("reports/labor", **span)
    assert labor["total"][3] == pytest.approx(totals["gross"])
    people = payroll.get("reports/employees", **span)
    assert people["total"][10] == pytest.approx(totals["net"])
    taxes = {row[0]: row for row in payroll.get("reports/taxes", **span)["rows"]}
    assert taxes["Social Security"][2] == pytest.approx(taxes["Social Security"][3])
    assert {"California income tax", "New York City tax", "Philadelphia tax"} <= set(taxes)
    accounts = [row["name"] for row in payroll.get("basics", LEDGER)["accounts"]]
    assert "Pennsylvania income tax payable" in accounts
    for name in ("register", "employees", "labor", "taxes"):
        file = payroll.site.get(f"{BASE}/reports/{name}/export", params=span)
        assert load_workbook(io.BytesIO(file.content)).active["A6"].value
    file = payroll.site.get(f"{BASE}/exports/file", params={"first": periods[0]["first"], "format": "csv"})
    assert file.text.splitlines()[0].endswith("Employee,Number,Labor account,Kind of pay,Hours,Rate,Amount,From")
    trial = payroll.get("reports/trial", LEDGER, last="2030-01-01")
    assert trial["rows"][-1]["values"][0] == trial["rows"][-1]["values"][1]

    payroll.post("example/remove")
    assert payroll.get("basics")["is_empty"] and payroll.get("runs") == []
    assert payroll.get("basics", LEDGER)["is_empty"]
