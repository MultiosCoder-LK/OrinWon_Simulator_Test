"""A made-up team to try timekeeping and payroll with. Its hours are for the last two finished pay periods."""

from datetime import date, timedelta
from decimal import Decimal

from psycopg import Connection

from orinwon.pages import InputError
from sections.accounting.ledger import books

from . import leave, people, posting, timecards
from .leave import Rule
from .people import Rate
from .periods import days_of, load_settings, period_of

LABOR = [("100", "Office", False), ("200", "Warehouse", True), ("300", "Sales", False)]
# Name, labor account, kind, rate, Form W-4 and where they work. The states show how different their taxes are.
TEAM = [
    ("Ana Rivera", "200", "hourly", "24.50", {"filing": "head", "credits": "2200", "state": "CA", "state_allowances": 1}),
    ("Ben Carter", "200", "hourly", "21.00", {"state": "NY", "places": ["ny-new-york-city"]}),
    ("Chloe Nguyen", "100", "hourly", "28.75", {"filing": "joint", "state": "PA", "places": ["pa-philadelphia"]}),
    ("Daniel Osei", "300", "salary", "68000", {"filing": "joint", "two_jobs": True, "state": "TX"}),
    ("Elena Petrova", "100", "salary", "96000", {"state": "OR", "places": ["or-trimet"]}),
]
# Who the medical plan covers, and what the employee and the employer pay per paycheck.
LEVELS = [("Employee only", 85, 240), ("Employee and spouse", 190, 410), ("Employee and children", 165, 380), ("Family", 280, 590)]
PLANS = [
    ("401(k)", "401k", ("percent", "5", "match", "100", "4")),
    ("Medical insurance", "health", ("amount", "85", "amount", "240", "0")),
    ("Life insurance", "after_tax", ("amount", "6.50", "amount", "0", "0")),
]


def exists(db: Connection) -> bool:
    return db.execute("SELECT EXISTS (SELECT FROM pay_employees WHERE example) AS found").fetchone()["found"]


def add(db: Connection, user_id: int, today: date) -> None:
    if db.execute("SELECT 1 FROM pay_employees UNION ALL SELECT 1 FROM pay_labor LIMIT 1").fetchone():
        raise InputError("There are employees or labor accounts already, so the example wasn't added.")
    settings = load_settings(db)
    current = period_of(settings, today)
    latest = current if current.last <= today else period_of(settings, current.first - timedelta(days=1))
    earlier = period_of(settings, latest.first - timedelta(days=1))
    start = earlier.first - timedelta(days=200)
    labor = {code: people.save_labor(db, None, code, name, direct, True, True) for code, name, direct in LABOR}
    plans = {
        name: people.save_plan(
            db, None, name, kind, None, True, True, on_w2=kind == "health", costs_from=start,
            levels=[people.Level(None, level, Decimal(own), Decimal(theirs)) for level, own, theirs in LEVELS] if kind == "health" else [],
        )
        for name, kind, _ in PLANS
    }  # fmt: skip
    covers = people.load_plans(db)[plans["Medical insurance"]]["levels"][0]["id"]
    add_leave(db, user_id, start)
    for number, (name, place, kind, rate, w4) in enumerate(TEAM):
        details = {
            "name": name, "email": f"{name.split()[0].lower()}@example.com", "address": f"{120 + number * 14} Example Street",
            "user_id": None, "labor_id": labor[place], "state": "", "hired": start, "ended": None, "filing": "single",
            "two_jobs": False, "other_income": Decimal(0), "deductions": Decimal(0), "extra": Decimal(0), "exempt": False,
            "state_allowances": 0, "state_extra": Decimal(0), "state_percent": None, "state_exempt": False,
            "tip_code": "", "flsa_exempt": False,
        } | w4  # fmt: skip
        details["places"] = [{"place": place_code, "resident": True} for place_code in w4.get("places", [])]
        details["credits"] = Decimal(w4.get("credits", 0))
        id = people.save_employee(db, None, details, Rate(start, kind, Decimal(rate)), example=True)
        for plan, _, (unit, value, employer_unit, employer_value, cap) in PLANS[: 3 if number % 2 == 0 else 2]:
            people.save_enrollment(db, id, plans[plan], {
                "level_id": covers if plan == "Medical insurance" else None,
                "employee_unit": unit, "employee_value": Decimal(value), "employer_unit": employer_unit,
                "employer_value": Decimal(employer_value), "match_cap": Decimal(cap), "annual_limit": None,
            })  # fmt: skip
        if kind == "hourly":
            _hours(db, user_id, id, number, labor, place, days_of(earlier.first, latest.last))


def add_leave(db: Connection, user_id: int | None, start: date) -> None:
    """Rules for PTO and sick leave, unless an admin made some already."""
    types = leave.load_types(db)
    for code, rule in (
        ("PTO", Rule(start, "period", Decimal("3.08"), steps=((60, Decimal("4.62")),), most=Decimal(120), carry=Decimal(40))),
        ("SICK", Rule(start, "hours", Decimal(1), most=Decimal(80))),
    ):
        if code in types and not types[code]["rules"]:
            leave.save_rule(db, user_id, types[code], rule, example=True)


def _hours(db: Connection, user_id: int, id: int, number: int, labor: dict, place: str, days: list[date]) -> None:
    for count, day in enumerate(day for day in days if day.weekday() < 5):
        if number == 2 and count == 3:
            timecards.save_day(db, user_id, id, day, [], [{"code": "PTO", "hours": Decimal(8)}])
            continue
        # A longer day now and then makes overtime, and some afternoons are for another labor account.
        late = "18:15" if number == 1 and count % 5 in (1, 3) else "17:00" if number != 0 or count % 4 else "17:30"
        afternoon = "100" if number == 0 and count % 5 == 4 else place
        shifts = [
            {"labor_id": labor[place], "starts": f"08:{(number * 7 + count) % 5:02}", "stops": "12:00"},
            {"labor_id": labor[afternoon], "starts": "13:00" if number else "12:30", "stops": late},
        ]
        timecards.save_day(db, user_id, id, day, shifts, [])


def remove(db: Connection) -> None:
    """Delete the example with everything it posted, and nothing else."""
    if db.execute(
        """
        SELECT 1 FROM pay_employees WHERE NOT example AND (
            EXISTS (SELECT FROM pay_checks WHERE employee_id = pay_employees.id
                    AND run_id IN (SELECT run_id FROM pay_checks JOIN pay_employees AS e ON e.id = employee_id WHERE e.example))
            OR EXISTS (SELECT FROM pay_export_lines WHERE employee_id = pay_employees.id
                    AND export_id IN (SELECT export_id FROM pay_export_lines JOIN pay_employees AS e ON e.id = employee_id
                                      WHERE e.example))
        ) LIMIT 1
        """
    ).fetchone():
        raise InputError("Real employees were paid together with the example, so the example has to stay.")
    theirs = "SELECT id FROM pay_employees WHERE example"
    if db.execute(f"SELECT 1 FROM travel_forms WHERE employee_id IN ({theirs}) UNION SELECT 1 FROM travel_expenses WHERE employee_id IN ({theirs})").fetchone():
        raise InputError("The example employees have trips or expenses in Travel & Expense, so the example has to stay.")
    runs = _ids(db, f"SELECT DISTINCT run_id AS id FROM pay_checks WHERE employee_id IN ({theirs})")
    exports = _ids(
        db,
        f"""
        SELECT export_id AS id FROM pay_export_lines WHERE employee_id IN ({theirs})
        UNION SELECT export_id FROM pay_time_changes WHERE employee_id IN ({theirs}) AND export_id IS NOT NULL
        """,
    )
    posted = _ids(
        db,
        """
        SELECT transaction_id AS id FROM pay_runs WHERE id = ANY(%(runs)s) AND transaction_id IS NOT NULL
        UNION SELECT transaction_id FROM pay_exports WHERE id = ANY(%(exports)s) AND transaction_id IS NOT NULL
        """,
        {"runs": runs, "exports": exports},
    )
    for id in posted:
        row = books.find(db, id)
        books.check_open(db, row["day"])
        if books.reconciled_in(db, id):
            raise InputError(f"{books.label(row['kind'], row['number'])} is reconciled, so the example has to stay.")
    db.execute("DELETE FROM pay_exports WHERE id = ANY(%s)", (exports,))
    db.execute("DELETE FROM pay_additions WHERE employee_id IN (SELECT id FROM pay_employees WHERE example)")
    db.execute("DELETE FROM pay_left_out WHERE employee_id IN (SELECT id FROM pay_employees WHERE example)")
    db.execute("DELETE FROM pay_runs WHERE id = ANY(%s)", (runs,))
    db.execute("DELETE FROM ledger_transactions WHERE id = ANY(%s)", (posted,))
    db.execute("DELETE FROM pay_employees WHERE example")
    if not db.execute("SELECT 1 FROM pay_employees LIMIT 1").fetchone():
        db.execute("DELETE FROM pay_leave_rules WHERE example")
    # A plan, tax or labor account stays when someone real uses it by now.
    for table, find, delete in (
        ("pay_plans", "SELECT 1 FROM pay_enrollments WHERE plan_id = %s", people.delete_plan),
        ("pay_taxes", "SELECT 1 FROM pay_check_lines WHERE code = 'tax:' || %s", people.delete_tax),
        ("pay_labor",
         "SELECT 1 FROM pay_employees WHERE labor_id = %(id)s UNION ALL SELECT 1 FROM pay_shifts WHERE labor_id = %(id)s "
         "UNION ALL SELECT 1 FROM pay_check_lines WHERE labor_id = %(id)s "
         "UNION ALL SELECT 1 FROM pay_export_lines WHERE labor_id = %(id)s", people.delete_labor),
    ):  # fmt: skip
        for id in _ids(db, f"SELECT id FROM {table} WHERE example"):
            if not db.execute(find, {"id": id} if "%(id)s" in find else (id,)).fetchone():
                delete(db, id)
    # The accounts stay in the chart, where an admin can delete those without transactions.


def _ids(db: Connection, query: str, values: dict | None = None) -> list[int]:
    return [row["id"] for row in db.execute(query, values)]
