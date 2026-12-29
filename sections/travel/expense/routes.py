"""The addresses that the Travel & Expense screen calls. Who may see and do what is decided in forms.Viewer."""

import json
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from urllib.parse import unquote

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from psycopg import Connection
from psycopg.errors import UniqueViolation
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from orinwon.access import Level, PageAccess, access_here
from orinwon.accounts import User
from orinwon.pages import InputError
from sections.accounting.ledger import books
from sections.accounting.ledger.chart import load_accounts
from sections.accounting.ledger.routes import names_for, tidy
from sections.hr.populus.documents import MEDIA, _ending, _file_name
from sections.hr.populus.routes import send_file, uploaded
from sections.payroll.engine.routes import read_limit, read_positive

from . import costs, expenses, files, forms
from .forms import SPENDING, Viewer

Name = Annotated[str, Field(max_length=200)]
Text = Annotated[str, Field(max_length=2000)]
Typed = Annotated[str, Field(max_length=40)]


class FormForm(BaseModel):
    title: Name
    purpose: Text = ""
    starts: date | None = None
    ends: date | None = None
    employee: int | None = None
    trip: int | None = None


class DecisionForm(BaseModel):
    version: int
    approve: bool = True
    note: Text = ""


class ExpenseForm(BaseModel):
    form: int | None = None
    employee: int | None = None
    category: int
    day: date
    merchant: Name = ""
    city: Name = ""
    note: Text = ""
    amount: Typed = ""
    currency: Typed = "USD"
    exchange: Typed = ""
    miles: Typed = ""
    paid_by: Literal["employee", "card"] = "employee"


class MoveForm(BaseModel):
    expenses: Annotated[list[int], Field(max_length=500)]
    form: int | None


class CostForm(BaseModel):
    category: int
    vendor: Name = ""
    note: Text = ""
    amount: Typed = ""


class SettingsForm(BaseModel):
    receipt_from: Typed
    late_days: Annotated[int, Field(ge=1, le=3650)]
    quote_from: Typed
    card_account_id: int | None


class CategoryForm(BaseModel):
    name: Name
    account_id: int | None
    most: Typed = ""
    active: bool = True


class MileageForm(BaseModel):
    starts: date
    rate: Typed


def make_routes(pool: ConnectionPool, signed_in: Callable) -> APIRouter:
    routes = APIRouter()
    SignedIn = Annotated[User, Depends(signed_in)]
    Here = Annotated[PageAccess, Depends(access_here)]
    Content = Annotated[bytes, Depends(uploaded)]

    def reading():
        with pool.connection() as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            yield db

    def writing():
        with pool.connection() as db:
            books.lock(db)
            yield db

    Reading = Annotated[Connection, Depends(reading, scope="function")]
    Writing = Annotated[Connection, Depends(writing, scope="function")]

    def viewer(user: SignedIn, here: Here) -> Viewer:
        with pool.connection() as db:
            return forms.viewer(db, user, here)

    Who = Annotated[Viewer, Depends(viewer)]

    def private(value: object, response: Response) -> object:
        response.headers["Cache-Control"] = "no-store"
        return tidy(value)

    @routes.get("/basics")
    def get_basics(db: Reading, who: Who) -> dict:
        settings = db.execute("SELECT receipt_from, quote_from, late_days FROM travel_settings").fetchone()
        helps = who.full("report") or who.full("trip")
        return tidy({
            "today": date.today(), "me": who.employee, "company": books.load_settings(db)["company"], "settings": settings,
            "categories": db.execute("SELECT id, name, kind, most, active FROM travel_categories ORDER BY id").fetchall(),
            "mileage": db.execute("SELECT starts, rate FROM travel_mileage ORDER BY starts DESC").fetchall(),
            "file_types": ",".join(f".{one}" for one in MEDIA),
            # Someone with full access can start a trip or report for anyone.
            "employees": db.execute(
                "SELECT id, name FROM pay_employees WHERE ended IS NULL OR ended >= current_date ORDER BY lower(name)"
            ).fetchall() if helps else [],
        })  # fmt: skip

    @routes.get("/home")
    def get_home(db: Reading, who: Who, response: Response) -> dict:
        return private({
            "reports": [row for row in forms.listed(db, who, "report", False) if row["status"] != "paid"][:10],
            "trips": forms.listed(db, who, "trip", False)[:10],
            "expenses": expenses.waiting(db, who.employee, date.today()),
            "approvals": forms.to_decide(db, who),
        }, response)  # fmt: skip

    @routes.get("/approvals")
    def get_approvals(db: Reading, who: Who, response: Response) -> dict:
        return private({"waiting": forms.to_decide(db, who), "done": forms.decided(db, who)}, response)

    # Trips and reports

    @routes.get("/forms")
    def list_forms(kind: Literal["report", "trip"], db: Reading, who: Who, response: Response, everyone: bool = False) -> list[dict]:
        return private(forms.listed(db, who, kind, everyone), response)

    @routes.get("/forms/{id}")
    def get_form(id: int, db: Reading, who: Who, user: SignedIn, request: Request, response: Response) -> dict:
        return private(forms.detail(db, who, id, names_for(user, request), date.today()), response)

    @routes.post("/forms/new/{kind}")
    def add_form(kind: Literal["report", "trip"], form: FormForm, db: Writing, who: Who) -> dict:
        return {"id": forms.save(db, who, None, kind, form.title, form.purpose, form.starts, form.ends, form.employee, form.trip)}

    @routes.post("/forms/{id}")
    def save_form(id: int, form: FormForm, db: Writing, who: Who) -> dict:
        kind = forms.find(db, who, id)["kind"]
        return {"id": forms.save(db, who, id, kind, form.title, form.purpose, form.starts, form.ends)}

    @routes.post("/forms/{id}/delete", status_code=204)
    def delete_form(id: int, db: Writing, who: Who) -> None:
        forms.delete(db, who, id)

    @routes.post("/forms/{id}/submit", status_code=204)
    def submit(id: int, db: Writing, who: Who) -> None:
        forms.submit(db, who, id, date.today())

    @routes.post("/forms/{id}/take-back", status_code=204)
    def take_back(id: int, db: Writing, who: Who) -> None:
        forms.take_back(db, who, id)

    @routes.post("/forms/{id}/decide", status_code=204)
    def decide(id: int, form: DecisionForm, db: Writing, who: Who) -> None:
        forms.decide(db, who, id, form.version, form.approve, form.note, date.today())

    @routes.post("/forms/{id}/undo", status_code=204)
    def undo(id: int, form: DecisionForm, db: Writing, who: Who) -> None:
        forms.undo(db, who, id, form.version, form.note)

    # Expenses

    def my_expense(db: Connection, who: Viewer, id: int) -> dict:
        """One that they can change now."""
        row = expenses.find(db, id)
        if not (who.owns(row) or who.full("report")):
            raise InputError("That expense doesn't exist, or you don't have access to it.")
        if row["form_id"]:
            forms.find_mine(db, who, row["form_id"], "report")
        return row

    @routes.post("/expenses")
    @routes.post("/expenses/{id}")
    def save_expense(form: ExpenseForm, db: Writing, who: Who, id: int | None = None) -> dict:
        before = my_expense(db, who, id) if id else None
        report = forms.find_mine(db, who, form.form, "report") if form.form else None
        employee = before["employee_id"] if before else report["employee_id"] if report else who.for_whom(form.employee, "report")
        if report and report["employee_id"] != employee:
            raise InputError("That report is someone else's.")
        saved = expenses.save(
            db, id, employee, form.form, date.today(), category=form.category, day=form.day, merchant=form.merchant, city=form.city,
            note=form.note, amount=read_positive(form.amount, "Amount"), currency=form.currency,
            exchange=read_positive(form.exchange, "Exchange rate", 6), miles=read_positive(form.miles, "Miles", 1), paid_by=form.paid_by,
        )  # fmt: skip
        for changed in {form.form, before and before["form_id"]} - {None}:
            forms.touch(db, changed)
        return {"id": saved}

    @routes.post("/expenses/{id}/delete", status_code=204)
    def delete_expense(id: int, db: Writing, who: Who) -> None:
        row = my_expense(db, who, id)
        db.execute("DELETE FROM travel_expenses WHERE id = %s", (id,))
        if row["form_id"]:
            forms.touch(db, row["form_id"])

    @routes.post("/expenses-move", status_code=204)
    def move_expenses(form: MoveForm, db: Writing, who: Who) -> None:
        """Put them on a report, or take them off it."""
        report = forms.find_mine(db, who, form.form, "report") if form.form else None
        for id in form.expenses:
            row = my_expense(db, who, id)
            if report and report["employee_id"] != row["employee_id"]:
                raise InputError("An expense can only go on a report of the same person.")
            db.execute("UPDATE travel_expenses SET form_id = %s WHERE id = %s", (form.form, id))
            for changed in {form.form, row["form_id"]} - {None}:
                forms.touch(db, changed)

    # What a trip will cost, with its quotes

    def my_cost(db: Connection, who: Viewer, id: int) -> dict:
        """One that they can change now."""
        row = costs.find(db, id)
        forms.find_mine(db, who, row["form_id"], "trip")
        return row

    @routes.post("/forms/{id}/costs")
    def add_cost(id: int, form: CostForm, db: Writing, who: Who) -> dict:
        forms.find_mine(db, who, id, "trip")
        forms.touch(db, id)
        amount = read_positive(form.amount, "Amount")
        return {"id": costs.save(db, None, id, category=form.category, vendor=form.vendor, note=form.note, amount=amount)}

    @routes.post("/costs/{id}")
    def save_cost(id: int, form: CostForm, db: Writing, who: Who) -> dict:
        trip = my_cost(db, who, id)["form_id"]
        forms.touch(db, trip)
        amount = read_positive(form.amount, "Amount")
        return {"id": costs.save(db, id, trip, category=form.category, vendor=form.vendor, note=form.note, amount=amount)}

    @routes.post("/costs/{id}/delete", status_code=204)
    def delete_cost(id: int, db: Writing, who: Who) -> None:
        forms.touch(db, my_cost(db, who, id)["form_id"])
        db.execute("DELETE FROM travel_costs WHERE id = %s", (id,))

    # Receipts and quotes

    Named = Annotated[str, Header(alias="X-Document", max_length=4000)]

    def add_file(db: Connection, request: Request, owner: files.Owner, row: dict, named: str, content: bytes) -> dict:
        try:
            name = str(json.loads(unquote(named))["name"])
        except (ValueError, KeyError, TypeError):
            raise InputError("Choose the file again.") from None
        added = files.add(db, request.app.state.vault, owner, row["id"], _file_name(name), content)
        if row["form_id"]:
            forms.touch(db, row["form_id"])
        return {"id": added}

    @routes.post("/expenses/{id}/files")
    def add_receipt(id: int, content: Content, db: Writing, who: Who, request: Request, named: Named) -> dict:
        return add_file(db, request, "expense", my_expense(db, who, id), named, content)

    @routes.post("/costs/{id}/files")
    def add_quote(id: int, content: Content, db: Writing, who: Who, request: Request, named: Named) -> dict:
        return add_file(db, request, "cost", my_cost(db, who, id), named, content)

    @routes.get("/files/{id}")
    def get_file(id: int, db: Reading, who: Who, request: Request) -> Response:
        row = files.find(db, id)
        owner = expenses.find(db, row["expense_id"]) if row["expense_id"] else costs.find(db, row["cost_id"])
        if owner["form_id"]:
            forms.find(db, who, owner["form_id"])
        elif not (who.owns(owner) or who.access.may(Level.READ, "expenses")):
            raise files.missing()
        return send_file(row["file_name"], MEDIA[_ending(row["file_name"])], request.app.state.vault.decrypt_file(bytes(row["content"])))

    @routes.post("/files/{id}/delete", status_code=204)
    def delete_file(id: int, db: Writing, who: Who) -> None:
        row = files.find(db, id)
        owner = my_expense(db, who, row["expense_id"]) if row["expense_id"] else my_cost(db, who, row["cost_id"])
        db.execute("DELETE FROM travel_files WHERE id = %s", (id,))
        if owner["form_id"]:
            forms.touch(db, owner["form_id"])

    # Setup

    @routes.get("/setup")
    def get_setup(db: Reading) -> dict:
        accounts = [
            {"id": one.id, "label": one.label, "spending": one.type in SPENDING}
            for one in load_accounts(db).values()
            if one.active and not one.role
        ]
        return tidy({
            "settings": db.execute("SELECT receipt_from, quote_from, late_days, card_account_id FROM travel_settings").fetchone(),
            "categories": db.execute("SELECT id, name, kind, account_id, most, active FROM travel_categories ORDER BY id").fetchall(),
            "mileage": db.execute("SELECT starts, rate FROM travel_mileage ORDER BY starts DESC").fetchall(),
            "accounts": accounts,
        })  # fmt: skip

    def check_account(db: Connection, id: int | None, spending: bool) -> None:
        account = load_accounts(db).get(id) if id else None
        if id and (not account or not account.active or account.role or (spending and account.type not in SPENDING)):
            raise InputError("Choose an expense account." if spending else "Choose another account.")

    @routes.post("/setup/settings", status_code=204)
    def save_settings(form: SettingsForm, db: Writing) -> None:
        check_account(db, form.card_account_id, False)
        db.execute(
            "UPDATE travel_settings SET receipt_from = %s, quote_from = %s, late_days = %s, card_account_id = %s",
            (
                read_positive(form.receipt_from, "Receipt needed from"), read_positive(form.quote_from, "Quote needed from"),
                form.late_days, form.card_account_id,
            ),
        )  # fmt: skip

    @routes.post("/setup/categories")
    @routes.post("/setup/categories/{id}")
    def save_category(form: CategoryForm, db: Writing, id: int | None = None) -> dict:
        name = " ".join(form.name.split())
        if not name or len(name) > 60:
            raise InputError("Give it a name of up to 60 characters.")
        check_account(db, form.account_id, True)
        most: Decimal | None = read_limit(form.most, "Usual limit") or None
        try:
            with db.transaction():
                if not id:
                    sql = "INSERT INTO travel_categories (name, account_id, most, active) VALUES (%s, %s, %s, %s) RETURNING id"
                    return db.execute(sql, (name, form.account_id, most, form.active)).fetchone()
                if not db.execute("SELECT 1 FROM travel_categories WHERE id = %s", (id,)).fetchone():
                    raise InputError("That kind of expense doesn't exist any more. Reload the page.")
                db.execute(
                    "UPDATE travel_categories SET name = %s, account_id = %s, most = %s, active = %s WHERE id = %s",
                    (name, form.account_id, most, form.active, id),
                )
                return {"id": id}
        except UniqueViolation:
            raise InputError(f"There's already one named {name}.") from None

    @routes.post("/setup/mileage", status_code=204)
    def save_mileage(form: MileageForm, db: Writing) -> None:
        rate = read_positive(form.rate, "Rate", 4)
        if not 0 < rate < 10:
            raise InputError("Enter the rate in dollars, such as 0.765 for 76.5 cents.")
        db.execute("INSERT INTO travel_mileage VALUES (%s, %s) ON CONFLICT (starts) DO UPDATE SET rate = excluded.rate", (form.starts, rate))

    return routes
