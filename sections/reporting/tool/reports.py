"""Reports as people build them: pages with visuals on a grid, and filters."""

import json
from collections.abc import Callable
from typing import Annotated, Any, Literal

from psycopg import Connection
from pydantic import BaseModel, Field

from orinwon.pages import InputError

from .query import FilterSpec, SortSpec, ValueSpec

# The page is this many cells wide.
WIDTH = 24
Id = Annotated[str, Field(min_length=1, max_length=40, pattern=r"^[\w-]+$")]
Kind = Literal[
    "card", "column", "stacked-column", "bar", "stacked-bar", "line", "area", "scatter", "share", "table", "matrix", "slicer", "text",
]  # fmt: skip


class VisualForm(BaseModel):
    id: Id
    kind: Kind
    title: str = Field("", max_length=200)
    x: int = Field(ge=0, lt=WIDTH)
    y: int = Field(ge=0, le=400)
    w: int = Field(ge=2, le=WIDTH)
    h: int = Field(ge=1, le=60)
    groups: list[Annotated[str, Field(max_length=200)]] = Field([], max_length=12)
    series: str | None = Field(None, max_length=200)
    values: list[ValueSpec] = Field([], max_length=16)
    filters: list[FilterSpec] = Field([], max_length=20)
    # What a slicer starts with.
    picked: list[FilterSpec] = Field([], max_length=2)
    sort: SortSpec | None = None
    limit: int | None = Field(None, ge=1, le=5000)
    text: str = Field("", max_length=5000)
    # How it looks, such as whether numbers are written on the marks.
    options: dict[Annotated[str, Field(max_length=30)], bool | int | Annotated[str, Field(max_length=60)]] = Field({}, max_length=20)


class PageForm(BaseModel):
    id: Id
    name: str = Field(max_length=80)
    filters: list[FilterSpec] = Field([], max_length=20)
    visuals: list[VisualForm] = Field([], max_length=40)


class Definition(BaseModel):
    filters: list[FilterSpec] = Field([], max_length=20)
    pages: list[PageForm] = Field(min_length=1, max_length=20)


def _filters(definition: dict[str, Any]) -> list[dict[str, Any]]:
    found = list(definition["filters"])
    for page in definition["pages"]:
        found += page["filters"]
        for visual in page["visuals"]:
            found += visual["filters"] + visual["picked"]
    return found


def without_hidden(definition: dict[str, Any], sees: Callable[[str], bool]) -> bool:
    """Takes out filter values of fields that this person can't see, since those can be names or amounts."""
    hidden = False
    for one in _filters(definition):
        if not sees(one["field"]):
            one.update(values=[], low=None, high=None, text="", hidden=True)
            hidden = True
    return hidden


def _find(db: Connection, user_id: int, is_admin: bool, id: int, change: bool = False) -> dict[str, Any]:
    row = db.execute("SELECT * FROM report_reports WHERE id = %s" + (" FOR UPDATE" if change else ""), (id,)).fetchone()
    # Someone else's private report is as good as not there, also for admins.
    if not row or not (row["shared"] or row["owner_id"] == user_id or (is_admin and row["owner_id"] is None)):
        raise InputError("This report doesn't exist, or isn't shared with you.")
    if change and not (is_admin or row["owner_id"] == user_id):
        raise InputError("Only whoever made this report or an admin can change it. Save your own copy instead.")
    return row


def listed(db: Connection, user_id: int, is_admin: bool) -> list[dict[str, Any]]:
    return db.execute(
        """
        SELECT id, name, summary, owner_id, shared, updated_at, owner_id IS NOT DISTINCT FROM %(user)s AS mine,
               owner_id IS NOT DISTINCT FROM %(user)s OR %(admin)s AS can_change, jsonb_array_length(definition->'pages') AS pages
        FROM report_reports WHERE shared OR owner_id = %(user)s OR (%(admin)s AND owner_id IS NULL) ORDER BY updated_at DESC
        """,
        {"user": user_id, "admin": is_admin},
    ).fetchall()


def opened(db: Connection, user_id: int, is_admin: bool, id: int, sees: Callable[[str], bool]) -> dict[str, Any]:
    row = _find(db, user_id, is_admin, id)
    row["hidden"] = without_hidden(row["definition"], sees)
    row["mine"] = row["owner_id"] == user_id
    row["can_change"] = (row["mine"] or is_admin) and not row["hidden"]
    return row


def save(
    db: Connection, user_id: int, is_admin: bool, id: int | None, version: int, name: str, summary: str, shared: bool, definition: Definition,
    sees: Callable[[str], bool],
) -> tuple[int, int]:  # fmt: skip
    name = " ".join(name.split())
    if not name:
        raise InputError("Give the report a name.")
    values = {"name": name, "summary": summary.strip(), "shared": shared, "definition": definition.model_dump_json(), "user": user_id, "id": id}
    if id is None:
        row = db.execute(
            """
            INSERT INTO report_reports (name, summary, shared, definition, owner_id)
            VALUES (%(name)s, %(summary)s, %(shared)s, %(definition)s, %(user)s) RETURNING id, version
            """,
            values,
        ).fetchone()
        return row["id"], row["version"]
    before = _find(db, user_id, is_admin, id, True)
    if before["version"] != version:
        raise InputError("This report was changed somewhere else in the meantime. Save yours as a copy, or open it again.")
    if without_hidden(json.loads(json.dumps(before["definition"])), sees):
        raise InputError("This report has filters on fields that you can't see, so you can't change it. Save your own copy instead.")
    row = db.execute(
        """
        UPDATE report_reports SET name = %(name)s, summary = %(summary)s, shared = %(shared)s, definition = %(definition)s,
            version = version + 1, updated_at = now() WHERE id = %(id)s RETURNING id, version
        """,
        values,
    ).fetchone()
    return row["id"], row["version"]


def delete(db: Connection, user_id: int, is_admin: bool, id: int) -> None:
    _find(db, user_id, is_admin, id, True)
    db.execute("DELETE FROM report_reports WHERE id = %s", (id,))
