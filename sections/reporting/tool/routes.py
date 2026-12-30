"""The addresses that the reporting screen calls."""

import time
from collections.abc import Callable
from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request, Response
from psycopg import Connection
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from orinwon.access import Level, PageAccess, access_here
from orinwon.accounts import User
from orinwon.pages import InputError
from sections.accounting.ledger import books
from sections.accounting.ledger.routes import download, names_for, tidy

from . import automatic, fields, files, query, reports
from .data import Dataset, Store
from .formulas import CustomField
from .functions import FUNCTIONS
from .query import AGGREGATES, PERIODS, FilterSpec, Query
from .ready import REPORTS

Name = Annotated[str, Field(max_length=80)]


class InputForm(BaseModel):
    name: Name
    how: Literal["value", "expression"] = "value"


class FieldForm(BaseModel):
    id: int | None = None
    kind: Literal["measure", "column", "function"]
    table: Name = ""
    name: Name
    formula: str = Field(max_length=6000)
    format: Literal["", "money", "dollars", "number", "whole", "percent"] = ""
    about: str = Field("", max_length=300)
    inputs: list[InputForm] = Field([], max_length=8)
    version: int = 0
    # For a function: a formula that uses it, to see what comes out.
    sample: str = Field("", max_length=1000)

    def field(self, id: int | None) -> CustomField:
        inputs = tuple((one.name.strip(), one.how) for one in self.inputs) if self.kind == "function" else ()
        name = " ".join(self.name.split())
        return CustomField(f"#{id}" if id else "#0", self.kind, name, self.formula, self.table if self.kind != "function" else "", self.format, self.about, inputs)


class ReportForm(BaseModel):
    name: str = Field(max_length=120)
    summary: str = Field("", max_length=300)
    shared: bool = False
    version: int = 0
    definition: reports.Definition


class ValuesForm(BaseModel):
    field: str = Field(max_length=200)
    filters: list[FilterSpec] = Field([], max_length=60)
    search: str = Field("", max_length=100)
    limit: int = Field(200, ge=1, le=1000)
    # The tables that the visuals around it are about, so that a choice of years has the ones with something in them.
    beside: list[str] = Field([], max_length=60)


class OpenForm(BaseModel):
    # Each is a table of the database and a column there.
    fields: list[tuple[str, str]] = Field(max_length=2000)
    group: int
    on: bool


class DeleteForm(BaseModel):
    version: int


class ExportForm(BaseModel):
    query: Query
    title: str = Field("", max_length=200)
    format: Literal["xlsx", "csv"] = "xlsx"


def make_routes(pool: ConnectionPool, signed_in: Callable) -> APIRouter:
    routes = APIRouter()
    store = Store(pool)
    SignedIn = Annotated[User, Depends(signed_in)]
    Here = Annotated[PageAccess, Depends(access_here)]

    def database():
        with pool.connection() as db:
            yield db

    Db = Annotated[Connection, Depends(database, scope="function")]

    def visible(here: Here) -> Dataset:
        """The data that this person can see. Everything below works with nothing else."""
        return store.dataset(here.all)

    Data = Annotated[Dataset, Depends(visible)]

    def sees(data: Dataset) -> Callable[[str], bool]:
        known = {f"{table}[{column.name}]" for table, columns in data.visible.items() for column in columns}
        custom = {one["id"] for one in fields.described(data, fields.all_fields(data.fields)) if not one["error"]}
        return lambda field: field in known or field in custom

    def private(value: Any, response: Response) -> Any:
        response.headers["Cache-Control"] = "no-store"
        return tidy(value)

    @routes.get("/model")
    def get_model(data: Data, here: Here, response: Response) -> dict:
        """Every table and field that this person can use, and the functions for formulas."""
        formulas = here.may(Level.READ, "fields")
        custom = fields.all_fields(data.fields)
        versions = {f"#{row['id']}": row["version"] for row in data.fields}
        written = {one.id: one.formula for one in custom}
        return private({
            "today": data.today, "taken_at": data.taken_at,
            "tables": [
                {
                    "name": name, "section": data.all[name].section, "about": data.all[name].about, "lookup": data.all[name].is_lookup,
                    "links": [link for link in data.all[name].links if link in data.tables], "rows": data.tables[name].count,
                    "fields": [
                        {"id": f"{name}[{column.name}]", "name": column.name, "kind": column.kind, "about": column.about,
                         "admins": bool(here.all.is_admin and column.source and not column.opened)} for column in columns
                    ],
                }
                for name, columns in data.visible.items()
            ],
            "custom": [
                one | {"formula": written[one["id"]] if formulas else "", "version": versions.get(one["id"], 0)} for one in fields.described(data, custom)
            ],
            "functions": [
                {"name": one.name, "shape": one.shape, "about": one.about, "group": one.group} for one in FUNCTIONS.values()
            ] if formulas else [],
            "aggregates": {name: says for name, (_, says) in AGGREGATES.items()}, "periods": PERIODS, "formats": fields.FORMATS,
            "can": {"build": here.may(Level.FULL, "reports"), "formulas": formulas, "write": here.may(Level.FULL, "fields"), "admin": here.all.is_admin},
        }, response)  # fmt: skip

    # Numbers

    @routes.post("/query")
    def ask(form: Query, data: Data, response: Response) -> dict:
        start = time.perf_counter()
        found = query.answer(data, fields.all_fields(data.fields), form)
        return private(found | {"ms": round((time.perf_counter() - start) * 1000)}, response)

    @routes.post("/values")
    def get_values(form: ValuesForm, data: Data, response: Response) -> dict:
        return private(query.listed(data, fields.all_fields(data.fields), form.field, form.filters, form.search.strip(), form.limit, form.beside), response)

    @routes.post("/export")
    def export(form: ExportForm, data: Data, db: Db) -> Response:
        found = query.answer(data, fields.all_fields(data.fields), form.query)
        title = form.title.strip() or "Report"
        about = f"As of {date.today():%B %-d, %Y}" + (f". {found['more']:,} more rows aren't in this file" if found["more"] else "")
        return download(files.write(form.format, books.load_settings(db)["company"], title, about, found), title, form.format)

    # Reports

    @routes.get("/reports")
    def list_reports(db: Db, data: Data, user: SignedIn, request: Request, response: Response) -> dict:
        names = names_for(user, request)
        rows = reports.listed(db, user.id, user.is_admin)
        for row in rows:
            row["owner"] = names.get(row.pop("owner_id"), "")
        ready = [
            {"id": id, "name": one["name"], "summary": one["summary"], "pages": len(one["definition"]["pages"])}
            for id, one in REPORTS.items()
            if all(table in data.tables for table in one["tables"])
        ]
        return private({"reports": rows, "ready": ready}, response)

    @routes.get("/reports/{id}")
    def open_report(id: str, db: Db, data: Data, user: SignedIn, request: Request, response: Response) -> dict:
        if one := REPORTS.get(id):
            definition = reports.Definition.model_validate(one["definition"]).model_dump()
            return private({
                "id": id, "name": one["name"], "summary": one["summary"], "shared": True, "version": 0, "definition": definition,
                "ready": True, "can_change": False, "mine": False, "owner": "", "hidden": False,
            }, response)  # fmt: skip
        if not id.isdigit() or len(id) > 9:
            raise InputError("This report doesn't exist, or isn't shared with you.")
        row = reports.opened(db, user.id, user.is_admin, int(id), sees(data))
        row["owner"] = names_for(user, request).get(row.pop("owner_id"), "")
        return private(row | {"ready": False}, response)

    def save(db: Connection, user: User, data: Dataset, id: int | None, form: ReportForm) -> dict:
        found, version = reports.save(
            db, user.id, user.is_admin, id, form.version, form.name, form.summary, form.shared, form.definition, sees(data)
        )  # fmt: skip
        return {"id": found, "version": version}

    @routes.post("/reports")
    def add_report(form: ReportForm, db: Db, data: Data, user: SignedIn) -> dict:
        return save(db, user, data, None, form)

    @routes.post("/reports/{id}")
    def change_report(id: int, form: ReportForm, db: Db, data: Data, user: SignedIn) -> dict:
        return save(db, user, data, id, form)

    @routes.post("/reports/{id}/delete")
    def delete_report(id: int, db: Db, user: SignedIn) -> None:
        reports.delete(db, user.id, user.is_admin, id)

    # Custom fields and functions

    @routes.post("/check")
    def check(form: FieldForm, data: Data, response: Response) -> dict:
        known = fields.all_fields(data.fields)
        return private(fields.try_out(data, known, form.field(form.id), form.sample), response)

    @routes.get("/fields/{id}")
    def get_uses(id: int, db: Db, data: Data, user: SignedIn) -> dict:
        """Where a field is used, to know before it changes."""
        known = fields.all_fields(data.fields)
        one = next((one for one in known if one.id == f"#{id}"), None)
        seen = db.execute(
            "SELECT name FROM report_reports WHERE (shared OR owner_id = %s) AND definition::text LIKE %s ORDER BY lower(name)", (user.id, f'%"#{id}"%')
        ).fetchall()
        return {"fields": fields.users_of(known, one) if one else [], "reports": [row["name"] for row in seen]}

    @routes.post("/fields")
    def add_field(form: FieldForm, db: Db, data: Data, user: SignedIn) -> dict:
        id, broken = fields.save(db, user.id, data, None, 0, form.field(None))
        return {"id": f"#{id}", "broken": broken}

    @routes.post("/fields/{id}")
    def change_field(id: int, form: FieldForm, db: Db, data: Data, user: SignedIn) -> dict:
        _, broken = fields.save(db, user.id, data, id, form.version, form.field(id))
        return {"id": f"#{id}", "broken": broken}

    @routes.post("/fields/{id}/delete")
    def delete_field(id: int, form: DeleteForm, db: Db, user: SignedIn) -> None:
        fields.delete(db, user.id, id, form.version)

    # New fields. access.py has no rule for these addresses, so only admins get here.

    @routes.get("/new")
    def get_new(db: Db, data: Data, response: Response) -> dict:
        return private(automatic.overview(db, data.model), response)

    @routes.post("/new")
    def open_new(form: OpenForm, db: Db, data: Data) -> None:
        known = {column.source for table in data.all.values() for column in table.columns if column.source}
        if not set(form.fields) <= known:
            raise InputError("The database changed in the meantime. Load the page again.")
        automatic.open_to(db, form.fields, form.group, form.on)

    return routes
