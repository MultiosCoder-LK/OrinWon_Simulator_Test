"""The data that reports are worked out from, kept in memory by column, and the filters on it.

Which rows a filter leaves is one large whole number with a bit for each row. That makes combining filters fast
without another package: "and" of two filters is one operation, however many rows there are.
"""

import threading
import time
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from itertools import compress

from psycopg_pool import ConnectionPool

from orinwon.access import Access
from orinwon.pages import InputError

from . import automatic, catalog
from .catalog import DATE, Table

# How long one chart may take, so that a formula that never ends can't hold up the website.
SECONDS = 12
Values = Sequence[object]


class Slow(InputError):
    pass


class Clock:
    """Stops work that takes too long."""

    def __init__(self, seconds: float = SECONDS) -> None:
        self._end = time.monotonic() + seconds
        self._steps = 0

    def tick(self, steps: int = 1) -> None:
        self._steps += steps
        if self._steps > 500:
            self._steps = 0
            if time.monotonic() > self._end:
                raise Slow("This takes too long to work out. Add a filter, or use fewer fields.")


_ONES = bytes.maketrans(b"01", b"\x00\x01")
_DIGITS = bytes.maketrans(b"\x00\x01", b"01")


def flags_of(mask: int, size: int) -> bytes:
    """A byte for each row, 1 where it is in the mask."""
    return f"{mask:0{size}b}".encode()[::-1].translate(_ONES)


def mask_of(places: Iterable[int], size: int) -> int:
    bits = bytearray(size // 8 + 1)
    for place in places:
        bits[place >> 3] |= 1 << (place & 7)
    return int.from_bytes(bits, "little")


def places_in(mask: int, size: int) -> Iterable[int]:
    if mask.bit_count() < 24:
        found = []
        while mask:
            low = mask & -mask
            found.append(low.bit_length() - 1)
            mask ^= low
        return found
    return list(compress(range(size), flags_of(mask, size)))


class Rows:
    """One table as someone may see it."""

    def __init__(self, table: Table, columns: dict[str, list], count: int) -> None:
        self.table = table
        self.count = count
        self.columns = columns
        # A lookup table has one more row, which is empty. It stands for whatever has no match, such as an entry
        # without a customer, so that totals still have it.
        self.size = count + 1 if table.is_lookup else count
        self.real = (1 << count) - 1
        self.full = (1 << self.size) - 1
        self._places: dict[str, dict[object, list[int]]] = {}

    def places(self, column: str) -> dict[object, list[int]]:
        """Where each value of a column is."""
        found = self._places.get(column)
        if found is None:
            found = {}
            for place, value in enumerate(self.columns[column]):
                found.setdefault(value, []).append(place)
            self._places[column] = found
        return found

    def where(self, column: str, values: Iterable[object]) -> int:
        places = self.places(column)
        return mask_of((place for value in values for place in places.get(value, ())), self.size)

    def pick(self, values: Values, mask: int) -> list:
        """The values in the rows of a mask, without empty ones."""
        if mask == self.full:
            return [value for value in values if value is not None]
        if mask.bit_count() < 24:
            return [value for place in places_in(mask, self.size) if (value := values[place]) is not None]
        return [value for value in compress(values, flags_of(mask, self.size)) if value is not None]

    def tuples(self, columns: Sequence[str], mask: int) -> dict[tuple, list[int]]:
        """The different combinations in these columns, each with its rows."""
        lists = [self.columns[column] for column in columns]
        found: dict[tuple, list[int]] = {}
        for place in places_in(mask, self.size):
            found.setdefault(tuple(values[place] for values in lists), []).append(place)
        return found


class Dataset:
    """Everything that one kind of access can see, at one moment."""

    def __init__(self, raw: "Snapshot", access: Access) -> None:
        self.taken_at = raw.taken_at
        self.today = raw.today
        self.fiscal_month = raw.fiscal_month
        self.fields = raw.fields
        self.model = raw.model
        # Every table there is, also those that this person can't see.
        self.all = raw.model.tables
        self.tables: dict[str, Rows] = {}
        self.visible: dict[str, tuple[catalog.Column, ...]] = {}
        for name, table in self.all.items():
            seen = tuple(c for c in table.columns if not c.hidden and catalog.sees(access, table, c))
            if not seen:
                continue
            self.visible[name] = seen
            columns, count = raw.tables[name]
            if table.rows and not access.is_admin:
                by, allowed = table.rows
                values = allowed(access)
                keep = [value in values for value in columns[by][:count]]
                if not all(keep):
                    columns = {column: list(compress(cells, keep)) for column, cells in columns.items()}
                    count = sum(keep)
                    if table.is_lookup:
                        for cells in columns.values():
                            cells.append(None)
            self.tables[name] = Rows(table, columns, count)
        # For each link, the row of the lookup table that each row of the fact table belongs to.
        self._matches: dict[tuple[str, str, str], list[int]] = {}
        self._followed: dict[tuple, int] = {}
        self._unmatched: dict[str, bool] = {}

    def has(self, table: str, column: str) -> bool:
        return any(one.name == column for one in self.visible.get(table, ()))

    def matches(self, fact: str, lookup: str, column: str) -> list[int]:
        key = (fact, lookup, column)
        found = self._matches.get(key)
        if found is None:
            rows = self.tables[lookup]
            known = {value: place for place, value in enumerate(rows.columns["_key"][: rows.count])}
            found = [known.get(value, rows.count) for value in self.tables[fact].columns[column]]
            self._matches[key] = found
        return found

    def unmatched(self, lookup: str) -> bool:
        """Whether a fact table has rows without a match in this one, such as entries without a customer."""
        if lookup not in self._unmatched:
            self._unmatched[lookup] = any(
                self.tables[lookup].count in self.matches(name, lookup, rows.table.links[lookup])
                for name, rows in self.tables.items()
                if lookup in rows.table.links
            )
        return self._unmatched[lookup]

    def busy_days(self, beside: Collection[str] = ()) -> int:
        """The rows of the calendar from the first day that anything has to the last one, or anything in the tables named."""
        rows = self.tables[DATE]
        dated = [name for name, fact in self.tables.items() if DATE in fact.table.links]
        chosen = [name for name in dated if name in beside] or dated
        used = [
            place
            for name in chosen
            for place in {at for at in self.matches(name, DATE, self.tables[name].table.links[DATE]) if at < rows.count}
        ]
        return ((1 << (max(used) + 1)) - 1) & ~((1 << min(used)) - 1) if used else rows.full

    def distinct(self, table: str, column: str, mask: int, blank: bool = True) -> list:
        """The different values of a column. The empty row of a lookup table only counts when something belongs to it."""
        rows = self.tables[table]
        if rows.table.is_lookup and not (blank and self.unmatched(table)):
            mask &= rows.real
        if mask == rows.full:
            return list(rows.places(column))
        return list(dict.fromkeys(compress(rows.columns[column], flags_of(mask, rows.size)) if rows.size else ()))

    def follow(self, fact: str, lookup: str, column: str, mask: int) -> int:
        """The rows of the fact table that belong to these rows of the lookup table."""
        key = (fact, lookup, column, mask)
        found = self._followed.get(key)
        if found is None:
            matches, rows = self.matches(fact, lookup, column), self.tables[fact]
            inside = flags_of(mask, self.tables[lookup].size)
            digits = bytes(map(inside.__getitem__, matches)).translate(_DIGITS)
            found = int(digits[::-1], 2) if digits else 0
            if len(self._followed) > 4000:
                self._followed.clear()
            self._followed[key] = found
        return found


@dataclass(frozen=True)
class Filter:
    # The columns that it is about. None is the whole table.
    columns: frozenset[str] | None
    mask: int


# A filter that is about to count: the table, its columns or None for all, the rows, and whether to keep what was there.
Setting = tuple[str, Iterable[str] | None, int, bool]


@dataclass
class Context:
    """The filters that a number is worked out under. DAX calls this the filter context."""

    data: Dataset
    clock: Clock
    filters: dict[str, tuple[Filter, ...]] = field(default_factory=dict)
    # Spare links that are used instead of the usual ones, by fact and lookup table.
    links: dict[tuple[str, str], str] = field(default_factory=dict)
    # The filters around the whole visual, for ALLSELECTED.
    outer: "Context | None" = None
    # The fields that the visual is grouped by here, for ISINSCOPE.
    scope: frozenset[tuple[str, str]] = frozenset()
    _masks: dict[str, int] = field(default_factory=dict)
    # Measures that were worked out here already.
    known: dict[object, object] = field(default_factory=dict)

    def mask(self, table: str) -> int:
        """The rows that are left, with the empty row of a lookup table unless a filter takes it out."""
        found = self._masks.get(table)
        if found is None:
            self.clock.tick(5)
            rows = self.data.tables[table]
            found = rows.full
            for one in self.filters.get(table, ()):
                found &= one.mask
            for lookup, column in rows.table.links.items():
                if lookup in self.data.tables:
                    around = self.mask(lookup)
                    if around != self.data.tables[lookup].full:
                        found &= self.data.follow(table, lookup, self.links.get((table, lookup), column), around)
            self._masks[table] = found
        return found

    def rows(self, table: str) -> int:
        """The rows that are left, without the empty one."""
        return self.mask(table) & self.data.tables[table].real

    def _with(self, filters: dict[str, tuple[Filter, ...]], links: dict | None = None) -> "Context":
        self.clock.tick(5)
        return Context(self.data, self.clock, filters, self.links if links is None else links, self.outer, self.scope)

    def narrowed(self, table: str, columns: Iterable[str] | None, mask: int, keep: bool = False) -> "Context":
        """With another filter. It takes the place of what was there for the same columns, unless `keep`."""
        return self.applied([(table, columns, mask, keep)])

    def applied(self, settings: Iterable[Setting]) -> "Context":
        """With several filters that all count. Together they take the place of what was there for their columns."""
        filters, added = self.filters, []
        for table, columns, mask, keep in settings:
            columns = None if columns is None else frozenset(columns)
            added.append((table, Filter(columns, mask)))
            if keep:
                continue
            if columns is None and mask & ~self.mask(table):
                # Rows from outside the filters, as FILTER(ALL(…)) gives, count in spite of filters on the lookup tables.
                filters = {name: found for name, found in filters.items() if name not in self.data.tables[table].table.links}
            # A filter on the day itself replaces those on months and years, or no formula could look at another month.
            whole = columns is None or (table == DATE and "Date" in columns)
            filters = filters | {table: () if whole else self._without(table, columns, filters.get(table, ()))}
        for table, one in added:
            filters = filters | {table: (*filters.get(table, ()), one)}
        return self._with(filters)

    def widened(self, table: str, columns: Iterable[str] | None) -> "Context":
        """Without the filters on these columns, or on the whole table and whatever filters it."""
        if columns is not None:
            return self._with(self.filters | {table: self._without(table, frozenset(columns), self.filters.get(table, ()))})
        gone = {table, *self.data.tables[table].table.links}
        return self._with({name: found for name, found in self.filters.items() if name not in gone})

    def only_about(self, kept: dict[str, frozenset[str]]) -> "Context":
        """Without the filters on these tables, apart from those on the columns named here."""
        filters = dict(self.filters)
        for table, columns in kept.items():
            others = frozenset(self.data.tables[table].columns) - columns
            filters[table] = self._without(table, others, filters.get(table, ())) if columns else ()
        return self._with(filters)

    def _without(self, table: str, columns: frozenset[str], filters: tuple[Filter, ...]) -> tuple[Filter, ...]:
        left = []
        for one in filters:
            about = one.columns
            if about is not None and about <= columns:
                continue
            if about is not None and not about & columns:
                left.append(one)
                continue
            # The filter is about other columns as well, and stays for those.
            rows = self.data.tables[table]
            others = sorted((frozenset(rows.columns) if about is None else about) - columns)
            lists = [rows.columns[name] for name in others]
            wanted = {tuple(values[place] for values in lists) for place in places_in(one.mask, rows.size)}
            self.clock.tick(rows.size // 20)
            mask = mask_of((place for place, row in enumerate(zip(*lists, strict=True)) if row in wanted), rows.size)
            left.append(Filter(frozenset(others), mask))
        return tuple(left)

    def linked(self, fact: str, lookup: str, column: str) -> "Context":
        return self._with(self.filters, self.links | {(fact, lookup): column})

    def cleared(self) -> "Context":
        return self._with({})

    def restored(self, table: str | None, columns: frozenset[str] | None) -> "Context":
        """With the filters around the visual instead of those of its rows and columns."""
        outer = self.outer or self
        if table is None:
            return self._with(outer.filters)
        plain, filters = self.widened(table, columns), None
        for name in (table, *(self.data.tables[table].table.links if columns is None else ())):
            back = tuple(
                one for one in outer.filters.get(name, ()) if columns is None or one.columns is None or one.columns & columns
            )
            if back:
                filters = (filters or plain.filters) | {name: (*plain.filters.get(name, ()), *back)}
        return plain if filters is None else plain._with(filters)

    def grouped(self, fields: Iterable[tuple[str, str]]) -> "Context":
        return Context(self.data, self.clock, self.filters, self.links, self.outer, self.scope | frozenset(fields))

    def as_outer(self) -> "Context":
        return Context(self.data, self.clock, self.filters, self.links, self, self.scope)


class Snapshot:
    """The whole database at one moment, as far as reports use it."""

    def __init__(self, db) -> None:
        self.today = date.today()
        self.taken_at = time.time()
        self.fiscal_month = db.execute("SELECT fiscal_month FROM ledger_settings").fetchone()["fiscal_month"]
        self.fields = db.execute("SELECT * FROM report_fields ORDER BY lower(name), id").fetchall()
        self.model = automatic.find(db, self.fields)
        self.tables: dict[str, tuple[dict[str, list], int]] = {}
        days: set[date] = set()
        for name, table in self.model.tables.items():
            if name == DATE:
                continue
            self._add(table, table.load(db))
            if DATE in table.links:
                days.update(day for day in self.tables[name][0][table.links[DATE]] if day)
        self._add(self.model.tables[DATE], catalog.make_dates(days, self.fiscal_month, self.today))

    def _add(self, table: Table, rows: Iterable[tuple]) -> None:
        rows = list(rows)
        cells = [list(column) for column in zip(*rows, strict=True)] if rows else [[] for _ in table.columns]
        for column, values in zip(table.columns, cells, strict=True):
            if column.kind == "text":
                # Nothing typed and nothing known are the same to a reader.
                values[:] = [value or None for value in values]
            elif column.kind in catalog.NUMBERS and any(isinstance(value, float) for value in values):
                values[:] = [Decimal(str(value)) if isinstance(value, float) else value for value in values]
            if table.is_lookup:
                values.append(None)
        self.tables[table.name] = ({column.name: values for column, values in zip(table.columns, cells, strict=True)}, len(rows))


class Store:
    """Reads the database when something in it changed, and otherwise uses what it has."""

    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool
        self._lock = threading.Lock()
        self._moment: tuple | None = None
        self._snapshot: Snapshot | None = None
        self._datasets: dict[object, Dataset] = {}

    def dataset(self, access: Access) -> Dataset:
        # One at a time, so that the charts of a page wait for one reading instead of each starting their own.
        with self._lock:
            with self._pool.connection() as db:
                db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                # This text changes with every change to the database, whoever makes it. Some data depends on the day too.
                moment = (db.execute("SELECT pg_current_snapshot()::text AS now").fetchone()["now"], date.today())
                if moment != self._moment:
                    self._snapshot, self._datasets = Snapshot(db), {}
                    self._moment = moment
            assert self._snapshot
            key = "admin" if access.is_admin else _signature(access, self._snapshot.model.tables)
            if key not in self._datasets:
                self._datasets[key] = Dataset(self._snapshot, access)
            return self._datasets[key]


def _signature(access: Access, tables: dict[str, Table]) -> tuple:
    """The same for everyone who can see the same."""
    places = sorted({place for table in tables.values() for column in table.columns for place in (*table.places, *column.places)})
    rows = tuple(table.rows[1](access) for table in tables.values() if table.rows)
    opened = frozenset(group for table in tables.values() for column in table.columns for group in column.opened)
    return tuple(catalog.may(access, (place,)) for place in places), rows, opened & access.ids
