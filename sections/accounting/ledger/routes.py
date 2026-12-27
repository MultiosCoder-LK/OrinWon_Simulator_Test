"""The addresses the accounting screens call, under /api/sections/accounting/accounting-system."""

import re
from collections.abc import Callable
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from psycopg import Connection
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from orinwon.accounts import User
from orinwon.pages import InputError
from sections.finance.budget.files import uploaded

from . import books, cashflow, chart, example, files, parties, queries, reconcile, reports
from .books import KINDS, Header, Line, read_amount

Name = Annotated[str, Field(max_length=200)]
Text = Annotated[str, Field(max_length=1000)]
Typed = Annotated[str, Field(max_length=40)]
Kind = Literal["journal", "invoice", "payment", "bill", "bill_payment"]
Status = Literal["open", "partial", "overdue", "paid", "unpaid", "posted", "voided"]
CashFlow = Literal[
    "customers", "vendors", "employees", "sales_tax", "interest", "income_tax", "operating", "assets", "loans", "owners"
]
ReportName = Literal["income", "balance", "cash", "trial", "receivable", "payable"]
EXCEL = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class LineForm(BaseModel):
    """A line as typed. A journal entry uses debit and credit, an invoice quantity and rate, a bill amount."""

    account: int | None
    party: int | None = None
    memo: Name = ""
    debit: Typed = ""
    credit: Typed = ""
    quantity: Typed = ""
    rate: Typed = ""
    amount: Typed = ""


class EntryForm(BaseModel):
    id: int | None = None
    version: int | None = None
    day: date
    due: date | None = None
    party: int | None = None
    reference: Name = ""
    memo: Name = ""
    tax_rate: Typed = ""
    lines: Annotated[list[LineForm], Field(min_length=1, max_length=500)]


class PaidForm(BaseModel):
    document: int
    amount: Typed


class PaymentForm(BaseModel):
    day: date
    party: int | None
    account: int | None
    reference: Name = ""
    memo: Name = ""
    paid: Annotated[list[PaidForm], Field(max_length=500)]


class VoidForm(BaseModel):
    version: int


class PartyForm(BaseModel):
    kind: Literal["customer", "vendor"]
    name: Name
    email: Name = ""
    phone: Name = ""
    address: Text = ""
    terms_days: Annotated[int, Field(ge=0, le=365)] = 30
    active: bool = True


class AccountForm(BaseModel):
    number: Name
    name: Name
    type_id: int
    active: bool = True
    cash_flow: CashFlow | None = None


class TypeForm(BaseModel):
    name: Name
    base: Literal[tuple(chart.BASES)]
    active: bool = True


class OrderForm(BaseModel):
    ids: Annotated[list[int], Field(max_length=1000)]


class StatementLineForm(BaseModel):
    day: date
    description: Annotated[str, Field(max_length=300)] = ""
    amount: Annotated[Decimal, Field(max_digits=16, decimal_places=2)]


class StartForm(BaseModel):
    account: int
    first: date
    last: date
    closing: Typed
    lines: Annotated[list[StatementLineForm], Field(max_length=reconcile.MOST_LINES)] = []


class MatchForm(BaseModel):
    statement_line: int | None = None
    lines: Annotated[list[int], Field(min_length=1, max_length=500)]


class UnmatchForm(BaseModel):
    line: int


class ClosingForm(BaseModel):
    closing: Typed


class AddLineForm(BaseModel):
    statement_line: int
    account: int
    party: int | None = None
    memo: Name = ""


class SettingsForm(BaseModel):
    company: Name
    fiscal_month: Annotated[int, Field(ge=1, le=12)]
    closed_through: date | None


def tidy(value: object) -> object:
    """Amounts as JSON numbers. Every amount the ledger can hold survives that exactly."""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {key: tidy(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [tidy(item) for item in value]
    return value


def read_line(kind: str, form: LineForm, row: int) -> Line:
    if form.account is None:
        raise InputError(f"Line {row}: choose an account.")
    what = f"Line {row}"
    quantity = rate = None
    if kind == "journal":
        debit, credit = read_amount(form.debit, what), read_amount(form.credit, what)
        if debit < 0 or credit < 0:
            raise InputError(f"{what}: use the other column instead of a minus.")
        if debit and credit:
            raise InputError(f"{what}: enter a debit or a credit, not both.")
        amount = debit - credit
    elif kind == "invoice":
        quantity, rate = read_amount(form.quantity or "1", what, 4), read_amount(form.rate, what, 4)
        amount = books.cents(quantity * rate)
        if abs(amount) > books.LARGEST:
            raise InputError(f"{what}: that number is too large.")
    else:
        amount = read_amount(form.amount, what)
    return Line(form.account, amount, form.memo.strip(), form.party, quantity, rate)


def make_report(db: Connection, name: str, first: date | None, last: date, by: str, compare: str) -> reports.Report:
    if not 2000 <= last.year <= 2100 or (first and not 2000 <= first.year <= 2100):
        raise InputError("Choose dates from 2000 to 2100.")
    if name == "income":
        return reports.income_statement(db, first or last.replace(month=1, day=1), last, by, compare)
    if name == "cash":
        return cashflow.cash_flow(db, first or last.replace(month=1, day=1), last, by, compare)
    if name == "balance":
        return reports.balance_sheet(db, last, compare)
    return reports.REPORTS[name](db, last)


def names_for(user: User, request: Request) -> dict[int, str]:
    """What to call everyone when showing who did something. Email addresses are for admins only."""
    return {
        person.id: person.username
        or (person.email if user.is_admin or person.id == user.id else f"Person {person.id}")
        for person in request.app.state.accounts.everyone()
    }


def read_closing(typed: str) -> Decimal:
    if not typed.strip():
        raise InputError("Enter the balance that the statement ends with.")
    return read_amount(typed, "Statement balance")


def download(content: bytes, name: str, format: str) -> Response:
    plain = re.sub(r"[^A-Za-z0-9 _.-]", "", name).strip()
    disposition = f"attachment; filename=\"{plain}.{format}\"; filename*=UTF-8''{quote(name, safe='')}.{format}"
    media_type = EXCEL if format == "xlsx" else "text/csv"
    return Response(content, media_type=media_type, headers={"Content-Disposition": disposition})


def make_routes(pool: ConnectionPool, signed_in: Callable) -> APIRouter:
    routes = APIRouter()
    SignedIn = Annotated[User, Depends(signed_in)]

    def reading():
        with pool.connection() as db:
            # One moment for every query, so a report can't mix old and new numbers.
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            yield db

    def writing():
        with pool.connection() as db:
            books.lock(db)
            yield db

    def admin_only(user: SignedIn) -> None:
        if not user.is_admin:
            raise HTTPException(403, "Only admins can change the setup.")

    # With scope="function" a change is saved before the answer goes out, so the next request sees it.
    Reading = Annotated[Connection, Depends(reading, scope="function")]
    Writing = Annotated[Connection, Depends(writing, scope="function")]
    admin = APIRouter(dependencies=[Depends(admin_only)])

    @routes.get("/basics")
    def basics(db: Reading, user: SignedIn) -> dict:
        """What every screen needs: accounts, customers, vendors and settings."""
        used = db.execute(
            "SELECT EXISTS (SELECT FROM ledger_transactions) AS any, "
            "EXISTS (SELECT FROM ledger_transactions WHERE example) AS example"
        ).fetchone()
        so_far = reports.balances(db, None, None)
        return tidy(
            {
                "settings": books.load_settings(db),
                "today": date.today(),
                "accounts": [
                    asdict(account)
                    | {
                        "is_income": account.is_income,
                        "balance": so_far.get(account.id, books.ZERO) * account.sign,
                    }
                    for account in chart.load_accounts(db).values()
                ],
                "types": [
                    type
                    | {
                        "place": chart.BASES[type["base"]].place,
                        "side": "Debit" if chart.BASES[type["base"]].sign > 0 else "Credit",
                    }
                    for type in chart.load_types(db)
                ],
                # What a new type can be. There is only one of each control account.
                "bases": {key: base.place for key, base in chart.BASES.items() if key not in chart.CONTROL},
                "parties": parties.load(db),
                "is_empty": not used["any"],
                "has_example": used["example"],
                "can_set_up": user.is_admin,
            }
        )

    @routes.get("/home")
    def home(db: Reading, first: date, last: date) -> dict:
        if last < first:
            raise InputError("The last day can't be before the first.")
        return tidy(queries.home(db, first, last))

    @routes.get("/search")
    def search(db: Reading, q: Name = "") -> list[dict]:
        return tidy(queries.search(db, q))

    # Transactions

    @routes.get("/transactions")
    def list_transactions(
        db: Reading,
        kind: Kind | None = None,
        status: Status | None = None,
        party: int | None = None,
        q: Name = "",
        first: date | None = None,
        last: date | None = None,
        page: Annotated[int, Query(ge=1, le=100_000)] = 1,
    ) -> dict:
        return tidy(queries.transactions(db, kind, status, party, q, first, last, page))

    @routes.get("/transactions/{id}")
    def get_transaction(id: int, db: Reading, request: Request, user: SignedIn) -> dict:
        found = queries.transaction(db, id, names_for(user, request))
        if not found:
            raise HTTPException(404, "That transaction doesn't exist.")
        return tidy(found)

    @routes.get("/unpaid")
    def unpaid(db: Reading, party: int, kind: Literal["invoice", "bill"]) -> list[dict]:
        """What a payment can pay, oldest first."""
        rows = queries.transactions(db, kind, "unpaid", party, size=None)["rows"]
        return tidy(sorted(rows, key=lambda row: (row["due"], row["id"])))

    @routes.post("/entries/{kind}")
    def save_entry(kind: Literal["journal", "invoice", "bill"], form: EntryForm, db: Writing, user: SignedIn) -> dict:
        tax_rate = read_amount(form.tax_rate.removesuffix("%"), "Sales tax", 4) if kind == "invoice" else books.ZERO
        if not 0 <= tax_rate <= 100:
            raise InputError("Sales tax: enter a percentage from 0 to 100.")
        header = Header(kind, form.day, form.party, form.due, form.reference.strip(), form.memo.strip(), tax_rate)
        lines = [read_line(kind, line, row) for row, line in enumerate(form.lines, 1)]
        return {"id": books.save(db, user.id, header, lines, form.id, form.version)}

    @routes.post("/payments/{kind}")
    def save_payment(kind: Literal["payment", "bill_payment"], form: PaymentForm, db: Writing, user: SignedIn) -> dict:
        if form.account is None:
            raise InputError("Choose the account the money goes through.")
        amounts = {item.document: read_amount(item.amount, "Payment") for item in form.paid}
        header = Header(kind, form.day, form.party, reference=form.reference.strip(), memo=form.memo.strip())
        return {"id": books.pay(db, user.id, header, form.account, amounts)}

    @routes.post("/transactions/{id}/void", status_code=204)
    def void(id: int, form: VoidForm, db: Writing, user: SignedIn) -> None:
        books.void(db, user.id, id, form.version)

    @routes.post("/journal/read")
    def read_journal(content: Annotated[bytes, Depends(uploaded)], db: Reading) -> dict:
        """Lines for a new journal entry from a file. Nothing is saved."""
        return tidy(files.read_journal(content, chart.load_accounts(db)))

    # Customers and vendors

    @routes.post("/parties")
    def add_party(form: PartyForm, db: Writing) -> dict:
        return {"id": parties.save(db, None, **form.model_dump())}

    @routes.post("/parties/{id}")
    def save_party(id: int, form: PartyForm, db: Writing) -> dict:
        return {"id": parties.save(db, id, **form.model_dump())}

    @routes.post("/parties/{id}/delete", status_code=204)
    def delete_party(id: int, db: Writing) -> None:
        parties.delete(db, id)

    # Reports

    @routes.get("/register")
    def register(db: Reading, account: int, first: date | None = None, last: date | None = None) -> dict:
        return tidy(reports.register(db, account, first, last))

    @routes.get("/reports/{name}")
    def report(
        name: ReportName,
        db: Reading,
        last: date,
        first: date | None = None,
        by: Literal["total", "month", "quarter"] = "total",
        compare: reports.Compare = "none",
    ) -> dict:
        return tidy(asdict(make_report(db, name, first, last, by, compare)))

    @routes.get("/cash")
    def cash(db: Reading, line: str, first: date, last: date) -> dict:
        """The transactions behind one line of the cash flow statement."""
        return tidy(cashflow.behind(db, line, first, last))

    @routes.get("/reports/{name}/export")
    def export_report(
        name: ReportName,
        db: Reading,
        last: date,
        first: date | None = None,
        by: Literal["total", "month", "quarter"] = "total",
        compare: reports.Compare = "none",
        format: Literal["xlsx", "csv"] = "xlsx",
    ) -> Response:
        made = make_report(db, name, first, last, by, compare)
        header, rows = files.report_table(made)
        percents = tuple(place for place, column in enumerate(made.columns, 1) if column.kind == "percent")
        if format == "csv":
            content = files.write_csv(header, rows, percents)
        else:
            company = books.load_settings(db)["company"]
            content = files.write_excel(company, made.title, made.period, header, rows, percents)
        return download(content, f"{made.title} {made.period}", format)

    @routes.get("/register/export")
    def export_register(
        db: Reading,
        account: int,
        first: date | None = None,
        last: date | None = None,
        format: Literal["xlsx", "csv"] = "xlsx",
    ) -> Response:
        found = reports.register(db, account, first, last)
        header = ["Transaction", "Date", "Name", "Memo", "Debit", "Credit", "Balance", "Reconciled"]
        rows = [(["Opening balance", first, None, None, None, None, found["opening"]], 0, True)]
        rows += [
            (
                [line[key] for key in ("label", "day", "party", "memo", "debit", "credit", "balance")]
                + ["Yes" if line["reconciled"] else None],
                0,
                False,
            )
            for line in found["lines"]
        ]
        rows.append((["Closing balance", last, None, None, None, None, found["closing"]], 0, True))
        return write(db, found["name"], header, rows, format)

    @routes.get("/transactions-export")
    def export_transactions(
        db: Reading,
        kind: Kind | None = None,
        status: Status | None = None,
        party: int | None = None,
        q: Name = "",
        first: date | None = None,
        last: date | None = None,
        format: Literal["xlsx", "csv"] = "xlsx",
    ) -> Response:
        found = queries.transactions(db, kind, status, party, q, first, last, size=None)["rows"]
        header = ["Number", "Kind", "Date", "Due", "Name", "Reference", "Memo", "Status", "Total", "Still to pay"]
        rows = [
            (
                [
                    row["label"], KINDS[row["kind"]].name, row["day"], row["due"], row["party"], row["reference"],
                    row["memo"], row["status"].capitalize(), row["total"], row["open"],
                ],
                0,
                False,
            )
            for row in found
        ]  # fmt: skip
        return write(db, f"{KINDS[kind].name} list" if kind else "Transactions", header, rows, format)

    def write(db: Connection, title: str, header: list[str], rows: list, format: str) -> Response:
        if format == "csv":
            return download(files.write_csv(header, rows), title, format)
        company = books.load_settings(db)["company"]
        period = f"Exported {reports.shown(date.today())}"
        return download(files.write_excel(company, title, period, header, rows), title, format)

    # Reconciling

    @routes.get("/reconcile")
    def reconcile_overview(db: Reading) -> list[dict]:
        return tidy(reconcile.overview(db))

    @routes.get("/reconcile/accounts/{account}")
    def reconcile_history(account: int, db: Reading) -> dict:
        return tidy(reconcile.history(db, account))

    @routes.get("/reconcile/accounts/{account}/opening")
    def reconcile_opening(account: int, first: date, db: Reading) -> dict:
        if not 2000 <= first.year <= 2100:
            raise InputError("Choose dates from 2000 to 2100.")
        return tidy({"opening": reconcile.opening_before(db, account, first)})

    @routes.post("/reconcile/accounts/{account}/read")
    def read_statement(account: int, content: Annotated[bytes, Depends(uploaded)], db: Reading) -> dict:
        """The lines of a statement, for the person to look at. Nothing is saved."""
        known = chart.load_accounts(db).get(account)
        if not known:
            raise InputError("Choose an account.")
        lines, unread = files.read_statement(content, known)
        return tidy(
            {
                "lines": [asdict(line) for line in lines],
                "unread": unread[:20],
                "unread_count": len(unread),
                "turned": reconcile.turned(db, account, lines),
            }
        )

    @routes.get("/reconcile/accounts/{account}/example")
    def example_statement(account: int, first: date, last: date, db: Reading) -> dict:
        if not (2000 <= first.year <= 2100 and 2000 <= last.year <= 2100):
            raise InputError("Choose dates from 2000 to 2100.")
        lines, closing = reconcile.made_up(db, account, first, last)
        return tidy({"lines": [asdict(line) for line in lines], "closing": closing})

    @routes.post("/reconciliations")
    def start_reconciliation(form: StartForm, db: Writing) -> dict:
        lines = [reconcile.StatementLine(line.day, line.description, line.amount) for line in form.lines]
        closing = read_closing(form.closing)
        return {"id": reconcile.start(db, form.account, form.first, form.last, closing, lines)}

    @routes.get("/reconciliations/{id}")
    def get_reconciliation(id: int, db: Reading, request: Request, user: SignedIn) -> dict:
        return tidy(reconcile.details(db, id, names_for(user, request)))

    @routes.get("/reconciliations/{id}/export")
    def export_reconciliation(id: int, db: Reading, format: Literal["xlsx", "csv"] = "xlsx") -> Response:
        found = reconcile.details(db, id)
        header, rows = files.reconciliation_table(found)
        title = f"Reconciliation {found['name']} {found['last']}"
        return write(db, title, header, rows, format)

    @routes.post("/reconciliations/{id}/closing", status_code=204)
    def change_closing(id: int, form: ClosingForm, db: Writing) -> None:
        reconcile.set_closing(db, id, read_closing(form.closing))

    @routes.post("/reconciliations/{id}/match-all")
    def match_all(id: int, db: Writing) -> dict:
        return {"matched": reconcile.match_all(db, id)}

    @routes.post("/reconciliations/{id}/match", status_code=204)
    def match_lines(id: int, form: MatchForm, db: Writing) -> None:
        reconcile.match_lines(db, id, form.statement_line, form.lines)

    @routes.post("/reconciliations/{id}/unmatch", status_code=204)
    def unmatch(id: int, form: UnmatchForm, db: Writing) -> None:
        reconcile.unmatch(db, id, form.line)

    @routes.post("/reconciliations/{id}/add")
    def add_to_ledger(id: int, form: AddLineForm, db: Writing, user: SignedIn) -> dict:
        added = reconcile.add_to_ledger(
            db, user.id, id, form.statement_line, form.account, form.party, form.memo.strip()
        )
        return {"id": added}

    @routes.post("/reconciliations/{id}/finish", status_code=204)
    def finish(id: int, db: Writing, user: SignedIn) -> None:
        reconcile.finish(db, user.id, id)

    @routes.post("/reconciliations/{id}/delete", status_code=204)
    def delete_reconciliation(id: int, db: Writing) -> None:
        reconcile.delete(db, id)

    @admin.post("/reconciliations/{id}/reopen", status_code=204)
    def reopen(id: int, db: Writing) -> None:
        reconcile.reopen(db, id)

    # The example, which anyone can add and remove, as in the budgeting tool

    @routes.post("/example", status_code=204)
    def add_example(db: Writing, user: SignedIn) -> None:
        example.add(db, user.id)

    @routes.post("/example/remove", status_code=204)
    def remove_example(db: Writing) -> None:
        example.remove(db)

    # Setup

    @admin.post("/accounts")
    def add_account(form: AccountForm, db: Writing) -> dict:
        return {"id": chart.save_account(db, None, **form.model_dump())}

    @admin.post("/accounts/{id}")
    def save_account(id: int, form: AccountForm, db: Writing) -> dict:
        return {"id": chart.save_account(db, id, **form.model_dump())}

    @admin.post("/accounts/{id}/delete", status_code=204)
    def delete_account(id: int, db: Writing) -> None:
        chart.delete_account(db, id)

    @admin.post("/types")
    def add_type(form: TypeForm, db: Writing) -> dict:
        return {"id": chart.save_type(db, None, **form.model_dump())}

    @admin.post("/types/order", status_code=204)
    def order_types(form: OrderForm, db: Writing) -> None:
        chart.order_types(db, form.ids)

    @admin.post("/types/{id}")
    def save_type(id: int, form: TypeForm, db: Writing) -> dict:
        return {"id": chart.save_type(db, id, **form.model_dump())}

    @admin.post("/types/{id}/delete", status_code=204)
    def delete_type(id: int, db: Writing) -> None:
        chart.delete_type(db, id)

    @admin.post("/settings", status_code=204)
    def save_settings(form: SettingsForm, db: Writing) -> None:
        company = " ".join(form.company.split())
        if not company:
            raise InputError("Enter the company's name.")
        if form.closed_through and not date(2000, 1, 1) <= form.closed_through <= date.today():
            raise InputError("The books can only be closed up to today.")
        db.execute(
            "UPDATE ledger_settings SET company = %s, fiscal_month = %s, closed_through = %s",
            (company, form.fiscal_month, form.closed_through),
        )

    routes.include_router(admin)
    return routes
