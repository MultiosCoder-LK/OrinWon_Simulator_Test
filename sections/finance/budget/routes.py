"""The addresses the budgeting screen calls, under /api/sections/finance/budget-and-forecast."""

import re
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from psycopg import Connection
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from orinwon.access import Level, PageAccess, access_here
from orinwon.accounts import User
from orinwon.pages import InputError

from .access import BOOKS
from . import files, imports, ledger, plans, setup, store, views
from .cube import STEPS, YEAR, Cells, Leaf, Model
from .example import CLOSED, example
from .formulas import with_names
from .store import Plan
from .templates import TEMPLATES

Year = Annotated[int, Field(ge=2000, le=2100)]
Month = Annotated[int, Field(ge=1, le=12)]
NO_EXAMPLE = "There are no example numbers for these lines."
Statement = Literal["income", "cash"]
Text = Annotated[str, Field(max_length=500)]


class Entry(BaseModel):
    account: int
    months: Annotated[list[Month], Field(min_length=1, max_length=12)]
    typed: Annotated[str, Field(max_length=60)]


class Entries(BaseModel):
    year: Year
    version: int
    entries: Annotated[list[Entry], Field(min_length=1, max_length=5000)]


class Fill(BaseModel):
    year: Year
    version: int
    # One account and what is below it, or a whole statement, or everything.
    account: int | None
    statement: Statement | None = None
    source: Literal["version", "average", "example", "nothing"]
    source_version: int
    source_year: Year
    percent: Annotated[str, Field(max_length=20)]


class Example(BaseModel):
    year: Year
    version: int
    statement: Statement = "income"


class PlanName(BaseModel):
    name: Text


class NewPlan(PlanName):
    # Where its accounts and formulas come from: a template, or a plan to copy them from.
    template: str | None = None
    copy_of: int | None = None


class NewScenario(BaseModel):
    name: Text
    base: int


class AccountForm(BaseModel):
    name: Text
    parent_id: int | None
    weight: Literal[1, -1]
    format: Literal["money", "percent", "number"]
    month_rule: Text
    total_rule: Text
    headline: bool
    statement: Statement = "income"
    carries_from: int | None = None


class PeriodForm(BaseModel):
    year: Year | None
    months: Annotated[list[Month], Field(min_length=1, max_length=12)]


class RowForm(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=200)]
    indent: int
    values: list[Annotated[str, Field(pattern=r"^-?\d{1,30}(\.\d{1,10})?$")] | None]


class SheetForm(BaseModel):
    """What files.Sheet holds, sent back by the screen after the person looked at it."""

    name: Annotated[str, Field(max_length=100)]
    columns: Annotated[list[PeriodForm], Field(min_length=1, max_length=files.MOST_COLUMNS)]
    rows: Annotated[list[RowForm], Field(max_length=files.MOST_ROWS)]

    def sheet(self) -> files.Sheet:
        columns = [files.Period(column.year, tuple(column.months)) for column in self.columns]
        rows = [files.Row(row.name, row.indent, row.values) for row in self.rows]
        if any(len(row.values) != len(columns) for row in rows):
            raise InputError("Choose the file again.")
        return files.Sheet(self.name, columns, rows, [], [])


class Import(BaseModel):
    version: int
    year: Year
    # With check, everything is worked out but nothing is saved.
    check: bool
    sheets: Annotated[list[SheetForm], Field(min_length=1, max_length=20)]
    choices: dict[str, Annotated[str, Field(max_length=20)]]


class FromAccounting(BaseModel):
    year: Year
    first: Month
    last: Month
    # With check, everything is worked out but nothing is saved.
    check: bool
    # By the id of a ledger account. See ledger.py.
    choices: dict[int, Annotated[str, Field(max_length=30)]]
    # Whether the forecast should use these months from now on.
    close: bool = False


class ClosedMonths(BaseModel):
    year: Year
    months: Annotated[int, Field(ge=0, le=12)]


def check_account(model: Model, account: int) -> None:
    if account not in model.accounts.items:
        raise InputError("That account doesn't exist any more. Reload the page.")


STATEMENTS = {"income": "Income statement", "cash": "Cash flow"}


def tops_of(model: Model, statement: str | None) -> list[int]:
    tops = model.accounts.children[None]
    return [top for top in tops if statement in (None, model.accounts.statement[top])]


def make_routes(pool: ConnectionPool, signed_in: Callable) -> APIRouter:
    routes = APIRouter()
    SignedIn = Annotated[User, Depends(signed_in)]
    Here = Annotated[PageAccess, Depends(access_here)]

    def reading(plan_id: int):
        with pool.connection() as db:
            yield Plan(db, plan_id)

    def writing(plan_id: int):
        with pool.connection() as db:
            store.lock(db)
            yield Plan(db, plan_id)

    def writing_plans():
        with pool.connection() as db:
            store.lock(db)
            yield db

    # With scope="function" a change is saved before the answer goes out, so the next request sees it.
    Reading = Annotated[Plan, Depends(reading, scope="function")]
    Writing = Annotated[Plan, Depends(writing, scope="function")]
    WritingPlans = Annotated[Connection, Depends(writing_plans, scope="function")]

    @routes.get("/plans")
    def get_plans(user: SignedIn, access: Here) -> dict:
        with pool.connection() as db:
            return {
                "plans": plans.load_plans(db),
                "templates": [{"key": t.key, "name": t.name, "summary": t.summary} for t in TEMPLATES.values()],
                "can_set_up": access.may(Level.FULL, "setup"),
            }

    @routes.post("/plans")
    def add_plan(form: NewPlan, db: WritingPlans) -> dict:
        if (form.template is None) == (form.copy_of is None):
            raise InputError("Choose a setup to start from.")
        if form.copy_of is not None:
            return {"id": plans.copy_setup(form.name, Plan(db, form.copy_of))}
        return {"id": plans.add_from_template(db, form.name, form.template)}

    # Everything else belongs to one plan.
    plan_routes = APIRouter(prefix="/plans/{plan_id}")

    @plan_routes.post("/rename", status_code=204)
    def rename_plan(form: PlanName, plan: Writing) -> None:
        plans.rename(plan, form.name)

    @plan_routes.post("/delete", status_code=204)
    def delete_plan(plan: Writing) -> None:
        plans.delete(plan)

    @plan_routes.get("/model")
    def get_model(plan: Reading, user: SignedIn, access: Here) -> dict:
        model = plan.load_model()
        names = {item.id: item.name for item in model.accounts.items.values()}
        latest = plan.next_undo(user.id)
        return {
            "years": [{"year": year, "closed_months": plan.closed_months(year)} for year in plan.years()],
            "this_year": date.today().year,
            "versions": list(plan.load_versions().values()),
            "accounts": [
                {
                    "id": item.id,
                    "name": item.name,
                    "parent_id": item.parent_id,
                    "depth": model.accounts.depth[item.id],
                    "is_total": bool(model.accounts.children.get(item.id)),
                    "weight": item.weight,
                    "format": item.format,
                    "month_rule": with_names(item.month_rule, names),
                    "total_rule": with_names(item.total_rule, names),
                    "headline": item.headline,
                    "statement": model.accounts.statement[item.id],
                    "carries_from": item.carries_from,
                }
                for item in model.accounts.items.values()
            ],
            "undo": latest and latest["note"],
            "is_empty": plan.is_empty(),
            "can_set_up": access.may(Level.FULL, "setup"),
        }

    @plan_routes.get("/grid")
    def get_grid(
        plan: Reading,
        year: Annotated[int, Query(ge=2000, le=2100)],
        version: int,
        by: Literal["month", "quarter"] = "month",
        statement: Statement = "income",
    ) -> dict:
        model = plan.load_model()
        chosen = plan.find_version(version)
        planner = plan.load_planner(model, chosen, year)
        base = plan.load_planner(model, plan.find_version(chosen.base_id), year) if chosen.base_id else None
        reference, reference_name = None, ""
        if base:
            reference, reference_name = base.cube, plan.find_version(chosen.base_id).name
        elif chosen.kind == "forecast":
            budget = next(v for v in plan.load_versions().values() if v.kind == "budget")
            reference, reference_name = plan.load_planner(model, budget, year).cube, budget.name
        return views.grid(planner, base, by, year, statement) | {
            "headlines": views.headlines(planner.cube, reference, statement),
            "reference": reference_name,
        }

    @plan_routes.get("/compare")
    def compare(
        plan: Reading,
        year: Annotated[int, Query(ge=2000, le=2100)],
        left: int,
        right: int,
        first: Annotated[int, Query(ge=1, le=12)] = 1,
        last: Annotated[int, Query(ge=1, le=12)] = 12,
        statement: Statement = "income",
    ) -> list[dict]:
        model = plan.load_model()
        sides = []
        for version in (plan.find_version(left), plan.find_version(right)):
            closed = plan.closed_months(year) if version.kind == "actual" else None
            sides.append((plan.load_planner(model, version, year).cube, closed))
        return views.comparison(sides, YEAR[first - 1 : last], statement)

    @plan_routes.post("/cells", status_code=204)
    def type_cells(form: Entries, plan: Writing, user: SignedIn) -> None:
        model = plan.load_model()
        version = plan.find_version(form.version)
        planner = plan.load_planner(model, version, form.year)
        # None brings back the number of a scenario's base.
        changed: dict[Leaf, Decimal | None] = {}
        for entry in form.entries:
            check_account(model, entry.account)
            months = tuple(sorted(set(entry.months)))
            if version.base_id and not entry.typed.strip():
                changed |= dict.fromkeys(planner.leaves(entry.account, months))
                continue
            if changed:
                # A total is shared out over what the earlier entries left below it.
                planner = planner.with_cells(changed)
            changed |= planner.spread(entry.account, months, entry.typed)
        first = form.entries[0]
        note = model.accounts.items[first.account].name if len(form.entries) == 1 else f"{len(form.entries)} cells"
        plan.save(user.id, f"{note}, {version.name} {form.year}", version, form.year, changed)

    @plan_routes.post("/fill", status_code=204)
    def fill(form: Fill, plan: Writing, user: SignedIn) -> None:
        """Fill many cells at once from another version or year, optionally raised or lowered."""
        model = plan.load_model()
        if form.account is not None:
            check_account(model, form.account)
        version = plan.find_version(form.version)
        if version.kind == "actual":
            raise InputError("Actuals can't be filled from a plan. Type or paste them instead.")
        planner = plan.load_planner(model, version, form.year)
        tops = [form.account] if form.account else tops_of(model, form.statement)
        leaves = [leaf for top in tops for leaf in planner.leaves(top, YEAR)]
        if not leaves:
            raise InputError("There's nothing to fill in here. These cells are closed or worked out by a formula.")
        if form.source == "nothing":
            note = f"Cleared {version.name} {form.year}"
            plan.save(user.id, note, version, form.year, dict.fromkeys(leaves, Decimal(0)))
            return

        if form.source == "example":
            cells = example_cells(plan, model, version, form.year, leaves)
            plan.save(user.id, f"Added example numbers, {version.name} {form.year}", version, form.year, cells)
            return

        if form.source == "average":
            source = next(v for v in plan.load_versions().values() if v.kind == "actual")
            closed = YEAR[: plan.closed_months(form.source_year)]
            if not closed:
                raise InputError(f"No months of {form.source_year} are closed yet, so there's no average to use.")
        else:
            source, closed = plan.find_version(form.source_version), ()
        cube = plan.load_planner(model, source, form.source_year).cube
        percent = read_percent(form.percent)
        cells = {}
        for account, month in leaves:
            item = model.accounts.items[account]
            if item.carries_from is not None:
                # A year starts with what the year before ended with.
                follows = form.source_year == form.year - 1
                value = cube.value(item.carries_from, (12,)) if follows else cube.value(account, (1,))
            else:
                value = cube.value(account, closed or (month,))
            if value is None:
                continue
            if not item.total_rule and item.carries_from is None:
                value = value / (len(closed) or 1) * (1 + percent)
            cells[account, month] = value.quantize(STEPS[item.format])
        if not any(cells.values()):
            raise InputError(f"{source.name} {form.source_year} has no numbers to fill in from.")
        plan.save(user.id, f"Filled {version.name} {form.year}", version, form.year, cells)

    @plan_routes.post("/undo", status_code=204)
    def undo(plan: Writing, user: SignedIn) -> None:
        plan.undo(user.id)

    @plan_routes.post("/example", status_code=204)
    def add_example(form: Example, plan: Writing, user: SignedIn) -> None:
        """Example numbers for every version when the whole plan is empty, or else for one empty version."""
        model = plan.load_model()
        if plan.is_empty():
            kinds = {version.kind: version.id for version in plan.load_versions().values()}
            cells = example(model, plan.template)
            if not any(cells.values()):
                raise InputError(NO_EXAMPLE)
            wanted = {(kinds[kind], form.year, *leaf): value for kind in cells for leaf, value in cells[kind].items()}
            plan.change(user.id, "Added example numbers", wanted)
            plan.close_months(form.year, CLOSED)
            return
        version = plan.find_version(form.version)
        planner = plan.load_planner(model, version, form.year)
        if not planner.is_empty(form.statement):
            raise InputError(f"{version.name} {form.year} already has numbers.")
        leaves = [leaf for top in tops_of(model, form.statement) for leaf in planner.leaves(top, YEAR)]
        cells = example_cells(plan, model, version, form.year, leaves)
        plan.save(user.id, f"Added example numbers, {version.name} {form.year}", version, form.year, cells)

    @plan_routes.get("/export")
    def export(
        plan: Reading,
        year: Annotated[int, Query(ge=2000, le=2100)],
        version: int,
        format: Literal["xlsx", "csv"] = "xlsx",
        statement: Statement = "income",
    ) -> Response:
        """Both statements as an Excel file, or one of them as CSV."""
        chosen = plan.find_version(version)
        planner = plan.load_planner(plan.load_model(), chosen, year)
        name = f"{plan.name} {chosen.name} {year}"
        if format == "csv":
            name += f" {STATEMENTS[statement]}"
            content = files.write_csv(views.grid(planner, None, "month", year, statement), year)
        else:
            grids = [(title, views.grid(planner, None, "month", year, key)) for key, title in STATEMENTS.items()]
            content = files.write_excel(grids, year)
        plain = re.sub(r"[^A-Za-z0-9 _.-]", "", name).strip()
        kinds = {"csv": "text/csv", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
        disposition = f"attachment; filename=\"{plain}.{format}\"; filename*=UTF-8''{quote(name, safe='')}.{format}"
        return Response(content, media_type=kinds[format], headers={"Content-Disposition": disposition})

    @plan_routes.post("/import/read")
    def read_file(content: Annotated[bytes, Depends(files.uploaded)], plan: Reading, user: SignedIn, access: Here) -> list[dict]:
        """What is in a file, and what each of its lines could become. Nothing is saved."""
        sheets = files.read(content)
        suggested = imports.suggest(plan.load_model(), sheets, access.may(Level.FULL, "setup"))
        return [
            {
                "name": sheet.name,
                "columns": sheet.columns,
                "ignored": sheet.ignored[:10],
                "unreadable": sheet.unreadable[:10],
                "rows": [
                    {"name": row.name, "indent": row.indent, "values": row.values} | hint
                    for row, hint in zip(sheet.rows, hints, strict=True)
                ],
            }
            for sheet, hints in zip(sheets, suggested, strict=True)
        ]

    @plan_routes.post("/import")
    def import_file(form: Import, plan: Writing, user: SignedIn, access: Here) -> dict:
        version = plan.find_version(form.version)
        sheets = [sheet.sheet() for sheet in form.sheets]
        with plan.db.transaction(force_rollback=form.check):
            return imports.put_in(plan, user.id, version, form.year, sheets, form.choices, access.may(Level.FULL, "setup"))

    @plan_routes.get("/accounting")
    def get_accounting(
        plan: Reading,
        user: SignedIn, access: Here,
        year: Annotated[int, Query(ge=2000, le=2100)],
        first: Annotated[int, Query(ge=1, le=12)],
        last: Annotated[int, Query(ge=1, le=12)],
    ) -> dict:
        """The ledger's accounts, and which line of the plan each one goes to."""
        access.need(Level.READ, BOOKS)
        return ledger.overview(plan, ledger.Months(year, first, last), access.may(Level.FULL, "setup"))

    @plan_routes.post("/accounting")
    def bring_in_actuals(form: FromAccounting, plan: Writing, user: SignedIn, access: Here) -> dict:
        access.need(Level.READ, BOOKS)
        if form.close and not access.may(Level.FULL, "setup"):
            raise HTTPException(403, "Only admins can close months.")
        months = ledger.Months(form.year, form.first, form.last)
        with plan.db.transaction(force_rollback=form.check):
            report = ledger.bring_in(plan, user.id, months, form.choices, access.may(Level.FULL, "setup"))
            if form.close and form.last > plan.closed_months(form.year):
                plan.close_months(form.year, form.last)
            return report

    @plan_routes.post("/scenarios")
    def add_scenario(form: NewScenario, plan: Writing) -> dict:
        return {"id": setup.add_scenario(plan, form.name, form.base)}

    @plan_routes.post("/scenarios/{version}/apply", status_code=204)
    def apply_scenario(version: int, plan: Writing, user: SignedIn) -> None:
        scenario = plan.find_version(version)
        if scenario.kind != "scenario":
            raise InputError("Only a scenario can be applied.")
        plan.apply_scenario(user.id, scenario)

    @plan_routes.post("/scenarios/{version}/delete", status_code=204)
    def delete_scenario(version: int, plan: Writing) -> None:
        setup.delete_scenario(plan, plan.find_version(version))

    @plan_routes.post("/accounts", status_code=204)
    def add_account(form: AccountForm, plan: Writing) -> None:
        setup.save_account(plan, None, **form.model_dump())

    @plan_routes.post("/accounts/{account}", status_code=204)
    def save_account(account: int, form: AccountForm, plan: Writing) -> None:
        setup.save_account(plan, account, **form.model_dump())

    @plan_routes.post("/accounts/{account}/delete", status_code=204)
    def delete_account(account: int, plan: Writing) -> None:
        setup.delete_account(plan, account)

    @plan_routes.post("/closed-months", status_code=204)
    def close_months(form: ClosedMonths, plan: Writing) -> None:
        plan.close_months(form.year, form.months)

    @plan_routes.post("/clear", status_code=204)
    def clear(plan: Writing, user: SignedIn) -> None:
        plan.clear(user.id)

    routes.include_router(plan_routes)
    return routes


def example_cells(plan: Plan, model: Model, version: store.Version, year: int, leaves: list[Leaf]) -> Cells:
    """The example numbers that fit in these cells. A scenario gets those of its base."""
    kind = plan.find_version(version.base_id).kind if version.base_id else version.kind
    numbers = example(model, plan.template, plan.closed_months(year) or CLOSED)[kind]
    found = {leaf: numbers[leaf] for leaf in leaves if leaf in numbers}
    if not found:
        raise InputError(NO_EXAMPLE)
    return found


def read_percent(typed: str) -> Decimal:
    text = typed.strip().removesuffix("%").strip()
    try:
        percent = Decimal(text.replace(",", "") or 0) / 100
    except ArithmeticError:
        raise InputError("Change by: enter a percentage, such as 5 or -3.") from None
    if not percent.is_finite() or not -1 <= percent <= 100:
        raise InputError("Change by: enter a percentage from -100 to 10,000.")
    return percent
