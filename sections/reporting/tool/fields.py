"""Measures, calculated columns and functions that people write: reading, checking and keeping them."""

import json
import re
from collections.abc import Iterable, Sequence
from typing import Any

from psycopg import Connection
from psycopg.errors import UniqueViolation

from orinwon.pages import InputError

from . import language
from .data import Clock, Context, Dataset, Slow
from .formulas import Compiler, CustomField, FormulaError, Passed, Rowset, Scalar, Scope, Variable, type_of
from .functions import ERRORS, FUNCTIONS, INTERVALS
from .language import Bracket, Call, Let, Name, Node, Ref
from .query import careful, wire
from .ready import FIELDS

KINDS = {"measure": "measure", "column": "calculated column", "function": "function"}
FORMATS = {"": "Automatic", "money": "Money", "dollars": "Money without cents", "number": "Number", "whole": "Whole number", "percent": "Percent"}
WORDS = {"VAR", "RETURN", "IN", "NOT", "TRUE", "FALSE", "ASC", "DESC", "SKIP", "DENSE", "WEEK", *INTERVALS}
MOST = 500


def from_row(row: dict[str, Any]) -> CustomField:
    inputs = tuple((one["name"], one["how"]) for one in row["inputs"])
    return CustomField(f"#{row['id']}", row["kind"], row["name"], row["formula"], row["table_name"], row["format"], row["about"], inputs)


def all_fields(rows: Iterable[dict[str, Any]]) -> list[CustomField]:
    """Those that come with the tool, and everyone's own. An own one takes the place of a ready one with its name."""
    own = [from_row(row) for row in rows]
    taken = {(one.kind, one.name.lower()) for one in own}
    return [*(one for one in FIELDS if (one.kind, one.name.lower()) not in taken), *own]


# Checking


def described(data: Dataset, fields: Sequence[CustomField]) -> list[dict[str, Any]]:
    """What each field gives for this person, or why they can't use it."""
    found, compiler = [], Compiler(data, fields, live=False)
    for one in fields:
        type, kind, error = "", one.format, ""
        try:
            type, kind = _type(compiler, one)
        except FormulaError as problem:
            error = str(problem)
        found.append({
            "id": one.id, "kind": one.kind, "name": one.name, "table": one.table, "about": one.about, "type": type, "shown": kind or type, "format": one.format,
            "ready": one.ready, "error": error, "inputs": [{"name": name, "how": how} for name, how in one.inputs],
        })  # fmt: skip
    return found


def _type(compiler: Compiler, one: CustomField) -> tuple[str, str]:
    compiler._nodes = 0
    if one.kind == "function":
        compiler._open.append(f"{one.name}()")
        try:
            look_over(compiler, one)
        finally:
            compiler._open.pop()
        return "", ""
    if one.kind == "column":
        compiler.table_named(one.table)
        column = compiler.calculated(one)
        return column.type, column.kind
    scalar = compiler.measure(one)
    return scalar.type, scalar.kind


def look_over(compiler: Compiler, made: CustomField) -> None:
    """Checks the formula of a function, whose inputs aren't known until it is used."""
    body = language.read(made.formula)
    if all(how == "value" for _, how in made.inputs):
        names = {name.lower(): Variable(place, Scalar("any", lambda *_: None)) for place, (name, _) in enumerate(made.inputs)}
        compiler.anything(body, Scope(names=names, slots=len(names)))
        return
    inputs = {name.lower() for name, _ in made.inputs}

    def visit(node: Node, names: set[str]) -> None:
        match node:
            case Ref(at, table, column):
                compiler.column_named(compiler.table_named(table, at), column, at)
            case Bracket(at, name) if name.lower() not in compiler.measures:
                raise FormulaError(f"There's no measure named {name}. A column needs its table, such as Ledger[Amount].", at)
            case Name(at, name, quoted) if quoted or not (name.lower() in names or name.upper() in WORDS):
                compiler.table_named(name, at)
            case Let(_, lets, result):
                for name, value in lets:
                    visit(value, names)
                    names = names | {name.lower()}
                visit(result, names)
            case Call(at, name, args):
                known, own = FUNCTIONS.get(name), compiler.functions.get(name)
                if not known and not own:
                    # This says it with a suggestion.
                    compiler.call(node, Scope())
                if own and own.id == made.id:
                    raise FormulaError(f"{made.name} can't use itself.", at)
                least, most = known.counts if known else (len(own.inputs),) * 2
                if not least <= len(args) <= most:
                    shape = known.shape if known else f"{own.name}({', '.join(one for one, _ in own.inputs)})"
                    raise FormulaError(f"{name} is written as {shape}.", at)
                for arg in args:
                    visit(arg, names)
            case _:
                for part in _parts(node):
                    visit(part, names)

    visit(body, inputs)


def _parts(node: Node) -> Iterable[Node]:
    for name in getattr(node, "__dataclass_fields__", ()):
        value = getattr(node, name)
        if isinstance(value, Node):
            yield value
        elif isinstance(value, tuple):
            yield from (one for one in value if isinstance(one, Node))


def try_out(data: Dataset, fields: Sequence[CustomField], draft: CustomField, sample: str = "") -> dict[str, Any]:
    """What a formula gives, before it is saved. A mistake comes with its place in the formula."""
    others = [one for one in fields if one.id != draft.id]
    result: dict[str, Any] = {"error": "", "at": None, "in_sample": False, "type": "", "shown": draft.format, "value": None, "rows": []}
    checked = False
    try:
        _names(data, draft, others)
        with_it = [*others, draft]

        def look() -> None:
            nonlocal checked
            type, kind = _type(Compiler(data, with_it, live=False), draft)
            _shown_as(draft, type)
            result.update(type=type, shown=kind or type)
            checked = True

        careful(look)
        if draft.kind == "function":
            if sample.strip():
                careful(lambda: _sample(data, with_it, sample, result))
        elif draft.kind == "measure":
            careful(lambda: result.update(value=wire(Compiler(data, with_it).measure(draft).run(Context(data, Clock()), (), ()))))
        else:
            careful(lambda: _some_rows(data, with_it, draft, result))
    except Slow as problem:
        result["error"] = str(problem)
    except FormulaError as problem:
        result.update(error=str(problem), at=problem.at, in_sample=draft.kind == "function" and checked)
    # Whether it can be saved. Something that only goes wrong with today's data can.
    result["fits"] = checked
    return result


def _sample(data: Dataset, fields: Sequence[CustomField], sample: str, result: dict[str, Any]) -> None:
    compiler = Compiler(data, fields)
    found = compiler.anything(language.read(sample), Scope())
    if isinstance(found, Rowset):
        raise FormulaError("This gives a table. Count or add up its rows to see a value, such as with COUNTROWS.")
    result.update(value=wire(found.run(Context(data, Clock()), (), ())), type=found.type, shown=found.kind or found.type)


def _some_rows(data: Dataset, fields: Sequence[CustomField], draft: CustomField, result: dict[str, Any]) -> None:
    """The first different values of a calculated column."""
    values, _ = Compiler(data, fields).work_out_column(draft.table, draft.formula)
    result["rows"] = [wire(value) for value in list(dict.fromkeys(values[: data.tables[draft.table].count]))[:8]]


def _shown_as(draft: CustomField, type: str) -> None:
    if draft.format and type not in ("number", "any"):
        raise FormulaError(f"This gives {type if type != 'yes' else 'true or false'}, which can't be shown as {FORMATS[draft.format].lower()}. Use Automatic.")


def _names(data: Dataset, draft: CustomField, others: Sequence[CustomField]) -> None:
    """Whether the names can be told apart in formulas."""
    if draft.kind == "function":
        for name, what in ((draft.name, "The name of a function"), *((name, "The name of an input") for name, _ in draft.inputs)):
            if not re.fullmatch(r"[^\W\d]\w*", name):
                raise FormulaError(f"{what} can only have letters, numbers and _, and starts with a letter.")
            if name.upper() in WORDS:
                raise FormulaError(f"{name} has a meaning in formulas already. Pick another name.")
        if draft.name.upper() in FUNCTIONS:
            raise FormulaError(f"There is a function named {draft.name.upper()} already.")
        inputs = [name.lower() for name, _ in draft.inputs]
        if len(set(inputs)) < len(inputs):
            raise FormulaError("Two inputs have the same name.")
        if clash := next((name for name, _ in draft.inputs if name.lower() in {table.lower() for table in data.all}), None):
            raise FormulaError(f"{clash} is a table. Give the input another name.")
    elif re.search(r"[\[\]\"'#]", draft.name):
        raise FormulaError("A name can't have brackets, quotes or #.")
    if draft.kind == "column":
        if draft.table not in data.all:
            raise FormulaError("Pick the table that the column is for.")
        if any(column.name.lower() == draft.name.lower() for column in data.all[draft.table].columns):
            raise FormulaError(f"{draft.table} has a field named {draft.name} already.")
    same = [one for one in others if one.kind == draft.kind and one.name.lower() == draft.name.lower() and not one.ready]
    if any(draft.kind != "column" or one.table == draft.table for one in same):
        raise FormulaError(f"There is a {KINDS[draft.kind]} named {draft.name} already.")


# Keeping


def save(db: Connection, user_id: int, data: Dataset, id: int | None, version: int, form: CustomField) -> tuple[int, list[str]]:
    """The id, and the names of other fields that don't work anymore because of the change."""
    db.execute("LOCK TABLE report_fields IN SHARE ROW EXCLUSIVE MODE")
    rows = db.execute("SELECT * FROM report_fields ORDER BY id").fetchall()
    before = next((row for row in rows if row["id"] == id), None)
    if id is not None and not before:
        raise InputError("Someone deleted this in the meantime.")
    if before and before["version"] != version:
        raise InputError("Someone else changed this in the meantime. Open it again to see how it is now.")
    if before and before["kind"] != form.kind:
        raise InputError("What kind of field it is can't change. Make a new one.")
    if not before and len(rows) >= MOST:
        raise InputError(f"There can be up to {MOST} fields and functions. Delete some first.")
    if before and before["table_name"] != form.table and form.kind == "column":
        raise InputError("A calculated column can't move to another table. Make a new one.")
    name = " ".join(form.name.split())
    if not name:
        raise InputError("Give it a name.")
    draft = CustomField(f"#{id}" if id else "#0", form.kind, name, form.formula.strip(), form.table, form.format, form.about.strip(), form.inputs)
    others = [one for one in all_fields(rows) if one.id != draft.id]
    checked = try_out(data, [*others, draft], draft)
    if not checked["fits"]:
        raise InputError(checked["error"])
    working = {one["id"] for one in described(data, all_fields(rows)) if not one["error"]}
    values = {
        "kind": draft.kind, "table": draft.table, "name": draft.name, "formula": draft.formula, "format": draft.format, "about": draft.about,
        "inputs": json.dumps([{"name": one, "how": how} for one, how in draft.inputs]), "user": user_id, "id": id,
    }  # fmt: skip
    try:
        if before:
            db.execute(
                """
                UPDATE report_fields SET table_name = %(table)s, name = %(name)s, formula = %(formula)s, format = %(format)s, about = %(about)s,
                    inputs = %(inputs)s, version = version + 1, updated_at = now() WHERE id = %(id)s
                """,
                values,
            )
            if before["name"] != draft.name:
                _rename(db, rows, before, draft.name)
        else:
            id = db.execute(
                """
                INSERT INTO report_fields (kind, table_name, name, formula, format, about, inputs, owner_id)
                VALUES (%(kind)s, %(table)s, %(name)s, %(formula)s, %(format)s, %(about)s, %(inputs)s, %(user)s) RETURNING id
                """,
                values,
            ).fetchone()["id"]
    except UniqueViolation:
        raise InputError(f"There is a {KINDS[draft.kind]} named {draft.name} already.") from None
    after = described(data, all_fields(db.execute("SELECT * FROM report_fields ORDER BY id").fetchall()))
    return id, [one["name"] for one in after if one["error"] and one["id"] in working]


def _rename(db: Connection, rows: Sequence[dict[str, Any]], before: dict[str, Any], new: str) -> None:
    """Puts the new name in every formula that has the old one."""
    for row in db.execute("SELECT id, kind, table_name, formula FROM report_fields").fetchall():
        inside = row["table_name"] if row["kind"] == "column" else None
        changed = language.rename(row["formula"], before["name"], new, before["kind"], before["table_name"], inside)
        if changed != row["formula"]:
            db.execute("UPDATE report_fields SET formula = %s, version = version + (id <> %s)::int WHERE id = %s", (changed, before["id"], row["id"]))


def users_of(fields: Iterable[CustomField], one: CustomField) -> list[str]:
    """The names of other fields whose formulas use this one."""
    found = []
    for other in fields:
        inside = other.table if other.kind == "column" else None
        if other.id != one.id and language.rename(other.formula, one.name, "\0", one.kind, one.table, inside) != other.formula:
            found.append(other.name)
    return found


def delete(db: Connection, user_id: int, id: int, version: int) -> None:
    db.execute("LOCK TABLE report_fields IN SHARE ROW EXCLUSIVE MODE")
    rows = db.execute("SELECT * FROM report_fields ORDER BY id").fetchall()
    row = next((row for row in rows if row["id"] == id), None)
    if not row:
        return
    if row["version"] != version:
        raise InputError("Someone else changed this in the meantime. Open it again to see how it is now.")
    used = [f"“{name}”" for name in users_of(map(from_row, rows), from_row(row))]
    for report in db.execute(
        "SELECT name, shared OR owner_id = %s AS seen FROM report_reports WHERE definition::text LIKE %s ORDER BY lower(name)", (user_id, f'%"#{id}"%')
    ).fetchall():
        used.append(f"the report “{report['name']}”" if report["seen"] else "someone's private report")
    if used:
        names = list(dict.fromkeys(used))
        raise InputError(f"This is still used by {', '.join(names[:4])}{' and others' if len(names) > 4 else ''}. Take it out there first.")
    db.execute("DELETE FROM report_fields WHERE id = %s", (id,))


__all__ = ["FORMATS", "Passed", "all_fields", "delete", "described", "save", "try_out", "type_of", "users_of"]
