"""The addresses that Timekeeping and Payroll call. Both have all of them, because they share employees.

Pay is private: admins see everything, and anyone else only their own timecard and pay
statements and issued W-2s, once an admin has connected their login to an employee.
"""

from collections.abc import Callable
from datetime import date, datetime, time
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from psycopg import Connection
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from orinwon.accounts import User
from orinwon.pages import InputError
from sections.accounting.ledger import books, files
from sections.accounting.ledger.books import read_amount
from sections.accounting.ledger.routes import download, names_for, tidy

from . import corrections, example, irs_forms, leave, numbers, paytypes, people, places, posting, quarters, reports, runs, timecards, w2
from .federal import CREDIT_REDUCTIONS, FILINGS, YEARS, find_year
from .leave import Rule
from .paycheck import ADDITIONS, CODES, PLAN_KINDS, kind_of
from .people import Level
from .periods import Settings, check_first, load_settings, period_of, periods_around, save_settings

Name = Annotated[str, Field(max_length=200)]
Text = Annotated[str, Field(max_length=1000)]
Typed = Annotated[str, Field(max_length=40)]
Format = Literal["xlsx", "csv"]


class PunchForm(BaseModel):
    labor: int | None = None


class ShiftForm(BaseModel):
    labor_id: int
    starts: Annotated[str, Field(max_length=8)]
    stops: Annotated[str, Field(max_length=8)] = ""
    # Pay types that an admin chose, such as hazard pay.
    types: Annotated[list[int], Field(max_length=10)] = []


class TimeOffForm(BaseModel):
    code: Name
    hours: Typed


class DayForm(BaseModel):
    day: date
    shifts: Annotated[list[ShiftForm], Field(max_length=20)]
    time_off: Annotated[list[TimeOffForm], Field(max_length=5)] = []
    reason: Name = ""


class ApprovalForm(BaseModel):
    first: date
    approved: bool = True


class PeriodForm(BaseModel):
    first: date


class FiledForm(BaseModel):
    day: date
    reference: Name = ""


class DepositsForm(BaseModel):
    deposits: Literal["", "monthly", "semiweekly"]


class PlaceForm(BaseModel):
    place: Name
    resident: bool = True


class EmployeeTaxForm(BaseModel):
    """What payroll decides about someone. Everything else about them is changed in Populus."""

    filing: Literal[tuple(FILINGS)] = "single"
    two_jobs: bool = False
    credits: Typed = ""
    other_income: Typed = ""
    deductions: Typed = ""
    extra: Typed = ""
    exempt: bool = False
    state_allowances: Annotated[int, Field(ge=0, le=99)] = 0
    state_extra: Typed = ""
    state_percent: Typed = ""
    state_exempt: bool = False
    places: Annotated[list[PlaceForm], Field(max_length=10)] = []
    tip_code: Name = ""


class LaborForm(BaseModel):
    code: Name
    name: Name
    direct: bool = False
    active: bool = True


class LevelForm(BaseModel):
    id: int | None = None
    name: Name
    employee: Typed = ""
    employer: Typed = ""


class PlanForm(BaseModel):
    name: Name
    kind: Name
    annual_limit: Typed = ""
    active: bool = True
    provider: Name = ""
    cost_per: Literal["paycheck", "month"] = "paycheck"
    on_w2: bool = False
    levels: Annotated[list[LevelForm], Field(max_length=20)] | None = None
    costs_from: date | None = None


class EnrollmentForm(BaseModel):
    # Without an id it is a new one.
    id: int | None = None
    level_id: int | None = None
    starts: date | None = None
    ends: date | None = None
    employee_unit: Literal["amount", "percent"] = "amount"
    employee_value: Typed = ""
    employer_unit: Literal["amount", "percent", "match"] = "amount"
    employer_value: Typed = ""
    match_cap: Typed = ""
    annual_limit: Typed = ""


class StepForm(BaseModel):
    months: Annotated[int, Field(ge=1, le=leave.MOST_MONTHS)]
    hours: Typed


class RuleForm(BaseModel):
    starts: date
    method: Literal[leave.METHODS]
    hours: Typed = ""
    per_hours: Typed = "30"
    steps: Annotated[list[StepForm], Field(max_length=10)] = []
    most: Typed = ""
    carry: Typed = ""
    year_from: Literal["calendar", "hired"] = "calendar"
    prorate: bool = False
    wait_days: Annotated[int, Field(ge=0, le=365)] = 0
    below: bool = False


class LeaveTypeForm(BaseModel):
    name: Name
    paid: bool = True
    active: bool = True
    # Without one the type has no balance.
    rule: RuleForm | None = None


class PayTypeForm(BaseModel):
    name: Name
    kind: Literal[tuple(paytypes.KINDS)]
    ends: date | None = None
    starts: date
    how: Literal["percent", "amount", "times"]
    value: Typed
    automatic: bool = False
    weekdays: Annotated[list[Annotated[int, Field(ge=0, le=6)]], Field(max_length=7)] = []
    from_time: time | None = None
    to_time: time | None = None
    whole_shift: bool = False
    on_overtime: bool = True
    agreements: Annotated[list[int], Field(max_length=100)] = []


class AdjustmentForm(BaseModel):
    code: Name
    day: date
    how: Literal["add", "take", "set"]
    hours: Typed
    reason: Name


class GetsForm(BaseModel):
    code: Name
    gets: bool


class TaxForm(BaseModel):
    name: Name
    state: Annotated[str, Field(max_length=2)] = ""
    payer: Literal["employee", "employer"]
    base: Literal["income", "fica"]
    active: bool = True
    year: int
    percent: Typed
    wage_cap: Typed = ""


class FiguresForm(BaseModel):
    figures: dict
    source: Annotated[str, Field(max_length=500)]


class EmployerRateForm(BaseModel):
    year: int
    percent: Typed


class RunForm(BaseModel):
    kind: Literal["regular", "extra"]
    first: date | None = None
    pay_day: date


class PayDayForm(BaseModel):
    pay_day: date


class AdditionForm(BaseModel):
    employee_id: int
    code: Name
    amount: Typed
    memo: Name = ""
    tip_code: Name = ""


class EmployerForm(BaseModel):
    name: Name = ""
    ein: Annotated[str, Field(max_length=20)] = ""
    address: Text = ""
    states: Annotated[dict[Name, Name], Field(max_length=60)] = {}
    full_ssn: bool = False


class NumbersForm(BaseModel):
    employees: Annotated[list[int], Field(max_length=10_000)]


class IssueForm(BaseModel):
    employees: Annotated[list[int], Field(max_length=10_000)]


class EntryForm(BaseModel):
    box: Name
    label: Annotated[str, Field(max_length=40)] = ""
    amount: Typed


class ChoiceForm(BaseModel):
    online: bool


class LeaveOutForm(BaseModel):
    employee_id: int
    out: bool


class OwedForm(BaseModel):
    day: date
    reference: Name = ""
    amounts: Annotated[dict[int, Typed], Field(max_length=200)]


class AccountForm(BaseModel):
    key: Name
    account_id: int


class SettingsForm(BaseModel):
    frequency: Literal["weekly", "biweekly", "semimonthly", "monthly"]
    anchor: date
    pay_delay: Annotated[int, Field(ge=0, le=30)]
    week_start: Annotated[int, Field(ge=0, le=6)]
    rounding: Literal[0, 5, 6, 15]
    weekly_overtime: Typed
    daily_overtime: Typed = ""
    daily_double: Typed = ""
    seventh_day: bool = False
    bank_account_id: int | None = None


def read_positive(typed: str, what: str, places: int = 2) -> Decimal:
    value = read_amount(typed.replace("%", ""), what, places)
    if value < 0:
        raise InputError(f"{what}: enter a number that isn't below zero.")
    return value


def read_limit(typed: str, what: str, places: int = 2) -> Decimal | None:
    """An empty limit means that there is none."""
    return read_positive(typed, what, places) if typed.strip() else None


def read_hours(typed: str, what: str, least: int, most: int) -> Decimal | None:
    hours = read_limit(typed, what)
    if hours is not None and not least <= hours <= most:
        raise InputError(f"{what}: enter hours from {least} to {most}.")
    return hours


def make_routes(pool: ConnectionPool, signed_in: Callable) -> APIRouter:
    routes = APIRouter()
    SignedIn = Annotated[User, Depends(signed_in)]

    def reading():
        with pool.connection() as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            yield db

    def writing():
        with pool.connection() as db:
            # The ledger's lock also makes changes here wait for each other.
            books.lock(db)
            yield db

    def admin_only(user: SignedIn) -> None:
        if not user.is_admin:
            raise HTTPException(403, "Only admins can see and change everyone's time and pay.")

    Reading = Annotated[Connection, Depends(reading, scope="function")]
    Writing = Annotated[Connection, Depends(writing, scope="function")]
    admin = APIRouter(dependencies=[Depends(admin_only)])

    def my_employee(db: Connection, user: User) -> dict:
        row = db.execute("SELECT id FROM pay_employees WHERE user_id = %s", (user.id,)).fetchone()
        if not row:
            raise InputError("Your login isn't connected to an employee. An admin can do that in Populus, in the HR section.")
        return people.find_employee(db, row["id"])

    @routes.get("/basics")
    def basics(db: Reading, user: SignedIn) -> dict:
        """What every screen needs. People who aren't admins only get what is about themselves."""
        settings, today = load_settings(db), date.today()
        me = db.execute("SELECT id, name, labor_id FROM pay_employees WHERE user_id = %s", (user.id,)).fetchone()
        found = {
            "is_admin": user.is_admin,
            "me": me,
            "today": today,
            "company": books.load_settings(db)["company"],
            "periods": [vars(period) for period in periods_around(settings, today)],
            "codes": leave.pay_names(db),
            "time_off": [code for code, type in leave.load_types(db).items() if type["active"]],
            "additions": ADDITIONS,
            "labor": [
                {name: row[name] for name in ("id", "code", "name", "direct", "active")}
                for row in people.load_labor(db).values()
            ] if user.is_admin or me else [],
        }  # fmt: skip
        if user.is_admin:
            found |= {
                "settings": vars(settings),
                "states": people.STATES,
                "filings": FILINGS,
                "tip_codes": people.tip_codes(),
                "tips": [code for code, kind in CODES.items() if kind.tip],
                "plan_kinds": {key: name for key, (name, *_) in PLAN_KINDS.items()},
                "benefit_limits": benefit_limits(today.year),
                "employees": [
                    {name: row[name] for name in ("id", "number", "name", "ended", "tip_code")}
                    for row in people.load_employees(db).values()
                ],
                "is_empty": not db.execute(
                    "SELECT 1 FROM pay_employees UNION ALL SELECT 1 FROM pay_labor LIMIT 1"
                ).fetchone(),
                "has_example": example.exists(db),
            }
        return tidy(found)

    # My own time and pay

    @routes.get("/me")
    def my_card(db: Reading, user: SignedIn, request: Request, first: date | None = None) -> dict:
        employee, settings = my_employee(db, user), load_settings(db)
        period = check_first(settings, first) if first else period_of(settings, date.today())
        now = db.execute(
            """
            SELECT starts, pay_labor.name AS labor, labor_id FROM pay_shifts JOIN pay_labor ON pay_labor.id = labor_id
            WHERE employee_id = %s AND stops IS NULL
            """,
            (employee["id"],),
        ).fetchone()
        hourly = people.rate_on(employee, date.today()).kind == "hourly"
        card = timecards.timecard(db, settings, employee, period, names_for(user, request))
        return tidy({"now": now, "hourly": hourly, "card": card})

    @routes.post("/me/punch", status_code=204)
    def punch(form: PunchForm, db: Writing, user: SignedIn) -> None:
        timecards.punch(db, user.id, my_employee(db, user), form.labor, datetime.now())

    @routes.post("/me/approve", status_code=204)
    def approve_mine(form: ApprovalForm, db: Writing, user: SignedIn) -> None:
        timecards.approve(db, user.id, my_employee(db, user)["id"], form.first, "employee", form.approved)

    @routes.get("/me/leave")
    def my_leave(db: Reading, user: SignedIn) -> dict:
        return tidy(leave.of_person(db, my_employee(db, user), date.today(), {}, with_notes=False))

    @routes.get("/me/benefits")
    def my_benefits(db: Reading, user: SignedIn) -> list[dict]:
        today = date.today()
        rows = people.enrollments_of(db, today, load_settings(db).per_year, my_employee(db, user)["id"])
        return tidy([row for row in rows if row["active"] and (row["ends"] is None or row["ends"] >= today)])

    @routes.get("/me/pay")
    def my_pay(db: Reading, user: SignedIn) -> list[dict]:
        return tidy(runs.checks_for(db, my_employee(db, user)["id"]))

    @routes.get("/statements/{id}")
    def statement(id: int, db: Reading, user: SignedIn) -> dict:
        found = runs.statement(db, id)
        # The same answer for someone else's as for none, so that nobody can find out who is paid.
        if not found or not (user.is_admin or found["login"] == user.id):
            raise HTTPException(404, "That pay statement doesn't exist.")
        del found["login"]
        return tidy(found)

    # Forms W-2

    @routes.get("/me/w2s")
    def my_w2s(db: Reading, user: SignedIn) -> dict:
        return tidy(w2.mine(db, my_employee(db, user)["id"]))

    @routes.post("/me/w2-choice", status_code=204)
    def choose_w2(form: ChoiceForm, db: Writing, user: SignedIn) -> None:
        w2.choose(db, my_employee(db, user)["id"], form.online)

    @routes.get("/me/w2s/{year}")
    def my_w2(year: int, db: Reading, user: SignedIn, request: Request, response: Response) -> dict:
        id = my_employee(db, user)["id"]
        found = w2.given(db, year, id)
        if not found:
            raise HTTPException(404, "You don't have a W-2 for that year yet.")
        return tidy(with_number(db, request, response, id, found))

    def with_number(db: Connection, request: Request, response: Response, employee_id: int, found: dict) -> dict:
        """The W-2 as employees see it: with the full number, if the employer chose that."""
        if w2.employer(db)["full_ssn"] and (number := numbers.full(db, request.app.state.vault, [employee_id]).get(employee_id)):
            response.headers["Cache-Control"] = "no-store"
            for form in (found.get("form"), (found["issued"] or {}).get("form")):
                # An issued form with another number stays as it was issued.
                if form and form["employee"]["ssn"][-4:] == number[-4:]:
                    form["employee"] = form["employee"] | {"ssn": number}
        return found

    @admin.post("/numbers")
    def show_numbers(form: NumbersForm, db: Reading, request: Request, response: Response) -> dict[int, str]:
        """Full Social Security numbers, when an admin asks to see them."""
        response.headers["Cache-Control"] = "no-store"
        return numbers.full(db, request.app.state.vault, form.employees)

    @admin.get("/w2s")
    def list_w2s(db: Reading, year: int | None = None) -> dict:
        year = year or next(iter(w2.years(db)), date.today().year)
        find_year(year)
        return tidy(w2.overview(db, year, date.today()))

    @admin.get("/w2-file")
    def w2_file(year: int, db: Reading, request: Request, format: Format = "xlsx", full: bool = False) -> Response:
        find_year(year)
        everyone = numbers.full(db, request.app.state.vault, list(people.load_employees(db))) if full else {}
        return uncached(write(db, "Forms W-2", str(year), *w2.table(db, year, everyone), format))

    @admin.post("/employer", status_code=204)
    def save_employer(form: EmployerForm, db: Writing) -> None:
        w2.save_employer(db, **form.model_dump())

    @admin.get("/w2s/{year}/{employee}")
    def get_w2(year: int, employee: int, db: Reading, user: SignedIn, request: Request, response: Response) -> dict:
        find_year(year)
        found = w2.details(db, year, employee, names_for(user, request))
        if not found:
            raise HTTPException(404, f"Nobody paid them in {year}.")
        return tidy(with_number(db, request, response, employee, found))

    @admin.post("/w2s/{year}/issue")
    def issue_w2s(year: int, form: IssueForm, db: Writing, user: SignedIn) -> dict:
        return {"issued": w2.issue(db, user.id, year, form.employees)}

    @admin.post("/w2s/{year}/{employee}/withdraw", status_code=204)
    def withdraw_w2(year: int, employee: int, db: Writing) -> None:
        w2.withdraw(db, year, employee)

    @admin.post("/w2s/{year}/{employee}/entries", status_code=204)
    def add_w2_entry(year: int, employee: int, form: EntryForm, db: Writing, user: SignedIn) -> None:
        find_year(year)
        w2.add_entry(db, user.id, year, employee, form.box, form.label, read_positive(form.amount, "Amount"))

    @admin.post("/w2s/{year}/{employee}/entries/{entry}/delete", status_code=204)
    def delete_w2_entry(year: int, employee: int, entry: int, db: Writing) -> None:
        w2.delete_entry(db, year, employee, entry)

    # Quarterly returns

    def find_return(db: Connection, year: int, quarter: int, form: str) -> dict:
        found = quarters.find(db, quarters.read(year, quarter), form, date.today())
        if not found:
            raise HTTPException(404, "There is no such return for that quarter.")
        return found

    @admin.get("/quarters")
    def list_quarter(db: Reading, year: int | None = None, quarter: int | None = None) -> dict:
        today = date.today()
        # Until a quarter's returns are due, people come back for them.
        chosen = quarters.read(year, quarter) if year and quarter else quarters.newest(db, today)
        return tidy(quarters.overview(db, chosen, today))

    @admin.post("/deposits", status_code=204)
    def save_deposits(form: DepositsForm, db: Writing) -> None:
        db.execute("UPDATE pay_employer SET deposits = %s", (form.deposits,))

    @admin.get("/quarters/{year}/{quarter}/{form}")
    def get_return(year: int, quarter: int, form: str, db: Reading) -> dict:
        return tidy(find_return(db, year, quarter, form))

    @admin.post("/quarters/{year}/{quarter}/{form}/filed", status_code=204)
    def mark_filed(year: int, quarter: int, form: str, body: FiledForm, db: Writing, user: SignedIn) -> None:
        quarters.mark_filed(db, user.id, quarters.read(year, quarter), form, body.day, body.reference, date.today())

    @admin.post("/quarters/{year}/{quarter}/{form}/not-filed", status_code=204)
    def withdraw_filing(year: int, quarter: int, form: str, db: Writing) -> None:
        quarters.withdraw(db, quarters.read(year, quarter), form)

    @admin.get("/quarters/{year}/{quarter}/941/{name}.pdf")
    def return_pdf(year: int, quarter: int, name: Literal["form-941", "schedule-b"], db: Reading) -> Response:
        form = find_return(db, year, quarter, "941")
        if not form["has_pdf"]:
            raise InputError(f"The IRS form of {year} isn't built in. Copy the figures onto it.")
        content = irs_forms.form_941(form) if name == "form-941" else irs_forms.schedule_b(form)
        disposition = f'inline; filename="{name} {year} Q{quarter}.pdf"'
        return Response(content, media_type="application/pdf", headers={"Content-Disposition": disposition})

    @admin.get("/quarters/{year}/{quarter}/{form}/wages")
    def wage_list(
        year: int, quarter: int, form: str, db: Reading, request: Request, format: Format = "xlsx", full: bool = False
    ) -> Response:
        found = find_return(db, year, quarter, form)
        if form == "941":
            raise HTTPException(404, "Form 941 has no list of wages.")
        shown = numbers.full(db, request.app.state.vault, [row["employee_id"] for row in found["rows"]]) if full else {}
        return uncached(write(db, f"{found['title']} wages", found["name"], *quarters.table(found, shown), format))

    # Timecards

    @admin.get("/timecards")
    def list_timecards(first: date, db: Reading, request: Request, user: SignedIn) -> dict:
        settings = load_settings(db)
        period = check_first(settings, first)
        export = timecards.find_export(db, first)
        ready = {"problems": [], "entry": []} if export else timecards.preview_export(db, first, date.today())
        return tidy(
            {
                "period": vars(period),
                "rows": timecards.overview(db, settings, period),
                "problems": ready["problems"],
                "preview": ready["entry"],
                "waiting": corrections.waiting(db, settings, period),
                "corrected": corrections.posted(db, first, names_for(user, request)),
                "export": export
                and {
                    "at": export["at"],
                    "who": names_for(user, request).get(export["user_id"], "Someone who has left"),
                    "entry": posting.entry_of(db, export["transaction_id"]),
                    "lines": posting.posted_lines(db, export["transaction_id"]) if export["transaction_id"] else [],
                },
            }
        )

    @admin.get("/timecards/{employee}")
    def get_timecard(employee: int, first: date, db: Reading, request: Request, user: SignedIn) -> dict:
        settings = load_settings(db)
        found = people.find_employee(db, employee)
        return tidy(timecards.timecard(db, settings, found, check_first(settings, first), names_for(user, request)))

    @admin.post("/timecards/{employee}/day", status_code=204)
    def save_day(employee: int, form: DayForm, db: Writing, user: SignedIn) -> None:
        time_off = [{"code": entry.code, "hours": read_positive(entry.hours, "Time off")} for entry in form.time_off]
        shifts = [shift.model_dump() for shift in form.shifts]
        timecards.save_day(db, user.id, employee, form.day, shifts, time_off, form.reason)

    @admin.post("/timecards/{employee}/approve", status_code=204)
    def approve(employee: int, form: ApprovalForm, db: Writing, user: SignedIn) -> None:
        people.find_employee(db, employee)
        timecards.approve(db, user.id, employee, form.first, "manager", form.approved)

    @admin.post("/approve-all")
    def approve_all(form: PeriodForm, db: Writing, user: SignedIn) -> dict:
        return {"approved": timecards.approve_all(db, user.id, form.first)}

    @admin.post("/exports")
    def export(form: PeriodForm, db: Writing, user: SignedIn) -> dict:
        return timecards.export(db, user.id, form.first, date.today())

    @admin.post("/exports/undo", status_code=204)
    def undo_export(form: PeriodForm, db: Writing, user: SignedIn) -> None:
        timecards.undo_export(db, user.id, form.first)

    @admin.post("/corrections")
    def post_corrections(form: PeriodForm, db: Writing, user: SignedIn) -> dict:
        return corrections.post(db, user.id, form.first, date.today())

    @admin.get("/corrections")
    def list_corrections(db: Reading, user: SignedIn, request: Request) -> list[dict]:
        return tidy(corrections.everything(db, names_for(user, request)))

    @admin.get("/corrections/file")
    def corrections_file(db: Reading, user: SignedIn, request: Request, format: Format = "xlsx") -> Response:
        header = ["Employee", "Number", "Day", "Before", "After", "Reason", "Corrected by", "Corrected on", "Journal entry", "Paid in"]
        rows = [
            ([row["name"], str(row["number"]), row["day"], row["before"], row["after"], row["reason"], row["who"],
              row["at"].date(), row["entry"]["label"] if row["entry"] else "", ", ".join(row["runs"])], 0, False)
            for row in corrections.everything(db, names_for(user, request))
        ]  # fmt: skip
        return write(db, "Time corrections", f"{date.today():%B %-d, %Y}", header, rows, format)

    @admin.get("/exports/file")
    def export_file(first: date, db: Reading, format: Format = "xlsx") -> Response:
        names = leave.pay_names(db)
        rows = [
            ([row["name"], str(row["number"]), f"{row['labor_code']} {row['labor']}", names.get(row["code"], row["code"]),
              (Decimal(row["minutes"]) / 60).quantize(Decimal("0.01")),
              row["rate"] * kind_of(row["code"]).times, row["amount"],
              f"Correction of {row['at']:%B %-d, %Y}" if row["correction"] else "Export"], 0, False)
            for row in timecards.exported_lines(db, first)
        ]  # fmt: skip
        header = ["Employee", "Number", "Labor account", "Kind of pay", "Hours", "Rate", "Amount", "From"]
        period = check_first(load_settings(db), first)
        return write(db, "Time", posting.span(period.first, period.last), header, rows, format)

    def write(db: Connection, title: str, period: str, header: list[str], rows: list, format: str) -> Response:
        if format == "csv":
            content = files.write_csv(header, rows)
        else:
            content = files.write_excel(books.load_settings(db)["company"], title, period, header, rows)
        return download(content, f"{title} {period}", format)

    def uncached(response: Response) -> Response:
        response.headers["Cache-Control"] = "no-store"
        return response

    # Leave

    def read_rule(form: RuleForm | None) -> Rule | None:
        if not form:
            return None
        steps = tuple((step.months, read_positive(step.hours, "Hours after months of work")) for step in form.steps)
        earns = form.method != "none"
        return Rule(
            form.starts, form.method, read_positive(form.hours, "Hours earned") if earns else Decimal(0),
            read_positive(form.per_hours, "Hours worked") if form.method == "hours" else Decimal(30), steps if earns else (),
            read_limit(form.most, "Most hours"), read_limit(form.carry, "Hours that carry over"), form.year_from,
            form.prorate and form.method == "year", form.wait_days, form.below,
        )  # fmt: skip

    @admin.get("/leave")
    def list_leave(db: Reading, user: SignedIn, request: Request) -> dict:
        return tidy(leave.overview(db, date.today(), names_for(user, request)))

    @admin.get("/leave/file")
    def leave_file(db: Reading, format: Format = "xlsx") -> Response:
        today = date.today()
        return write(db, "Leave balances", f"{today:%B %-d, %Y}", *leave.table(db, today), format)

    @admin.post("/leave/types")
    def add_leave_type(form: LeaveTypeForm, db: Writing, user: SignedIn) -> dict:
        return {"code": leave.save_type(db, user.id, None, form.name, form.paid, form.active, read_rule(form.rule))}

    @admin.post("/leave/types/{code}")
    def change_leave_type(code: str, form: LeaveTypeForm, db: Writing, user: SignedIn) -> dict:
        return {"code": leave.save_type(db, user.id, code, form.name, form.paid, form.active, read_rule(form.rule))}

    @admin.post("/leave/types/{code}/delete", status_code=204)
    def delete_leave_type(code: str, db: Writing, user: SignedIn) -> None:
        leave.delete_type(db, user.id, code)

    @admin.get("/leave/people/{id}")
    def get_leave(id: int, db: Reading, user: SignedIn, request: Request) -> dict:
        return tidy(leave.of_person(db, people.find_employee(db, id), date.today(), names_for(user, request)))

    @admin.post("/leave/people/{id}/adjust", status_code=204)
    def adjust_leave(id: int, form: AdjustmentForm, db: Writing, user: SignedIn) -> None:
        hours = read_positive(form.hours, "Hours")
        leave.adjust(db, user.id, id, form.code, form.day, form.how, hours, form.reason, date.today())

    @admin.post("/leave/people/{id}/types", status_code=204)
    def set_leave_type(id: int, form: GetsForm, db: Writing, user: SignedIn) -> None:
        leave.set_gets(db, user.id, id, form.code, form.gets)

    # Pay types

    @admin.get("/pay-types")
    def list_pay_types(db: Reading, user: SignedIn, request: Request) -> dict:
        return tidy(paytypes.overview(db, date.today(), names_for(user, request)))

    def save_pay_type(db: Connection, user: User, id: int | None, form: PayTypeForm) -> dict:
        rule = paytypes.Rule(
            form.starts, form.how, read_positive(form.value, "Pays", 4), form.automatic, tuple(form.weekdays), form.from_time,
            form.to_time, form.whole_shift, form.on_overtime, tuple(form.agreements),
        )  # fmt: skip
        return {"id": paytypes.save(db, user.id, id, form.name, form.kind, form.ends, rule)}

    @admin.post("/pay-types")
    def add_pay_type(form: PayTypeForm, db: Writing, user: SignedIn) -> dict:
        return save_pay_type(db, user, None, form)

    @admin.post("/pay-types/{id}")
    def change_pay_type(id: int, form: PayTypeForm, db: Writing, user: SignedIn) -> dict:
        return save_pay_type(db, user, id, form)

    @admin.post("/pay-types/{id}/delete", status_code=204)
    def delete_pay_type(id: int, db: Writing, user: SignedIn) -> None:
        paytypes.delete(db, user.id, id)

    # Employees

    @admin.get("/employees")
    def list_employees(db: Reading) -> list[dict]:
        labor, today = people.load_labor(db), date.today()
        titles = {row["employee_id"]: row["job_title"] for row in db.execute("SELECT employee_id, job_title FROM hr_people")}
        rows = []
        for employee in people.load_employees(db).values():
            rate = people.rate_on(employee, today)
            names = ("id", "number", "name", "email", "state", "hired", "ended")
            rows.append(
                {name: employee[name] for name in names}
                | {"job_title": titles[employee["id"]], "labor": labor[employee["labor_id"]]["name"], "pay_kind": rate.kind, "pay_rate": rate.rate}
            )
        return tidy(rows)

    @admin.get("/employees/{id}")
    def get_employee(id: int, db: Reading) -> dict:
        employee = people.find_employee(db, id)
        return tidy(
            employee
            | {
                "rates": [vars(rate) for rate in employee["rates"]],
                "enrollments": people.enrollments_of(db, date.today(), load_settings(db).per_year, id),
                "checks": runs.checks_for(db, id),
            }
        )

    @admin.post("/employees/{id}", status_code=204)
    def change_taxes(id: int, form: EmployeeTaxForm, db: Writing, user: SignedIn) -> None:
        details = form.model_dump()
        for name, what in (
            ("credits", "Credits"), ("other_income", "Other income"), ("deductions", "Deductions"),
            ("extra", "Extra withholding"), ("state_extra", "Extra state withholding"),
        ):  # fmt: skip
            details[name] = read_positive(details[name], what)
        details["state_percent"] = read_limit(form.state_percent, "State rate")
        people.save_taxes(db, user.id, id, details, date.today())

    @admin.post("/employees/{id}/plans/{plan}", status_code=204)
    def save_enrollment(id: int, plan: int, form: EnrollmentForm, db: Writing) -> None:
        people.save_enrollment(db, id, plan, {
            "employee_unit": form.employee_unit,
            "employee_value": read_positive(form.employee_value, "Employee pays"),
            "employer_unit": form.employer_unit,
            "employer_value": read_positive(form.employer_value, "Employer pays"),
            "match_cap": read_positive(form.match_cap, "Up to"),
            "annual_limit": read_limit(form.annual_limit, "Limit"),
            "level_id": form.level_id,
            "starts": form.starts,
            "ends": form.ends,
        }, form.id)  # fmt: skip

    @admin.post("/employees/{id}/enrollments/{enrollment}/delete", status_code=204)
    def delete_enrollment(id: int, enrollment: int, db: Writing) -> None:
        people.delete_enrollment(db, id, enrollment)

    # Labor accounts

    @admin.post("/labor")
    def add_labor(form: LaborForm, db: Writing) -> dict:
        return {"id": people.save_labor(db, None, **form.model_dump())}

    @admin.post("/labor/{id}")
    def save_labor(id: int, form: LaborForm, db: Writing) -> dict:
        return {"id": people.save_labor(db, id, **form.model_dump())}

    @admin.post("/labor/{id}/delete", status_code=204)
    def delete_labor(id: int, db: Writing) -> None:
        people.delete_labor(db, id)

    # Benefits, deductions and taxes

    def benefit_limits(year: int) -> dict:
        """What the law allows, for this year and the next if it is known."""
        names = ("retirement_limit", "fsa_limit", "dependent_care_limit", "hsa_self_limit", "hsa_family_limit")
        return {one: {name: getattr(YEARS[one], name) for name in names} for one in (year, year + 1) if one in YEARS}

    @admin.get("/plans")
    def list_plans(db: Reading) -> list[dict]:
        today = date.today()
        enrolled = people.enrollments_of(db, today, load_settings(db).per_year)
        return tidy(
            [
                plan | {"enrolled": [row for row in enrolled if row["plan_id"] == plan["id"]]}
                for plan in people.load_plans(db, today).values()
            ]
        )

    def save_plan(db: Connection, id: int | None, form: PlanForm) -> dict:
        limit = read_limit(form.annual_limit, "Limit")
        levels = None if form.levels is None else [
            Level(row.id, row.name, read_positive(row.employee, "Employee pays"), read_positive(row.employer, "Employer pays"))
            for row in form.levels
        ]  # fmt: skip
        return {
            "id": people.save_plan(
                db, id, form.name, form.kind, limit, form.active, provider=form.provider, cost_per=form.cost_per,
                on_w2=form.on_w2, levels=levels, costs_from=form.costs_from,
            )
        }  # fmt: skip

    @admin.post("/plans")
    def add_plan(form: PlanForm, db: Writing) -> dict:
        return save_plan(db, None, form)

    @admin.post("/plans/{id}")
    def change_plan(id: int, form: PlanForm, db: Writing) -> dict:
        return save_plan(db, id, form)

    @admin.post("/plans/{id}/delete", status_code=204)
    def delete_plan(id: int, db: Writing) -> None:
        people.delete_plan(db, id)

    @admin.get("/taxes")
    def list_taxes(db: Reading) -> dict:
        names = (
            "social_security_cap", "social_security", "medicare", "extra_medicare", "extra_medicare_from", "unemployment",
            "unemployment_cap", "supplemental", "retirement_limit", "fsa_limit", "dependent_care_limit", "hsa_self_limit",
            "hsa_family_limit",
        )  # fmt: skip
        federal = [{"year": number} | {name: getattr(year, name) for name in names} for number, year in YEARS.items()]
        rates: dict[str, list] = {}
        for row in db.execute("SELECT * FROM pay_state_rates ORDER BY state, year DESC"):
            rates.setdefault(row["state"], []).append(row)
        return tidy({
            "federal": federal, "local": list(people.load_taxes(db).values()), "places": places.places(), "rates": rates,
            "reductions": CREDIT_REDUCTIONS,
            "states_used": sorted({person["state"] for person in people.load_employees(db).values() if person["state"]}),
        })  # fmt: skip

    @admin.get("/places")
    def list_places(_: Reading) -> list[dict]:
        return places.places()

    @admin.get("/tax-figures/{place}/{year}")
    def get_figures(place: str, year: int, db: Reading, user: SignedIn, request: Request) -> dict:
        found, names = places.describe(db, place, year), names_for(user, request)
        for topic in found["topics"]:
            if topic["changed"]:
                topic["changed"]["by"] = names.get(topic["changed"].pop("user_id"), "Someone")
        return tidy(found)

    @admin.post("/tax-figures/{place}/{topic}/{year}", status_code=204)
    def save_figures(place: str, topic: str, year: int, form: FiguresForm, db: Writing, user: SignedIn) -> None:
        places.save_figures(db, user.id, place, topic, year, form.figures, form.source)

    @admin.post("/tax-figures/{place}/{topic}/{year}/reset", status_code=204)
    def reset_figures(place: str, topic: str, year: int, db: Writing) -> None:
        places.reset_figures(db, place, topic, year)

    @admin.post("/state-rates/{state}", status_code=204)
    def save_state_rate(state: str, form: EmployerRateForm, db: Writing) -> None:
        percent = read_positive(form.percent, "Rate", 4) if form.percent.strip() else None
        places.save_employer_rate(db, state, form.year, percent)

    def save_tax(db: Connection, id: int | None, form: TaxForm) -> dict:
        percent, cap = read_positive(form.percent, "Rate", 4), read_limit(form.wage_cap, "Wage limit")
        return {"id": people.save_tax(db, id, form.model_dump(), form.year, percent, cap)}

    @admin.post("/taxes")
    def add_tax(form: TaxForm, db: Writing) -> dict:
        return save_tax(db, None, form)

    @admin.post("/taxes/{id}")
    def change_tax(id: int, form: TaxForm, db: Writing) -> dict:
        return save_tax(db, id, form)

    @admin.post("/taxes/{id}/delete", status_code=204)
    def delete_tax(id: int, db: Writing) -> None:
        people.delete_tax(db, id)

    # Pay runs

    @admin.get("/runs")
    def list_runs(db: Reading) -> list[dict]:
        return tidy(runs.all_runs(db))

    @admin.post("/runs")
    def start_run(form: RunForm, db: Writing, user: SignedIn) -> dict:
        return {"id": runs.start(db, user.id, form.kind, form.first, form.pay_day)}

    @admin.get("/runs/{id}")
    def get_run(id: int, db: Reading) -> dict:
        return tidy(runs.details(db, id))

    @admin.post("/runs/{id}/pay-day", status_code=204)
    def set_pay_day(id: int, form: PayDayForm, db: Writing) -> None:
        runs.set_pay_day(db, id, form.pay_day)

    @admin.post("/runs/{id}/additions", status_code=204)
    def add_to_run(id: int, form: AdditionForm, db: Writing) -> None:
        runs.add(db, id, form.employee_id, form.code, read_positive(form.amount, "Amount"), form.memo.strip(), form.tip_code)

    @admin.post("/runs/{id}/additions/{addition}/delete", status_code=204)
    def remove_from_run(id: int, addition: int, db: Writing) -> None:
        runs.remove_addition(db, id, addition)

    @admin.post("/runs/{id}/leave-out", status_code=204)
    def leave_out(id: int, form: LeaveOutForm, db: Writing) -> None:
        people.find_employee(db, form.employee_id)
        runs.leave_out(db, id, form.employee_id, form.out)

    @admin.post("/runs/{id}/finish")
    def finish_run(id: int, db: Writing, user: SignedIn) -> dict:
        return runs.finish(db, user.id, id)

    @admin.post("/runs/{id}/void", status_code=204)
    def void_run(id: int, db: Writing, user: SignedIn) -> None:
        runs.void(db, user.id, id)

    @admin.post("/runs/{id}/delete", status_code=204)
    def delete_run(id: int, db: Writing) -> None:
        runs.delete(db, id)

    # What payroll owes, and the accounts it posts to

    @admin.get("/owed")
    def list_owed(db: Reading) -> list[dict]:
        return tidy(posting.owed(db))

    @admin.post("/owed")
    def pay_owed(form: OwedForm, db: Writing, user: SignedIn) -> dict:
        amounts = {id: read_positive(typed, "Amount") for id, typed in form.amounts.items() if typed.strip()}
        return {"id": posting.pay_owed(db, user.id, form.day, amounts, form.reference.strip())}

    @admin.get("/accounts")
    def list_accounts(db: Reading) -> dict:
        accounts = [
            {name: getattr(account, name) for name in ("id", "number", "name", "type")}
            for account in posting.load_accounts(db).values()
            if account.active and not account.role
        ]
        return {"mapped": posting.mapped(db), "accounts": accounts}

    @admin.post("/accounts", status_code=204)
    def remap(form: AccountForm, db: Writing) -> None:
        posting.remap(db, form.key, form.account_id)

    # Reports

    def make_report(db: Connection, name: str, first: date, last: date) -> reports.Report:
        if last < first:
            raise InputError("The last day can't be before the first.")
        return reports.REPORTS[name](db, first, last)

    ReportName = Literal[tuple(reports.REPORTS)]

    @admin.get("/reports/{name}")
    def report(name: ReportName, first: date, last: date, db: Reading) -> dict:
        return tidy(vars(make_report(db, name, first, last)))

    @admin.get("/reports/{name}/export")
    def export_report(name: ReportName, first: date, last: date, db: Reading, format: Format = "xlsx") -> Response:
        found = make_report(db, name, first, last)
        rows = [(row, 0, False) for row in found.rows] + ([(found.total, 0, True)] if found.total else [])
        return write(db, found.title, posting.span(first, last), found.columns, rows, format)

    # Setup

    @admin.post("/settings", status_code=204)
    def change_settings(form: SettingsForm, db: Writing) -> None:
        details = form.model_dump()
        details["weekly_overtime"] = read_hours(form.weekly_overtime, "Weekly overtime", 1, 168)
        if details["weekly_overtime"] is None:
            raise InputError("Enter after how many hours a week overtime starts, such as 40.")
        details["daily_overtime"] = read_hours(form.daily_overtime, "Daily overtime", 1, 24)
        details["daily_double"] = read_hours(form.daily_double, "Double time", 1, 24)
        save_settings(db, Settings(**details))

    @admin.post("/example", status_code=204)
    def add_example(db: Writing, user: SignedIn) -> None:
        example.add(db, user.id, date.today())

    @admin.post("/example/remove", status_code=204)
    def remove_example(db: Writing) -> None:
        example.remove(db)

    routes.include_router(admin)
    return routes
