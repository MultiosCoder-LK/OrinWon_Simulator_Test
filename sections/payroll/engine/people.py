"""Employees, what they are paid, labor accounts, deductions, contributions and state taxes.

There is one record of an employee. Populus, in the HR section, adds people and changes who they are, their job
and their pay. Payroll only changes how their taxes are worked out.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from psycopg import Connection
from psycopg.errors import ForeignKeyViolation, UniqueViolation
from psycopg.types.json import Jsonb

from orinwon.pages import InputError

from .federal import FILINGS, W4, ZERO, cents
from .paycheck import PLAN_KINDS, Enrollment, LocalTax
from .periods import calendar_on, every_settings, load_settings
from .places import Person, built_in

NOT_LISTED = "000"

FIRST_NUMBER = 101
STATES = (
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR "
    "PA RI SC SD TN TX UT VT VA WA WV WI WY"
).split()


@dataclass(frozen=True)
class Rate:
    starts: date
    kind: str
    rate: Decimal


def _name(text: str, what: str, longest: int = 60) -> str:
    text = " ".join(text.split())
    if not text or len(text) > longest:
        raise InputError(f"Give the {what} a name of up to {longest} characters.")
    return text


def _state(text: str) -> str:
    if text and text not in STATES:
        raise InputError("Choose a state.")
    return text


# Employees


def load_employees(db: Connection) -> dict[int, dict]:
    """Everyone by id, each with their rates, newest first."""
    rates = load_rates(db)
    places: dict[int, list[dict]] = {}
    for row in db.execute("SELECT * FROM pay_employee_places ORDER BY place"):
        places.setdefault(row["employee_id"], []).append({"place": row["place"], "resident": row["resident"]})
    calendars = load_calendars_of(db)
    rows = db.execute("SELECT * FROM pay_employees ORDER BY name, id").fetchall()
    for row in rows:
        # The number itself is only read in numbers.py.
        row["has_ssn"] = row.pop("ssn_encrypted") is not None
    return {
        row["id"]: row
        | {"rates": rates.get(row["id"], []), "places": places.get(row["id"], []), "calendars": calendars.get(row["id"], [])}
        for row in rows
    }


def load_calendars_of(db: Connection) -> dict[int, list[tuple[date, int]]]:
    """Each employee's pay period codes with the day they start, newest first."""
    found: dict[int, list[tuple[date, int]]] = {}
    for row in db.execute("SELECT * FROM pay_employee_calendars ORDER BY employee_id, starts DESC"):
        found.setdefault(row["employee_id"], []).append((row["starts"], row["calendar_id"]))
    return found


def load_rates(db: Connection) -> dict[int, list[Rate]]:
    found: dict[int, list[Rate]] = {}
    for row in db.execute("SELECT * FROM pay_rates ORDER BY employee_id, starts DESC"):
        found.setdefault(row["employee_id"], []).append(Rate(row["starts"], row["kind"], row["rate"]))
    return found


def rate_on(employee: dict, day: date) -> Rate | None:
    """What someone earns on a day. The first rate also counts for anything before it."""
    rates = employee["rates"]
    return next((rate for rate in rates if rate.starts <= day), rates[-1] if rates else None)


def works_on(employee: dict, day: date) -> bool:
    return employee["hired"] <= day and (employee["ended"] is None or day <= employee["ended"])


def works_in(employee: dict, first: date, last: date) -> bool:
    return employee["hired"] <= last and (employee["ended"] is None or first <= employee["ended"])


def w4_of(employee: dict) -> W4:
    return W4(**{field: employee[field] for field in W4.__dataclass_fields__})


def person_of(employee: dict, day: date) -> Person:
    """What decides their state and local taxes."""
    rate = rate_on(employee, day)
    usual = ZERO if not rate else rate.rate if rate.kind == "salary" else rate.rate * 40 * 52
    return Person(
        employee["state"], employee["filing"], employee["state_allowances"], employee["state_extra"],
        employee["state_percent"], employee["state_exempt"],
        tuple((row["place"], row["resident"]) for row in employee["places"]), usual,
    )  # fmt: skip


def find_employee(db: Connection, id: int) -> dict:
    employee = load_employees(db).get(id)
    if not employee:
        raise InputError("That employee doesn't exist any more. Reload the page.")
    return employee


FIELDS = (
    "name", "email", "address", "user_id", "labor_id", "state", "hired", "ended", "filing", "two_jobs", "credits",
    "other_income", "deductions", "extra", "exempt", "state_allowances", "state_extra", "state_percent", "state_exempt",
    "tip_code", "flsa_exempt",
)  # fmt: skip


TAX_FIELDS = {
    "filing": "Filing status", "two_jobs": "Two jobs", "credits": "Credits", "other_income": "Other income",
    "deductions": "Deductions", "extra": "Extra withholding", "exempt": "Exempt from federal income tax",
    "state_allowances": "State allowances", "state_extra": "Extra state withholding", "state_percent": "State rate",
    "state_exempt": "Exempt from state income tax", "tip_code": "Tipped occupation", "places": "Local taxes",
}  # fmt: skip


def note(
    db: Connection, user_id: int | None, employee_id: int, kind: str, day: date, changes: list[list[str]], reason: str = ""
) -> None:  # fmt: skip
    """Keep what happened to someone's record. Each change is a field with what it was before and after."""
    db.execute(
        "INSERT INTO hr_events (employee_id, kind, day, changes, reason, user_id) VALUES (%s, %s, %s, %s, %s, %s)",
        (employee_id, kind, day, Jsonb(changes), " ".join(reason.split()), user_id),
    )


def shown(value: object) -> str:
    """A value as the history has it."""
    if value is None or value == "" or value == []:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, date):
        return f"{value:%b %-d, %Y}"
    return f"{value.normalize():,f}" if isinstance(value, Decimal) else str(value)


def pay_in_words(rate: Rate | None) -> str:
    return f"${rate.rate:,.2f} {'an hour' if rate.kind == 'hourly' else 'a year'}" if rate else ""


def save_taxes(db: Connection, user_id: int | None, id: int, details: dict, today: date) -> None:
    """What only payroll decides about someone: Form W-4, the state's form, local taxes and tips."""
    before = find_employee(db, id)
    change_employee(db, id, {field: details[field] for field in TAX_FIELDS})
    after = find_employee(db, id)

    def text(employee: dict, field: str) -> str:
        if field == "places":
            local = built_in("local")
            names = (local[row["place"]]["name"] + ("" if row["resident"] else " (works there)") for row in employee[field])
            return ", ".join(names)
        return FILINGS[employee[field]] if field == "filing" else shown(employee[field])

    changes = [[name, text(before, field), text(after, field)] for field, name in TAX_FIELDS.items() if before[field] != after[field]]
    if changes:
        note(db, user_id, id, "taxes", today, changes)


def tip_codes() -> dict[str, str]:
    """Treasury Tipped Occupation Codes, and the one for tips in any other occupation."""
    return built_in("tipped")["codes"] | {NOT_LISTED: "An occupation that isn't on the list"}


def check_tip_code(code: str) -> str:
    if code and code not in tip_codes():
        raise InputError("Choose a tipped occupation from the list.")
    return code


def paid_through(db: Connection, id: int) -> date | None:
    """The last day that someone's time is exported for, or that a regular pay run paid them for."""
    return db.execute(
        """
        SELECT max(last) AS last FROM (
            SELECT last FROM pay_exports JOIN pay_export_lines ON export_id = pay_exports.id WHERE employee_id = %(id)s
            UNION ALL SELECT last FROM pay_runs JOIN pay_checks ON run_id = pay_runs.id
            WHERE employee_id = %(id)s AND kind = 'regular' AND status = 'final'
        ) AS done
        """,
        {"id": id},
    ).fetchone()["last"]


def change_employee(db: Connection, id: int, changes: dict, rate: Rate | None = None, late: bool = False) -> None:
    """Change some fields, and the pay when there is a new rate."""
    now = find_employee(db, id)
    save_employee(db, id, {field: now[field] for field in (*FIELDS, "places")} | changes, rate, late=late)


def save_employee(
    db: Connection, id: int | None, details: dict, rate: Rate | None, example: bool = False, late: bool = False
) -> int:  # fmt: skip
    """Without a rate, the pay of someone who is there already stays.

    With `late`, a new rate can start in time that is paid already. Whoever calls this then sees to the difference.
    """
    places = {row["place"]: row["resident"] for row in details.get("places", [])}
    details = {field: details[field] for field in FIELDS}
    details["name"] = _name(details["name"], "employee")
    _state(details["state"])
    check_tip_code(details["tip_code"])
    if any(built_in("local").get(place, {}).get("state") != details["state"].lower() for place in places):
        raise InputError("Choose cities and counties in the state they work in.")
    if details["ended"] and details["ended"] < details["hired"]:
        raise InputError("The last day can't be before the first.")
    if rate and rate.rate <= 0:
        raise InputError("Enter what they are paid.")
    if rate and rate.kind == "hourly" and rate.rate > 10_000:
        raise InputError("That is too much for an hour. Choose Salary for a year's pay.")
    before = find_employee(db, id) if id else None
    if not db.execute("SELECT 1 FROM pay_labor WHERE id = %s", (details["labor_id"],)).fetchone():
        raise InputError("Choose the labor account they usually work for.")
    try:
        with db.transaction():
            if before:
                sets = ", ".join(f"{field} = %({field})s" for field in FIELDS)
                db.execute(f"UPDATE pay_employees SET {sets} WHERE id = %(id)s", details | {"id": id})
            else:
                id = db.execute(
                    f"""
                    INSERT INTO pay_employees (number, example, {", ".join(FIELDS)}) VALUES (
                        (SELECT coalesce(max(number) + 1, {FIRST_NUMBER}) FROM pay_employees), %(example)s,
                        {", ".join(f"%({field})s" for field in FIELDS)}
                    ) RETURNING id
                    """,
                    details | {"example": example},
                ).fetchone()["id"]
                db.execute("INSERT INTO hr_people (employee_id) VALUES (%s)", (id,))
                db.execute(
                    "INSERT INTO pay_employee_calendars (employee_id, starts, calendar_id) VALUES (%s, %s, %s)",
                    (id, details["hired"], load_settings(db).calendar_id),
                )
    except UniqueViolation:
        raise InputError("Someone else already has that login.") from None
    except ForeignKeyViolation:
        raise InputError("That login doesn't exist any more. Reload the page.") from None
    db.execute("DELETE FROM pay_employee_places WHERE employee_id = %s", (id,))
    for place, resident in places.items():
        db.execute("INSERT INTO pay_employee_places (employee_id, place, resident) VALUES (%s, %s, %s)", (id, place, resident))
    if not rate:
        return id
    now = rate_on(before, rate.starts) if before else None
    if not now or (now.kind, now.rate) != (rate.kind, rate.rate):
        paid = paid_through(db, id)
        if before and paid and rate.starts <= paid and not late:
            raise InputError(f"Time through {paid:%B %-d, %Y} is exported or paid, so new pay has to start after that.")
        if before and paid and rate.starts <= paid and now.kind != rate.kind:
            raise InputError(
                f"Pay through {paid:%B %-d, %Y} is exported or paid. A change between hourly pay and a salary has to start after that."
            )
        if rate.kind == "salary" and db.execute(
            "SELECT 1 FROM pay_shifts WHERE employee_id = %(id)s AND starts >= %(day)s LIMIT 1",
            {"id": id, "day": rate.starts},
        ).fetchone():
            raise InputError("There are hours on or after that day. Take them off the timecard before starting a salary.")
        db.execute(
            """
            INSERT INTO pay_rates (employee_id, starts, kind, rate) VALUES (%s, %s, %s, %s)
            ON CONFLICT (employee_id, starts) DO UPDATE SET kind = EXCLUDED.kind, rate = EXCLUDED.rate
            """,
            (id, rate.starts, rate.kind, rate.rate),
        )
    return id


def delete_employee(db: Connection, id: int) -> None:
    employee = find_employee(db, id)
    try:
        with db.transaction():
            db.execute("DELETE FROM pay_employees WHERE id = %s", (id,))
    except ForeignKeyViolation:
        raise InputError(f"{employee['name']} has been paid, or has exported time or travel expenses. Enter a last day instead.") from None


# Labor accounts


def load_labor(db: Connection) -> dict[int, dict]:
    return {row["id"]: row for row in db.execute("SELECT * FROM pay_labor ORDER BY code")}


def save_labor(
    db: Connection, id: int | None, code: str, name: str, direct: bool, active: bool, example: bool = False
) -> int:
    code, name = code.strip(), _name(name, "labor account", 30)
    if not (len(code) == 3 and code.isascii() and code.isdigit()):
        raise InputError("Give the labor account a code of three digits, such as 100.")
    before = load_labor(db).get(id) if id else None
    if id and not before:
        raise InputError("That labor account doesn't exist any more. Reload the page.")
    try:
        with db.transaction():
            if id:
                db.execute(
                    "UPDATE pay_labor SET code = %s, name = %s, direct = %s, active = %s WHERE id = %s",
                    (code, name, direct, active, id),
                )
                return id
            return db.execute(
                "INSERT INTO pay_labor (code, name, direct, active, example) VALUES (%s, %s, %s, %s, %s) RETURNING id",
                (code, name, direct, active, example),
            ).fetchone()["id"]
    except UniqueViolation:
        raise InputError("Another labor account already has that code or name.") from None


def delete_labor(db: Connection, id: int) -> None:
    try:
        with db.transaction():
            db.execute("DELETE FROM pay_labor WHERE id = %s", (id,))
    except ForeignKeyViolation:
        raise InputError("Employees or time use this labor account. Make it inactive instead.") from None


# Benefits and deductions


def load_plans(db: Connection, today: date | None = None) -> dict[int, dict]:
    """Every plan with its coverage levels, each with what it costs, newest first."""
    levels: dict[int, dict] = {}
    for row in db.execute("SELECT * FROM pay_plan_levels ORDER BY id"):
        levels[row["id"]] = row | {"costs": []}
    for row in db.execute("SELECT * FROM pay_plan_costs ORDER BY level_id, starts DESC"):
        levels[row.pop("level_id")]["costs"].append(row)
    rows = db.execute(
        """
        SELECT pay_plans.*, count(DISTINCT employee_id) FILTER (WHERE ends IS NULL OR ends >= %s) AS people
        FROM pay_plans LEFT JOIN pay_enrollments ON plan_id = pay_plans.id
        GROUP BY pay_plans.id ORDER BY name
        """,
        (today or date.today(),),
    )
    return {row["id"]: row | {"levels": [level for level in levels.values() if level["plan_id"] == row["id"]]} for row in rows}


def cost_on(level: dict, day: date) -> dict:
    """What a coverage level costs on a pay day. The first cost also counts for anything before it."""
    return next((cost for cost in level["costs"] if cost["starts"] <= day), level["costs"][-1])


@dataclass(frozen=True)
class Level:
    id: int | None
    name: str
    employee: Decimal
    employer: Decimal


PLAN_FIELDS = ("name", "kind", "annual_limit", "active", "provider", "cost_per", "on_w2")


def save_plan(
    db: Connection, id: int | None, name: str, kind: str, annual_limit: Decimal | None, active: bool, example: bool = False,
    provider: str = "", cost_per: str = "paycheck", on_w2: bool = False, levels: list[Level] | None = None,
    costs_from: date | None = None,
) -> int:  # fmt: skip
    """Without levels, those that are there stay."""
    name, provider = _name(name, "benefit or deduction", 30), " ".join(provider.split())
    if kind not in PLAN_KINDS:
        raise InputError("Choose what kind of benefit or deduction it is.")
    if annual_limit is not None and annual_limit <= 0:
        raise InputError("Leave the limit empty when there is none.")
    before = load_plans(db).get(id) if id else None
    if id and not before:
        raise InputError("That benefit doesn't exist any more. Reload the page.")
    on_checks = before and db.execute("SELECT 1 FROM pay_check_lines WHERE code = %s LIMIT 1", (f"plan:{id}",)).fetchone()
    if on_checks and kind != before["kind"]:
        raise InputError(f"{before['name']} is on paychecks, so its kind can't change. Add another one instead.")
    values = dict(zip(PLAN_FIELDS, (name, kind, annual_limit, active, provider, cost_per, on_w2 and kind == "health")))
    try:
        with db.transaction():
            if id:
                sets = ", ".join(f"{field} = %({field})s" for field in PLAN_FIELDS)
                db.execute(f"UPDATE pay_plans SET {sets} WHERE id = %(id)s", values | {"id": id})
            else:
                id = db.execute(
                    f"""
                    INSERT INTO pay_plans (example, {", ".join(PLAN_FIELDS)})
                    VALUES (%(example)s, {", ".join(f"%({field})s" for field in PLAN_FIELDS)}) RETURNING id
                    """,
                    values | {"example": example},
                ).fetchone()["id"]
    except UniqueViolation:
        raise InputError(f"There's already a benefit or deduction named {name}.") from None
    if levels is not None:
        _save_levels(db, id, before["levels"] if before else [], levels, costs_from or date.today())
    return id


def _save_levels(db: Connection, plan_id: int, before: list[dict], levels: list[Level], costs_from: date) -> None:
    known, names = {level["id"]: level for level in before}, [_name(level.name, "coverage level", 40) for level in levels]
    if len({name.lower() for name in names}) < len(names):
        raise InputError("Two coverage levels have the same name.")
    if any(level.id and level.id not in known for level in levels):
        raise InputError("That coverage level doesn't exist any more. Reload the page.")
    if any(not level.employee and not level.employer for level in levels):
        raise InputError("Enter what each coverage level costs the employee or the employer.")
    for id in known.keys() - {level.id for level in levels}:
        try:
            with db.transaction():
                db.execute("DELETE FROM pay_plan_levels WHERE id = %s", (id,))
        except ForeignKeyViolation:
            raise InputError(f"Employees have {known[id]['name']}. Give them another coverage level first.") from None
    # Out of the way first, so that two levels can swap names.
    db.execute("UPDATE pay_plan_levels SET name = 'level ' || id WHERE plan_id = %s", (plan_id,))
    for level, name in zip(levels, names):
        id = level.id
        if id:
            db.execute("UPDATE pay_plan_levels SET name = %s WHERE id = %s", (name, id))
            now = cost_on(known[id], costs_from)
            if (now["employee"], now["employer"]) == (level.employee, level.employer):
                continue
        else:
            id = db.execute(
                "INSERT INTO pay_plan_levels (plan_id, name) VALUES (%s, %s) RETURNING id", (plan_id, name)
            ).fetchone()["id"]
        db.execute(
            """
            INSERT INTO pay_plan_costs (level_id, starts, employee, employer) VALUES (%s, %s, %s, %s)
            ON CONFLICT (level_id, starts) DO UPDATE SET employee = EXCLUDED.employee, employer = EXCLUDED.employer
            """,
            (id, costs_from, level.employee, level.employer),
        )


def delete_plan(db: Connection, id: int) -> None:
    if db.execute("SELECT 1 FROM pay_check_lines WHERE code = %s LIMIT 1", (f"plan:{id}",)).fetchone():
        raise InputError("This is on paychecks, so it can't be deleted. Make it inactive instead.")
    try:
        with db.transaction():
            db.execute("DELETE FROM pay_plans WHERE id = %s", (id,))
            db.execute("DELETE FROM pay_accounts WHERE split_part(key, ':', 2) = %s AND key ~ '^(deduct|contrib|contribexp):'", (str(id),))
    except ForeignKeyViolation:
        raise InputError("Employees have this. Take it off them first, or make it inactive.") from None


def _per_paycheck(plan: dict, amount: Decimal, per_year: int) -> Decimal:
    return cents(amount * 12 / per_year) if plan["cost_per"] == "month" else amount


def _with_costs(plan: dict, row: dict, day: date, per_year: int) -> dict:
    """An enrollment with what its coverage level costs per paycheck, if it has one."""
    level = next((level for level in plan["levels"] if level["id"] == row["level_id"]), None)
    if not level:
        return row | {"level": None}
    cost = cost_on(level, day)
    return row | {
        "level": level["name"], "employee_unit": "amount", "employer_unit": "amount", "match_cap": ZERO,
        "employee_value": _per_paycheck(plan, cost["employee"], per_year),
        "employer_value": _per_paycheck(plan, cost["employer"], per_year),
    }  # fmt: skip


def load_enrollments(db: Connection, pay_day: date, per_year: int) -> dict[int, list[Enrollment]]:
    """What each employee has on a pay day, leaving out plans that are inactive."""
    plans, found = load_plans(db), {}
    for row in db.execute(
        """
        SELECT * FROM pay_enrollments WHERE starts <= %(day)s AND (ends IS NULL OR ends >= %(day)s) ORDER BY plan_id
        """,
        {"day": pay_day},
    ):
        plan = plans[row["plan_id"]]
        if not plan["active"]:
            continue
        row = _with_costs(plan, row, pay_day, per_year)
        limit = plan["annual_limit"] if row["annual_limit"] is None else row["annual_limit"]
        costs = {key: row[key] for key in ("employee_unit", "employee_value", "employer_unit", "employer_value", "match_cap")}
        found.setdefault(row["employee_id"], []).append(
            Enrollment(plan["id"], plan["name"], plan["kind"], **costs, annual_limit=limit)
        )
    return found


def enrollments_of(db: Connection, today: date, employee_id: int | None = None) -> list[dict]:
    """Enrollments with their costs per paycheck today, or when they start. Newest first within a plan."""
    plans, every, calendars = load_plans(db), every_settings(db), load_calendars_of(db)

    def per_year(employee_id: int) -> int:
        return every[calendar_on({"calendars": calendars[employee_id]}, today)].per_year

    where = "WHERE employee_id = %(id)s" if employee_id else ""
    rows = db.execute(
        f"""
        SELECT pay_enrollments.*, pay_employees.name AS employee FROM pay_enrollments
        JOIN pay_employees ON pay_employees.id = employee_id {where} ORDER BY pay_employees.name, starts DESC
        """,
        {"id": employee_id},
    ).fetchall()
    found = [
        _with_costs(plans[row["plan_id"]], row, max(today, row["starts"]), per_year(row["employee_id"]))
        | {"plan": plans[row["plan_id"]]["name"], "kind": plans[row["plan_id"]]["kind"], "active": plans[row["plan_id"]]["active"]}
        for row in rows
    ]
    return sorted(found, key=lambda row: row["plan"].lower())


ENROLLMENT_FIELDS = (
    "level_id", "employee_unit", "employee_value", "employer_unit", "employer_value", "match_cap", "annual_limit", "starts", "ends",
)  # fmt: skip


def save_enrollment(db: Connection, employee_id: int, plan_id: int, details: dict, id: int | None = None) -> None:
    """Enroll someone, or change an enrollment. A new one ends an earlier one of the same plan the day before."""
    employee, plan = find_employee(db, employee_id), load_plans(db).get(plan_id)
    if not plan:
        raise InputError("Choose a benefit or deduction.")
    details = {"level_id": None, "ends": None} | details
    details["starts"] = details.get("starts") or employee["hired"]
    if details["level_id"]:
        if details["level_id"] not in {level["id"] for level in plan["levels"]}:
            raise InputError("Choose a coverage level.")
        details |= {"employee_unit": "amount", "employee_value": ZERO, "employer_unit": "amount", "employer_value": ZERO, "match_cap": ZERO}
    elif not details["employee_value"] and not details["employer_value"]:
        raise InputError("Enter what the employee or the employer pays.")
    if details["employee_unit"] == "percent" and details["employee_value"] > 100:
        raise InputError("Enter a percentage up to 100.")
    if details["employer_unit"] == "percent" and details["employer_value"] > 100:
        raise InputError("Enter a percentage up to 100.")
    if details["employer_unit"] == "match" and details["employer_value"] and not 0 < details["match_cap"] <= 100:
        raise InputError("Enter up to which percentage of pay the employer matches.")
    starts, ends = details["starts"], details["ends"]
    if ends and ends < starts:
        raise InputError("The last pay day can't be before the first.")
    others = db.execute(
        "SELECT * FROM pay_enrollments WHERE employee_id = %s AND plan_id = %s ORDER BY starts", (employee_id, plan_id)
    ).fetchall()
    if id and id not in {row["id"] for row in others}:
        raise InputError("That enrollment doesn't exist any more. Reload the page.")
    if not id:
        # Entering it again for the same day changes it.
        id = next((row["id"] for row in others if row["starts"] == starts), None)
    for other in others:
        if other["id"] == id or (other["ends"] and other["ends"] < starts) or (ends and ends < other["starts"]):
            continue
        if id or other["starts"] >= starts:
            raise InputError(f"{employee['name']} has {plan['name']} from {other['starts']:%B %-d, %Y} already. Choose other dates.")
        db.execute("UPDATE pay_enrollments SET ends = %s WHERE id = %s", (starts - timedelta(days=1), other["id"]))
    values = {field: details[field] for field in ENROLLMENT_FIELDS} | {"employee_id": employee_id, "plan_id": plan_id, "id": id}
    if id:
        db.execute(f"UPDATE pay_enrollments SET {', '.join(f'{field} = %({field})s' for field in ENROLLMENT_FIELDS)} WHERE id = %(id)s", values)
    else:
        db.execute(
            f"""
            INSERT INTO pay_enrollments (employee_id, plan_id, {", ".join(ENROLLMENT_FIELDS)})
            VALUES (%(employee_id)s, %(plan_id)s, {", ".join(f"%({field})s" for field in ENROLLMENT_FIELDS)})
            """,
            values,
        )


def delete_enrollment(db: Connection, employee_id: int, id: int) -> None:
    db.execute("DELETE FROM pay_enrollments WHERE employee_id = %s AND id = %s", (employee_id, id))


# Other taxes, with one rate


def load_taxes(db: Connection) -> dict[int, dict]:
    """Every tax that an admin added, each with its rates by year, newest first."""
    taxes = {row["id"]: row | {"rates": []} for row in db.execute("SELECT * FROM pay_taxes ORDER BY state, name")}
    for row in db.execute("SELECT * FROM pay_tax_rates ORDER BY tax_id, year DESC"):
        taxes[row.pop("tax_id")]["rates"].append(row)
    return taxes


def taxes_for(taxes: dict[int, dict], state: str, year: int) -> list[LocalTax]:
    found = []
    for tax in taxes.values():
        rate = next((rate for rate in tax["rates"] if rate["year"] <= year), None)
        if tax["active"] and rate and rate["percent"] and tax["state"] in ("", state):
            found.append(LocalTax(tax["id"], tax["name"], tax["payer"], tax["base"], rate["percent"], rate["wage_cap"]))
    return found


def save_tax(
    db: Connection, id: int | None, details: dict, year: int, percent: Decimal, wage_cap: Decimal | None,
    example: bool = False,
) -> int:  # fmt: skip
    name = _name(details["name"], "tax", 30)
    values = (name, _state(details["state"]), details["payer"], details["base"], details["active"])
    if not 0 <= percent <= 100:
        raise InputError("Enter a rate from 0 to 100%.")
    if not 2000 <= year <= 2100:
        raise InputError("Enter the year that the rate starts in.")
    if wage_cap is not None and wage_cap <= 0:
        raise InputError("Leave the wage limit empty when there is none.")
    before = load_taxes(db).get(id) if id else None
    if id and not before:
        raise InputError("That tax doesn't exist any more. Reload the page.")
    if before and values[2:4] != (before["payer"], before["base"]) and _is_paid(db, id):
        raise InputError(f"{before['name']} is on paychecks, so who pays it and on which wages can't change.")
    try:
        with db.transaction():
            if id:
                db.execute(
                    "UPDATE pay_taxes SET name = %s, state = %s, payer = %s, base = %s, active = %s WHERE id = %s",
                    (*values, id),
                )
            else:
                id = db.execute(
                    """
                    INSERT INTO pay_taxes (name, state, payer, base, active, example)
                    VALUES (%s, %s, %s, %s, %s, %s) RETURNING id
                    """,
                    (*values, example),
                ).fetchone()["id"]
    except UniqueViolation:
        raise InputError(f"There's already a tax named {name}.") from None
    db.execute(
        """
        INSERT INTO pay_tax_rates (tax_id, year, percent, wage_cap) VALUES (%s, %s, %s, %s)
        ON CONFLICT (tax_id, year) DO UPDATE SET percent = EXCLUDED.percent, wage_cap = EXCLUDED.wage_cap
        """,
        (id, year, percent, wage_cap),
    )
    return id


def delete_tax(db: Connection, id: int) -> None:
    if _is_paid(db, id):
        raise InputError("This is on paychecks, so it can't be deleted. Make it inactive instead.")
    db.execute("DELETE FROM pay_taxes WHERE id = %s", (id,))
    db.execute("DELETE FROM pay_accounts WHERE key IN (%s, %s)", (f"taxpay:tax:{id}", f"taxexp:tax:{id}"))


def _is_paid(db: Connection, id: int) -> bool:
    row = db.execute("SELECT 1 FROM pay_check_lines WHERE code = %s LIMIT 1", (f"tax:{id}",)).fetchone()
    return row is not None
