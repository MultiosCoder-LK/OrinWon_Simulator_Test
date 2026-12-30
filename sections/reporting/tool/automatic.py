"""New tables and columns of the database, which become fields of reports by themselves.

known.py has the columns that somebody looked at already. Whatever else is in the database is new. A new column
joins the table of reports that it belongs to, and a new table becomes a table of reports. Only admins see them,
until an admin says which user groups do.

Logins, Social Security and taxpayer numbers, bank details, birth dates and home addresses are told by their names,
and by what is in them. Nobody can know this for sure from a name, which is why new fields start with admins only.
A migration can also say it, with COMMENT ON COLUMN … IS 'Private'. Any other comment explains the field to readers.
"""

import re
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from decimal import Decimal

import psycopg
from psycopg import Connection, sql
from psycopg.rows import dict_row, tuple_row

from .catalog import DATE, TABLES, Column, Table
from .known import KNOWN

# The tables of the website itself: logins, user groups, and this tool.
OWN = {"applied_changes", "users", "sessions", "passcodes", "user_groups", "user_group_members", "report_reports", "report_fields", "report_openings"}

# Which field of a table in reports has the rows of a table in the database, as links between tables need.
LOOKUPS = {"pay_employees": "Employees", "ledger_accounts": "Accounts", "ledger_parties": "Customers and Vendors", "pay_labor": "Labor Accounts"}

SECTIONS = {"ledger": "Accounting", "pay": "Payroll", "hr": "HR", "plan": "Finance", "plans": "Finance", "travel": "Travel & Expense"}

LABELS = ("name", "title", "label", "code", "number")
AUDIT = {"at", "created", "updated", "changed", "modified", "deleted"}

WHOLE, NUMERIC = {"int2", "int4", "int8"}, {"numeric", "float4", "float8", "money"}
TEXT = {"text", "varchar", "bpchar", "citext"}
MONEY = set(
    "amount balance budget charge charges cost costs credit debit deposit discount expense expenses fee fees paid pay premium price rent "
    "revenue salary spent subtotal total value wage wages".split()
)
NOT_MONEY = {"count", "days", "hours", "miles", "minutes", "months", "percent", "pct", "quantity", "rate", "ratio", "score", "units", "weight", "years"}

LOGIN = re.compile(
    r"(^|_)(pass(words?|wd|codes?|phrases?|keys?)|pwd|secrets?|tokens?|hash(es|ed)?|encrypted|cipher|salt|otp|totp|mfa|pin|pins|logins?)(_|$)"
    r"|(private|api|access|secret|signing|encryption|recovery)_?(keys?|codes?)(_|$)|passw(or)?d|passcode"
)
IDENTITY = re.compile(
    r"(^|_)(ssns?|ssn\d*|itins?|tins?|eins?|fein|passports?|taxids?)(_|$|\d)|social_?sec|social_?(number|no|num)(_|$)"
    r"|tax(payer)?_?(id|number|no|num|identification)(_|$)|national_?id|drivers?_?(licen[sc]e|permit)|(green|residence)_?card"
)
BANK = re.compile(
    r"(^|_)(banks?|routing|iban|swift|bic|cvv|cvc|aba|ach|acct)(_|$)|bank_?acc|(account|card)_?(number|no|num|digits|last_?4)(_|$)|(credit|debit)_?card|direct_?deposit"
)
BIRTH = re.compile(r"(^|_)(birth\w*|dob|born)(_|$)|birth_?da(y|te)")
HOME = re.compile(r"(^|_)home(_|$)")
ADDRESS = re.compile(r"(^|_)(address\w*|street\w*|zip\w*|postal\w*|postcode|apartment|city)(_|$)")
# 123-45-6789 and 12-3456789, as Social Security and employer numbers are written.
NUMBERS_IN_TEXT = re.compile(r"(?<![\d-])(\d{3}-\d{2}-\d{4}|\d{2}-\d{7})(?![\d-])")


@dataclass(frozen=True)
class Found:
    """A column of the database."""

    table: str
    name: str
    type: str
    scale: int | None
    required: bool
    comment: str


@dataclass
class Model:
    """Everything that reports can use, with what was found."""

    tables: dict[str, Table]
    # The new columns that aren't fields, each with the reason.
    left_out: list[dict[str, str]] = field(default_factory=list)


def words(name: str) -> str:
    """The name in small letters with _ between its words, however it was written."""
    return re.sub(r"[^a-z0-9]+", "_", re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower()).strip("_")


def private_name(name: str) -> str:
    """Why nobody may see something with this name, or nothing."""
    name = words(name)
    for pattern, why in ((LOGIN, "Login details"), (IDENTITY, "Social Security, taxpayer or ID numbers"), (BANK, "Bank or card details"), (BIRTH, "Birth dates")):
        if pattern.search(name):
            return why
    return ""


def _title(name: str) -> str:
    return words(name).replace("_", " ").capitalize()


def _is_private(comment: str) -> bool:
    return bool(re.match(r"\s*private\b", comment, re.IGNORECASE))


class _Database:
    """What the database says about its tables."""

    def __init__(self, db: Connection) -> None:
        with db.cursor(row_factory=dict_row) as cursor:
            rows = cursor.execute(
                """
                SELECT relname, attname, attnotnull, coalesce(col_description(kind.oid, attnum), '') AS about,
                       coalesce(obj_description(kind.oid, 'pg_class'), '') AS table_about, base.typtype,
                       CASE WHEN base.typtype = 'e' THEN 'text' ELSE base.typname END AS type,
                       CASE WHEN atttypmod > 4 AND base.typname = 'numeric' THEN (atttypmod - 4) & 65535 END AS scale
                FROM pg_class AS kind JOIN pg_attribute ON attrelid = kind.oid AND attnum > 0 AND NOT attisdropped
                JOIN pg_type AS own ON own.oid = atttypid
                JOIN pg_type AS base ON base.oid = CASE WHEN own.typtype = 'd' THEN own.typbasetype ELSE own.oid END
                WHERE relnamespace = current_schema()::regnamespace AND relkind IN ('r', 'p') AND NOT relispartition
                ORDER BY relname, attnum
                """
            ).fetchall()
            keys = cursor.execute(
                """
                SELECT contype, one.relname AS from_table, mine.attname AS from_column, other.relname AS to_table, theirs.attname AS to_column
                FROM pg_constraint JOIN pg_class AS one ON one.oid = conrelid
                JOIN pg_attribute AS mine ON mine.attrelid = conrelid AND mine.attnum = conkey[1]
                LEFT JOIN pg_class AS other ON other.oid = confrelid
                LEFT JOIN pg_attribute AS theirs ON theirs.attrelid = confrelid AND theirs.attnum = confkey[1]
                WHERE contype IN ('p', 'f') AND cardinality(conkey) = 1 AND one.relnamespace = current_schema()::regnamespace
                """
            ).fetchall()
        self.columns: dict[str, dict[str, Found]] = defaultdict(dict)
        self.about: dict[str, str] = {}
        for row in rows:
            self.columns[row["relname"]][row["attname"]] = Found(
                row["relname"], row["attname"], row["type"], row["scale"], row["attnotnull"], row["about"]
            )
            self.about[row["relname"]] = row["table_about"]
        self.key = {row["from_table"]: row["from_column"] for row in keys if row["contype"] == "p"}
        self.links = {(row["from_table"], row["from_column"]): (row["to_table"], row["to_column"]) for row in keys if row["contype"] == "f"}

    def is_about_people(self, table: str) -> bool:
        return "employee" in words(table) or any(name == table and to == "pay_employees" for (name, _), (to, _) in self.links.items())

    def why_private(self, one: Found) -> str:
        if _is_private(one.comment) or _is_private(self.about[one.table]):
            return "Marked as private in the database"
        if why := private_name(one.table) or private_name(one.name):
            return why
        name = words(one.name)
        if HOME.search(name) or (ADDRESS.search(name) and self.is_about_people(one.table)):
            return "Home addresses"
        return ""

    def label(self, table: str) -> str | None:
        """The column that tells the rows of a table apart for a reader, such as its name."""
        if table in OWN:
            return None
        for name in LABELS:
            one = self.columns[table].get(name)
            if one and one.type in TEXT | WHOLE and not self.why_private(one):
                return name
        return None


@dataclass
class _Field:
    """A new column on its way to being a field."""

    source: Found
    name: str
    kind: str
    # What to read, with `mine` as the table itself.
    read: sql.Composable
    join: sql.Composable | None = None
    values: list = field(default_factory=list)


def _kind(one: Found) -> tuple[str, sql.Composable] | None:
    """How a column is shown, and how it is read. None for what a report can't show, such as a file."""
    column = sql.Identifier("mine", one.name)
    if one.type in WHOLE:
        return "whole", column
    if one.type in NUMERIC:
        parts = set(words(one.name).split("_"))
        money = one.type == "money" or (parts & MONEY and not parts & NOT_MONEY)
        return "money" if money else "whole" if one.scale == 0 else "number", sql.SQL("{}::numeric").format(column)
    if one.type in TEXT:
        return "text", sql.SQL("{}::text").format(column)
    if one.type == "bool":
        return "yes", column
    if one.type in ("date", "timestamp", "timestamptz"):
        return "date", sql.SQL("CASE WHEN isfinite({0}) THEN {0}::date END").format(column)
    if one.type == "time":
        return "text", sql.SQL("to_char({}, 'HH24:MI')").format(column)
    return None


def _clean(value: object) -> object:
    """Numbers that aren't any would spoil every total."""
    return None if isinstance(value, Decimal) and not value.is_finite() else value


class _Finder:
    def __init__(self, db: Connection, custom: Iterable[Mapping], openings: Mapping[tuple[str, str], frozenset[int]]) -> None:
        self.db = db
        self.base = _Database(db)
        self.openings = openings
        self.model = Model(dict(TABLES))
        # The names that calculated columns have, which a field can't have too.
        self.taken: dict[str, set[str]] = defaultdict(set)
        for one in custom:
            if one["kind"] == "column":
                self.taken[one["table_name"]].add(one["name"].lower())

    def leave_out(self, one: Found, why: str) -> None:
        self.model.left_out.append({"table": one.table, "column": one.name, "why": why})

    def run(self) -> Model:
        for table in sorted(self.base.columns):
            if table in OWN:
                continue
            fresh = [one for name, one in self.base.columns[table].items() if name not in KNOWN.get(table, "").split()]
            homes = [(home, by) for home in TABLES.values() if (by := home.sources.get(table))] if table in KNOWN else []
            if not fresh:
                continue
            key = self.base.key.get(table)
            if homes and key:
                self.extend(homes, key, fresh)
            else:
                self.add(table, fresh)
        return self.model

    def fields(self, fresh: Iterable[Found]) -> list[_Field]:
        """The columns that can be fields, without values yet."""
        found = []
        for one in fresh:
            why = self.base.why_private(one)
            link = self.base.links.get((one.table, one.name))
            if why:
                self.leave_out(one, why)
            elif link:
                to, target = link
                label = self.base.label(to)
                if not label:
                    self.leave_out(one, "Who has which login" if to == "users" else f"A link to {to}, which has no name to show")
                    continue
                other = f"to_{len(found)}"
                join = sql.SQL(" LEFT JOIN {} AS {} ON {} = {}").format(
                    sql.Identifier(to), sql.Identifier(other), sql.Identifier(other, target), sql.Identifier("mine", one.name)
                )
                name = _title(re.sub(r"_id$", "", words(one.name)))
                found.append(_Field(one, name, "text", sql.SQL("{}::text").format(sql.Identifier(other, label)), join))
            elif one.name == self.base.key.get(one.table) and one.type in WHOLE or words(one.name).endswith("_id") or one.type == "uuid":
                self.leave_out(one, "A number that only the database uses")
            elif shown := _kind(one):
                found.append(_Field(one, _title(one.name), *shown))
            else:
                self.leave_out(one, "Files, lists and settings can't be shown in a report")
        return found

    def read(self, table: str, fields: list[_Field], more: list[str]) -> list[tuple] | None:
        """The rows of a table: the columns in `more` as they are, and then the fields. It drops what turns out to be private."""
        query = sql.SQL("SELECT {} FROM {} AS mine").format(
            sql.SQL(", ").join([*(sql.Identifier("mine", name) for name in more), *(one.read for one in fields)]), sql.Identifier(table)
        ) + sql.Composed([one.join for one in fields if one.join])  # fmt: skip
        if key := self.base.key.get(table):
            query += sql.SQL(" ORDER BY {}").format(sql.Identifier("mine", key))
        try:
            # Something odd in a new table shouldn't take the other reports down.
            with self.db.transaction(), self.db.cursor(row_factory=tuple_row) as cursor:
                rows = [tuple(map(_clean, row)) for row in cursor.execute(query).fetchall()]
        except psycopg.Error:
            for one in fields:
                self.leave_out(one.source, "It couldn't be read")
            return None
        start = len(more)
        drop = set()
        for place, one in enumerate(fields, start):
            if one.kind == "text" and any(value and NUMBERS_IN_TEXT.search(value) for value in (row[place] for row in rows)):
                self.leave_out(one.source, "Has Social Security or taxpayer numbers in it")
                drop.add(place)
        if drop:
            fields[:] = [one for place, one in enumerate(fields, start) if place not in drop]
            rows = [tuple(value for place, value in enumerate(row) if place not in drop) for row in rows]
        return rows

    def column(self, one: _Field, table: str, used: set[str]) -> Column:
        """With a name that nothing else in the table has. The same change to the database always gives the same name."""
        name = one.name
        if name.lower() in used or name.lower() in self.taken[table]:
            name = f"{name} ({words(one.source.table).replace('_', ' ')})"
        while name.lower() in used or name.lower() in self.taken[table]:
            name += " 2"
        used.add(name.lower())
        source = (one.source.table, one.source.name)
        return Column(name, one.kind, one.source.comment, source=source, opened=self.openings.get(source, frozenset()))

    def extend(self, homes: list[tuple[Table, str]], key: str, fresh: list[Found]) -> None:
        """New columns of a table that reports have already."""
        table, fields = fresh[0].table, self.fields(fresh)
        rows = self.read(table, fields, [key]) if fields else None
        if rows is None or not fields:
            return
        found = {row[0]: row[1:] for row in rows}
        for home, by in homes:
            now = self.model.tables[home.name]
            used = {column.name.lower() for column in now.columns}
            columns = tuple(self.column(one, home.name, used) for one in fields)
            place = next(place for place, column in enumerate(now.columns) if column.name == by)
            self.model.tables[home.name] = replace(now, columns=(*now.columns, *columns), load=_with_more(now.load, place, found, len(columns)))

    def add(self, table: str, fresh: list[Found]) -> None:
        """A new table, or new columns of one that no table in reports is about."""
        columns, links, new = self.base.columns[table], {}, fresh
        for name, (to, target) in sorted(((name, link) for (one, name), link in self.base.links.items() if one == table), key=lambda pair: list(columns).index(pair[0])):
            lookup = LOOKUPS.get(to)
            if lookup and target == self.base.key.get(to) and (lookup not in links or name == "employee_id"):
                links[lookup] = name
        if label := self.base.label(table):
            if columns[label] not in fresh:
                # Without the name, nobody could tell what the new column belongs to.
                fresh = [columns[label], *fresh]
        # What the link says already isn't a field as well.
        fields = self.fields(one for one in fresh if one.name not in links.values())
        if not fields:
            return
        days = [one for one in fields if one.kind == "date"]
        days.sort(key=lambda one: (bool(set(words(one.source.name).split("_")) & AUDIT), not one.source.required))
        more = list(links.values())
        rows = self.read(table, fields, more)
        if rows is None or not any(one.source in new for one in fields):
            return
        name = self.table_name(table)
        used: set[str] = set()
        shown = {id(one): self.column(one, name, used) for one in fields}
        dated = [shown[id(one)].name for one in days if id(one) in shown]
        hidden = tuple(Column(f"_link_{place}", "whole", hidden=True) for place in range(len(more)))
        linked = {lookup: f"_link_{place}" for place, lookup in enumerate(links)}
        comment = "" if _is_private(self.base.about[table]) else self.base.about[table]
        self.model.tables[name] = Table(
            name, SECTIONS.get(words(table).split("_")[0], "Other"), comment or f"From the table {table} in the database", (*hidden, *shown.values()),
            lambda db: rows, links=linked | ({DATE: dated[0]} if dated else {}), spare_links={DATE: dated[1]} if len(dated) > 1 else {}, automatic=True,
        )  # fmt: skip

    def table_name(self, table: str) -> str:
        parts = words(table).split("_")
        short = parts[1:] if parts[0] in SECTIONS and len(parts) > 1 else parts
        names = {name.lower() for name in self.model.tables}
        for some in (short, parts):
            name = " ".join(some).title()
            if name.lower() not in names:
                return name
        return f"{name} ({table})"


def _with_more(load: Callable, place: int, found: Mapping, size: int) -> Callable[[Connection], Iterable[tuple]]:
    nothing = (None,) * size
    return lambda db: (tuple(row) + found.get(row[place], nothing) for row in load(db))


def find(db: Connection, custom: Iterable[Mapping]) -> Model:
    """Every table of reports: those of catalog.py, with what is new in the database."""
    openings: dict[tuple[str, str], set[int]] = defaultdict(set)
    for row in db.execute("SELECT table_name, column_name, group_id FROM report_openings").fetchall():
        openings[row["table_name"], row["column_name"]].add(row["group_id"])
    return _Finder(db, custom, {source: frozenset(groups) for source, groups in openings.items()}).run()


def overview(db: Connection, model: Model) -> dict:
    """The new fields and who sees them, for the admin's screen."""
    tables = []
    for table in model.tables.values():
        fields = [
            {"table": one.source[0], "column": one.source[1], "name": one.name, "kind": one.kind, "groups": sorted(one.opened)}
            for one in table.columns
            if one.source
        ]
        if fields:
            tables.append({"name": table.name, "section": table.section, "new": table.automatic, "fields": fields})
    groups = db.execute("SELECT id, name FROM user_groups ORDER BY lower(name)").fetchall()
    return {"tables": sorted(tables, key=lambda one: not one["new"]), "groups": groups, "left_out": model.left_out}


def open_to(db: Connection, sources: Iterable[tuple[str, str]], group: int, on: bool) -> None:
    for table, column in sources:
        if on:
            db.execute(
                """
                INSERT INTO report_openings (table_name, column_name, group_id) SELECT %s, %s, id FROM user_groups WHERE id = %s
                ON CONFLICT DO NOTHING
                """,
                (table, column, group),
            )
        else:
            db.execute("DELETE FROM report_openings WHERE table_name = %s AND column_name = %s AND group_id = %s", (table, column, group))
