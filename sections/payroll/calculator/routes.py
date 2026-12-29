"""The addresses that the calculator calls. Nothing here changes anything.

Pay is private: admins can start from any employee, and anyone else only from their own
record, once an admin has connected their login. Everyone can type numbers of their own.
"""

from collections.abc import Callable
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from psycopg import Connection
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from orinwon.access import Level, PageAccess, access_here
from orinwon.accounts import User
from orinwon.pages import InputError
from sections.accounting.ledger.routes import tidy
from sections.payroll.engine import people, places
from sections.payroll.engine.federal import FILINGS, W4
from sections.payroll.engine.paycheck import PLAN_KINDS, Enrollment
from sections.payroll.engine.periods import PER_YEAR
from sections.payroll.engine.places import Person
from sections.payroll.engine.routes import EmployeeTaxForm, read_hours, read_limit, read_positive

from . import estimate
from .estimate import EXTRA, HOURLY, Case, Hours

Name = Annotated[str, Field(max_length=200)]
Typed = Annotated[str, Field(max_length=40)]


class HoursForm(BaseModel):
    code: Literal[HOURLY]
    hours: Typed = ""
    rate: Typed = ""


class ExtraForm(BaseModel):
    code: Literal[EXTRA]
    amount: Typed = ""


class BenefitForm(BaseModel):
    # The plan of an employee, whose limit for the year counts what they put in already.
    plan_id: int | None = None
    name: Name
    kind: Literal[tuple(PLAN_KINDS)]
    employee_unit: Literal["amount", "percent"] = "amount"
    employee_value: Typed = ""
    employer_unit: Literal["amount", "percent", "match"] = "amount"
    employer_value: Typed = ""
    match_cap: Typed = ""
    annual_limit: Typed = ""


class CaseForm(EmployeeTaxForm):
    # Whose earlier paychecks of the year count.
    employee_id: int | None = None
    pay_day: date
    frequency: Literal[tuple(PER_YEAR)]
    kind: Literal["salary", "hourly"]
    salary: Typed = ""
    hours: Annotated[list[HoursForm], Field(max_length=20)] = []
    # Comes once, such as a bonus. The field named extra is what Form W-4 withholds on top.
    extra_pay: Annotated[list[ExtraForm], Field(max_length=20)] = []
    state: Annotated[str, Field(max_length=2)] = ""
    benefits: Annotated[list[BenefitForm], Field(max_length=40)] = []


def _enrollments(forms: list[BenefitForm]) -> list[Enrollment]:
    found: list[Enrollment] = []
    for number, form in enumerate(forms, 1):
        value = read_positive(form.employee_value, form.name)
        employer = read_positive(form.employer_value, form.name)
        if form.employee_unit == "percent" and value > 100:
            raise InputError(f"{form.name}: enter a percentage up to 100.")
        if not value and not employer:
            continue
        taken = {item.plan_id for item in found}
        # What someone typed in isn't a plan yet, and gets a number that no plan has.
        plan_id = form.plan_id if form.plan_id and form.plan_id > 0 and form.plan_id not in taken else -number
        found.append(Enrollment(
            plan_id, form.name, form.kind, form.employee_unit, value, form.employer_unit, employer,
            read_positive(form.match_cap, form.name), read_limit(form.annual_limit, form.name),
        ))  # fmt: skip
    return found


def read_case(form: CaseForm) -> Case:
    if form.state and form.state not in people.STATES:
        raise InputError("Choose a state.")
    local = places.built_in("local")
    if any(local.get(row.place, {}).get("state") != form.state.lower() for row in form.places):
        raise InputError("Choose cities and counties in the state you work in.")
    percent = read_limit(form.state_percent, "State rate")
    if percent is not None and percent > 100:
        raise InputError("State rate: enter a percentage up to 100.")
    hours = [
        Hours(row.code, read_hours(row.hours, "Hours", 0, 744) or estimate.ZERO, read_positive(row.rate, "Hourly rate", 4))
        for row in form.hours
    ] if form.kind == "hourly" else []  # fmt: skip
    if any(row.rate > 10_000 for row in hours):
        raise InputError("That is too much for an hour. Choose Salary for a year's pay.")
    return Case(
        form.pay_day, PER_YEAR[form.frequency], read_positive(form.salary, "Salary") if form.kind == "salary" else None, hours,
        [(row.code, read_positive(row.amount, "Extra pay")) for row in form.extra_pay],
        W4(
            form.filing, form.two_jobs, read_positive(form.credits, "Credits"), read_positive(form.other_income, "Other income"),
            read_positive(form.deductions, "Deductions"), read_positive(form.extra, "Extra withholding"), form.exempt,
        ),
        Person(
            form.state, form.filing, form.state_allowances, read_positive(form.state_extra, "Extra state withholding"), percent,
            form.state_exempt, tuple({row.place: row.resident for row in form.places}.items()),
        ),
        _enrollments(form.benefits),
    )  # fmt: skip


def make_routes(pool: ConnectionPool, signed_in: Callable) -> APIRouter:
    routes = APIRouter()
    SignedIn = Annotated[User, Depends(signed_in)]
    Here = Annotated[PageAccess, Depends(access_here)]

    def reading():
        with pool.connection() as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            yield db

    Reading = Annotated[Connection, Depends(reading, scope="function")]

    def my_id(db: Connection, user: User) -> int | None:
        row = db.execute("SELECT id FROM pay_employees WHERE user_id = %s", (user.id,)).fetchone()
        return row and row["id"]

    def check_access(db: Connection, user: User, access: PageAccess, employee_id: int) -> None:
        # The same answer for someone else as for nobody, so that nobody can find out who works here.
        if not access.may(Level.READ) and employee_id != my_id(db, user):
            raise HTTPException(403, "Only admins can see the pay of other people.")

    @routes.get("/basics")
    def basics(db: Reading, user: SignedIn, access: Here) -> dict:
        found = estimate.basics(db) | {
            "sees_everyone": access.may(Level.READ), "me": my_id(db, user), "states": people.STATES, "places": places.places(), "employees": [],
        }  # fmt: skip
        if access.may(Level.READ):
            today = date.today()
            found["employees"] = [
                {name: row[name] for name in ("id", "number", "name")}
                for row in people.load_employees(db).values()
                if row["ended"] is None or row["ended"] >= today
            ]
        return tidy(found)

    @routes.get("/employees/{id}")
    def employee(id: int, db: Reading, user: SignedIn, access: Here) -> dict:
        check_access(db, user, access, id)
        return tidy(estimate.of_employee(db, people.find_employee(db, id)))

    @routes.post("/calculate")
    def calculate(form: CaseForm, db: Reading, user: SignedIn, access: Here) -> dict:
        if form.employee_id is not None:
            check_access(db, user, access, form.employee_id)
        found = estimate.shown(estimate.work_out(db, read_case(form), form.employee_id))
        if not access.may(Level.READ):
            # The employer's own unemployment rate is for admins to enter.
            found["warnings"] = [warning for warning in found["warnings"] if "unemployment" not in warning]
        return tidy(found)

    return routes
