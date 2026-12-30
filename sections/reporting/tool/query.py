"""Works out what one visual shows: numbers for every combination of the fields that it is grouped by.

Totals and subtotals are worked out by themselves, under their own filters, and not added up from the rows. A ratio or
a count of different people has no other right total.
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, localcontext
from itertools import product
from typing import Any, Literal

from pydantic import BaseModel, Field

from .catalog import DATE
from .data import Clock, Context, Dataset, Setting, Slow, flags_of, mask_of
from .formulas import Column, Compiler, CustomField, FormulaError, Scalar, Usage, folded, type_of
from .functions import ERRORS, GATHERS, combinations, distinct_count, gathered, months_later

# More numbers than this in one visual say nothing to anyone, and take long.
MOST_CELLS = 30_000
MOST_SERIES = 60

AGGREGATES = {
    "sum": ("SUM", "Sum"), "average": ("AVERAGE", "Average"), "min": ("MIN", "Smallest"), "max": ("MAX", "Largest"), "count": ("COUNT", "Count"),
    "distinct": ("", "Different"), "median": ("MEDIAN", "Median"),
}  # fmt: skip
Aggregate = Literal["", "sum", "average", "min", "max", "count", "distinct", "median"]
Reference = str
Wire = str | float | bool | None


class ValueSpec(BaseModel):
    field: Reference = Field(max_length=200)
    agg: Aggregate = ""
    name: str = Field("", max_length=80)
    # How it is shown instead of as usual, or as a share of the total.
    format: str = Field("", max_length=20)
    share: bool = False


class FilterSpec(BaseModel):
    field: Reference = Field(max_length=200)
    op: Literal["in", "not in", "between", "contains", "starts", "blank", "not blank", "period", "top", "compare"]
    values: list[Wire] = Field([], max_length=2000)
    low: Wire = None
    high: Wire = None
    text: str = Field("", max_length=200)
    count: int = Field(10, ge=1, le=1000)
    by: ValueSpec | None = None
    # For top: the smallest instead of the largest. For compare: how, and with what.
    smallest: bool = False
    sign: Literal[">", ">=", "<", "<=", "=", "<>"] = ">"
    agg: Aggregate = ""


class SortSpec(BaseModel):
    # What it is sorted by: a group, or a value.
    by: Literal["group", "value"] = "group"
    index: int = Field(0, ge=0, le=20)
    down: bool = False


class Query(BaseModel):
    groups: list[Reference] = Field([], max_length=12)
    series: Reference | None = Field(None, max_length=200)
    values: list[ValueSpec] = Field([], max_length=16)
    filters: list[FilterSpec] = Field([], max_length=60)
    sort: SortSpec | None = None
    limit: int = Field(500, ge=1, le=20_000)
    totals: bool = False
    # A total for every value of the first groups, as a matrix has.
    subtotals: bool = False
    # With more series than this, the smallest become one named Other. Charts can only tell a few colors apart.
    fold: int | None = Field(None, ge=2, le=20)


Row = tuple
Cells = list  # one value for each of the visual's values
Level = dict[Row, Cells]


@dataclass
class Value:
    name: str
    kind: str
    scalar: Scalar
    usage: Usage
    share: bool = False
    # For the plain sum or count of a column, which can be worked out for all groups at once.
    column: Column | None = None
    work: Callable[[list], object] | None = None


@dataclass
class Visual:
    """One question to the data, with its filters."""

    data: Dataset
    fields: Sequence[CustomField]
    clock: Clock = field(default_factory=Clock)
    notes: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.compiler = Compiler(self.data, self.fields, self.clock)

    # What the fields are

    def column(self, reference: str) -> Column:
        if reference.startswith("#"):
            made = self.compiler.by_id.get(reference)
            if not made:
                raise FormulaError("A field that this uses doesn't exist anymore.")
            if made.kind != "column":
                raise FormulaError(f"{made.name} is a {made.kind}, so it can't be used here.")
            self.compiler.table_named(made.table)
            return self.compiler.calculated(made)
        table, _, name = reference.partition("[")
        return self.compiler.column_named(self.compiler.table_named(table), name.removesuffix("]"))

    def value(self, spec: ValueSpec) -> Value:
        made = self.compiler.by_id.get(spec.field)
        self.compiler.usage = Usage()
        if made and made.kind == "measure":
            scalar = self.compiler.measure(made)
            kind = spec.format or scalar.kind or ("text" if scalar.type == "any" else scalar.type)
            return Value(spec.name or made.name, kind, scalar, self.compiler.usage, spec.share)
        column = self.column(spec.field)
        agg = spec.agg or ("sum" if column.type == "number" else "count")
        name, says = AGGREGATES[agg]
        if agg == "distinct":
            scalar, work = distinct_count(self.compiler, column), lambda values: len(set(values)) or None
        else:
            scalar, work = gathered(self.compiler, name, column), GATHERS[name][0]
        shown = spec.name or (column.name if agg == "sum" else f"{says} of {column.name}")
        return Value(shown, spec.format or scalar.kind, scalar, self.compiler.usage, spec.share, column, work)

    # Filters

    def around(self, filters: Iterable[FilterSpec]) -> Context:
        """The filters of the report, the page and the visual, all at once."""
        result = Context(self.data, self.clock)
        tops = []
        for one in filters:
            if one.op == "top":
                tops.append(one)
            elif one.op != "compare":
                result = result.applied([self.setting(one)])
        for one in tops:
            result = result.applied(self.top(one, result))
        return result.as_outer()

    def setting(self, one: FilterSpec) -> Setting:
        column = self.column(one.field)
        rows = self.data.tables[column.table]
        test = self._test(one, column)
        return column.table, [column.key], mask_of((at for value, places in rows.places(column.key).items() if test(value) for at in places), rows.size), True

    def _test(self, one: FilterSpec, column: Column) -> Callable[[object], bool]:
        if one.op in ("in", "not in"):
            wanted, inside = {_plain(value) for value in one.values}, one.op == "in"
            return lambda value: (_plain(wire(value)) in wanted) == inside
        if one.op == "between":
            low, high = (None if edge is None or edge == "" else typed(edge, column.type) for edge in (one.low, one.high))
            return lambda value: value is not None and (low is None or value >= low) and (high is None or value <= high)
        if one.op == "period":
            if column.type != "date":
                raise FormulaError(f"{column.name} isn't a date.")
            first, last = period(one.text, self.data.today, self.data.fiscal_month)
            return lambda value: value is not None and first <= value <= last
        if one.op in ("contains", "starts"):
            text = one.text.strip().casefold()
            if one.op == "starts":
                return lambda value: str(value or "").casefold().startswith(text)
            return lambda value: text in str(value or "").casefold()
        return lambda value: (value is None) == (one.op == "blank")

    def top(self, one: FilterSpec, around: Context) -> list[Setting]:
        column = self.column(one.field)
        if not one.by:
            raise FormulaError("Say what the first ones are chosen by.")
        value = self.value(one.by)
        found = [(cells[0], key) for key, cells in self.level(around, [column], [value]).items() if cells[0] is not None]
        found.sort(key=lambda pair: (pair[0], sort_key(pair[1][0])), reverse=not one.smallest)
        return self.compiler.only((column,), [key for _, key in found[: one.count]], keep=True)

    # Numbers

    def level(self, around: Context, columns: Sequence[Column], values: Sequence[Value]) -> Level:
        """Every value for every combination of the columns that has something to show."""
        if not columns:
            return {(): [value.scalar.run(around, (), ()) for value in values]}
        found: Level = {}
        slow: list[int] = []
        # The keys that each value brings along. A value that isn't about any table only fills in the rows of others.
        sources = [place for place, value in enumerate(values) if value.usage.facts] or list(range(len(values)))
        known: dict[str, dict[tuple, list[int]]] = {}
        for place, value in enumerate(values):
            table = value.column.table if value.column else None
            if table and all(column.table == table or column.table in self.data.all[table].links for column in columns):
                if table not in known:
                    known[table] = combinations(around, table, columns)
                cells = self.data.tables[table].columns[value.column.key]
                for key, places in known[table].items():
                    result = value.work([one for at in places if (one := cells[at]) is not None])
                    if result is not None:
                        found.setdefault(key, [None] * len(values))[place] = result
            else:
                slow.append(place)
        if not slow:
            return found
        keys = dict.fromkeys(found)
        for place in slow:
            if place in sources:
                keys.update(dict.fromkeys(self.keys(around, columns, values[place].usage)))
        if len(keys) * len(slow) > MOST_CELLS:
            raise FormulaError(f"These are {len(keys):,} rows to work out, which is too many. Add a filter, or take a field away.")
        settle = self._settler(columns)
        for key in keys:
            here = around.applied(settle(key)).grouped(column.field for column in columns)
            for place in slow:
                result = values[place].scalar.run(here, (), ())
                if result is not None:
                    found.setdefault(key, [None] * len(values))[place] = result
        return found

    def keys(self, around: Context, columns: Sequence[Column], usage: Usage) -> Iterable[tuple]:
        """The combinations that a value can have something for."""
        found: dict[tuple, None] = {}
        for fact in sorted(usage.facts) or [None]:
            links = {fact, *self.data.all[fact].links} if fact else set()
            # What a formula sets its own filters on can show something in rows without entries, such as a year to date.
            joined = [column for column in columns if column.table in links and column.table not in usage.opened]
            alone = [column for column in columns if column not in joined]
            parts: list[tuple[list[Column], list[tuple]]] = []
            if joined:
                inner = around
                for table in usage.opened & links:
                    inner = inner.widened(table, None) if table == fact else inner.applied([(table, None, self.data.tables[table].full, False)])
                parts.append((joined, list(combinations(inner, fact, joined))))
            for table in dict.fromkeys(column.table for column in alone):
                own = [column for column in alone if column.table == table]
                parts.append((own, self.own(around, table, own)))
                if fact and not any(table == one or table in self.data.all[one].links for one in usage.facts):
                    self.note(f"{fact} isn't linked to {table}, so its numbers are the same for every {own[0].name.lower()}.")
            size = 1
            for _, rows in parts:
                size *= len(rows)
            if size > MOST_CELLS:
                raise FormulaError(f"These are up to {size:,} rows to work out, which is too many. Add a filter, or take a field away.")
            order = [column.field for own, _ in parts for column in own]
            places = [order.index(column.field) for column in columns]
            for rows in product(*(rows for _, rows in parts)):
                row = [value for part in rows for value in part]
                found[tuple(row[place] for place in places)] = None
        return found

    def own(self, around: Context, table: str, columns: Sequence[Column]) -> list[tuple]:
        rows, mask, keys = self.data.tables[table], around.mask(table), [column.key for column in columns]
        if len(keys) == 1:
            return [(value,) for value in self.data.distinct(table, keys[0], mask, False)]
        return list(rows.tuples(keys, mask & rows.real))

    def _settler(self, columns: Sequence[Column]) -> Callable[[tuple], list[Setting]]:
        parts = []
        for table in dict.fromkeys(column.table for column in columns):
            places = [place for place, column in enumerate(columns) if column.table == table]
            keys = [columns[place].key for place in places]
            rows = self.data.tables[table]
            if len(keys) == 1:
                known = {(value,): found for value, found in rows.places(keys[0]).items()}
            else:
                known = rows.tuples(keys, rows.full)
            parts.append((table, keys, places, known, rows.size, {}))

        def settle(key: tuple) -> list[Setting]:
            found = []
            for table, keys, places, known, size, masks in parts:
                own = tuple(key[place] for place in places)
                if own not in masks:
                    masks[own] = mask_of(known.get(own, ()), size)
                found.append((table, keys, masks[own], True))
            return found

        return settle

    def note(self, text: str) -> None:
        if text not in self.notes:
            self.notes.append(text)

    # The whole visual

    def answer(self, query: Query) -> dict[str, Any]:
        columns = [self.column(one) for one in dict.fromkeys(query.groups)]
        series = self.column(query.series) if query.series else None
        if series and series.field in [column.field for column in columns]:
            columns = [column for column in columns if column.field != series.field]
        values = [self.value(one) for one in query.values]
        around = self.around(query.filters)
        everything = [*columns, *([series] if series else [])]
        if not values:
            keys = self.listed(around, everything)
            found: Level = {key: [] for key in keys}
        else:
            found = self.level(around, everything, values)
        limits = [(self.value(ValueSpec(field=one.field, agg=one.agg)), one) for one in query.filters if one.op == "compare"]
        across = None
        if series and values:
            across = self.level(around, columns, values)
        rows = across if across is not None else found if not series else dict.fromkeys(key[:-1] for key in found)
        rows = dict(rows)
        allowed = self._limited(around, columns, limits)
        totals_known = True
        if allowed is not None:
            rows = {key: cells for key, cells in rows.items() if key in allowed}
            if len({column.table for column in columns}) == 1:
                around = around.applied(self.compiler.only(tuple(columns), list(rows), keep=True)).as_outer()
            else:
                totals_known = False
                if query.totals:
                    self.note("The total is left out, because a filter on a number hides some of the rows.")
        totals = (query.totals or any(value.share for value in values)) and values and totals_known
        total = self.level(around, [], values)[()] if totals else None
        # Columns, the largest first when there are too many for a chart.
        heads: list = [None]
        others = False
        if series:
            heads = list(dict.fromkeys(key[-1] for key in found if key[:-1] in rows))
            by_series = self.level(around, [series], values) if values else {}
            order = self.order(series)
            if query.fold and len(heads) > query.fold and values:
                sizes = {head: abs(folded_number(by_series.get((head,), [None])[0])) for head in heads}
                largest = sorted(heads, key=lambda head: -sizes[head])[: query.fold - 1]
                rest = [head for head in heads if head not in largest]
                heads, others = sorted(largest, key=order), True
                lookup = self.data.tables[series.table]
                mask = lookup.where(series.key, rest)
                apart = around.applied([(series.table, [series.key], mask, True)])
                for key, cells in self.level(apart, columns, values).items():
                    found[*key, OTHER] = cells
                by_series[OTHER,] = self.level(apart, [], values)[()]
                heads.append(OTHER)
            else:
                heads.sort(key=order)
                if len(heads) > MOST_SERIES:
                    self.note(f"Only the first {MOST_SERIES} of {len(heads):,} columns are shown.")
                    heads = heads[:MOST_SERIES]
        prefixes: list[Level] = []
        if query.subtotals and values and totals_known:
            prefixes = [self.level(around, columns[:depth], values) for depth in range(1, len(columns))]
        ordered = self.sorted(rows, columns, query, prefixes)
        shown = ordered[: query.limit]
        blank = [None] * len(values)

        def across_of(key: tuple, of: Level) -> list:
            return [of.get((*key, head), blank) for head in heads]

        result: dict[str, Any] = {
            "groups": [{"field": reference(column), "name": column.name, "kind": column.kind} for column in columns],
            "series": series and {"field": reference(series), "name": series.name, "kind": series.kind},
            "values": [{"name": value.name, "kind": "percent" if value.share else value.kind} for value in values],
            "heads": [wire(head) if head is not OTHER else "Other" for head in heads] if series else [],
            "other": others,
            "keys": [[wire(value) for value in key] for key in shown],
            "cells": [across_of(key, found) if series else [rows[key]] for key in shown] if values else [],
            "row_totals": [rows[key] or blank for key in shown] if series and values else None,
            "head_totals": across_of((), by_series) if series and values and totals_known else None,
            "total": total,
            "more": len(ordered) - len(shown),
        }
        if prefixes:
            result["subtotals"] = self._subtotals(around, columns, series, values, prefixes, shown, heads, others)
        self._finish(result, values, total)
        result["notes"] = self.notes
        return result

    def _subtotals(
        self, around: Context, columns: Sequence[Column], series: Column | None, values: Sequence[Value], prefixes: list[Level], shown: list, heads: list, others: bool
    ) -> list[dict]:
        found, blank = [], [None] * len(values)
        for depth, level in enumerate(prefixes, 1):
            crossed = self.level(around, [*columns[:depth], series], values) if series and not others else {}
            for key in dict.fromkeys(key[:depth] for key in shown):
                cells = level.get(key, blank)
                found.append({
                    "key": [wire(value) for value in key],
                    "cells": [crossed.get((*key, head), blank) for head in heads] if series else [cells],
                    "total": cells,
                })  # fmt: skip
        return found

    def _finish(self, result: dict, values: Sequence[Value], total: Cells | None) -> None:
        """Values as they are sent, with those that are a share of the total divided by it."""

        def done(cells: Cells) -> Cells:
            return [
                wire(None if cell is None or not total or not total[place] else Decimal(cell) / total[place]) if values[place].share else wire(cell)
                for place, cell in enumerate(cells)
            ]

        for value in values:
            if value.share and type_of(value.scalar.kind or value.scalar.type) not in ("number", "any"):
                raise FormulaError(f"{value.name} isn't a number, so it has no share of a total.")
        result["cells"] = [[done(cells) for cells in row] for row in result["cells"]]
        for name in ("row_totals", "head_totals"):
            result[name] = result[name] and [done(cells) for cells in result[name]]
        for one in result.get("subtotals", ()):
            one["cells"], one["total"] = [done(cells) for cells in one["cells"]], done(one["total"])
        result["total"] = total and done(total)

    def _limited(self, around: Context, columns: Sequence[Column], limits: Sequence[tuple[Value, FilterSpec]]) -> set[tuple] | None:
        if not limits:
            return None
        allowed: set[tuple] | None = None
        for value, one in limits:
            edge = typed(one.low if one.low is not None else 0, "number")
            tests = {
                ">": lambda a, edge=edge: a > edge, ">=": lambda a, edge=edge: a >= edge, "<": lambda a, edge=edge: a < edge,
                "<=": lambda a, edge=edge: a <= edge, "=": lambda a, edge=edge: a == edge, "<>": lambda a, edge=edge: a != edge,
            }  # fmt: skip
            found = {key for key, cells in self.level(around, columns, [value]).items() if tests[one.sign](folded_number(cells[0]))}
            allowed = found if allowed is None else allowed & found
        return allowed

    def listed(self, around: Context, columns: Sequence[Column]) -> list[tuple]:
        """The combinations of fields without any number."""
        tables = list(dict.fromkeys(column.table for column in columns))
        if not tables:
            return []
        if len(tables) == 1:
            return self.own(around, tables[0], columns)
        fact = next((table for table in tables if all(other == table or other in self.data.all[table].links for other in tables)), None)
        if not fact:
            raise FormulaError(f"Add a number, such as a sum, to show which {tables[0]} and {tables[1]} belong together.")
        return list(combinations(around, fact, columns))

    # Order

    def order(self, column: Column) -> Callable[[object], tuple]:
        if not column.order:
            return sort_key
        rows = self.data.tables[column.table]
        places, order = rows.places(column.key), rows.columns[column.order]
        return lambda value: sort_key(order[places[value][0]]) if value is not None and value in places else (9, 0)

    def sorted(self, rows: Level, columns: Sequence[Column], query: Query, prefixes: list[Level]) -> list[tuple]:
        orders = [self.order(column) for column in columns]
        natural = sorted(rows, key=lambda key: tuple(order(value) for order, value in zip(orders, key, strict=True)))
        sort = query.sort
        if not sort:
            return natural
        if sort.by == "group":
            if sort.index >= len(columns):
                return natural
            order, at = orders[sort.index], sort.index
            if query.subtotals:
                # The groups inside others stay together, and only their own order turns around.
                for place in range(len(columns) - 1, -1, -1):
                    natural.sort(key=lambda key, place=place: orders[place](key[place]), reverse=sort.down and place == at)
                return natural
            return _blanks_last(natural, lambda key: order(key[at]), sort.down)
        if sort.index >= len(query.values):
            return natural
        at = sort.index
        for depth in range(len(columns), 0, -1):
            if depth < len(columns) and not query.subtotals:
                break
            level = rows if depth == len(columns) else prefixes[depth - 1] if len(prefixes) >= depth else {}
            if depth < len(columns):
                natural.sort(key=lambda key, depth=depth: tuple(order(value) for order, value in zip(orders, key[:depth], strict=False)))
            natural = _blanks_last(natural, lambda key, level=level, depth=depth: sort_key((level.get(key[:depth]) or [None] * 99)[at]), sort.down)
        return natural


class _Other:
    """Stands for all series that a chart has no color for."""


OTHER = _Other()


def _blanks_last(keys: list, order: Callable[[tuple], tuple], down: bool) -> list:
    found = sorted((key for key in keys if order(key)[0] != 9), key=order, reverse=down)
    return found + [key for key in keys if order(key)[0] == 9]


def sort_key(value: object) -> tuple:
    if value is None:
        return (9, 0)
    if isinstance(value, str):
        return (2, value.casefold(), value)
    return (3, value) if isinstance(value, date) else (1, value)


def folded_number(value: object) -> Decimal | int:
    return value if isinstance(value, int | Decimal) else 0


def reference(column: Column) -> str:
    return column.key if column.key.startswith("#") else f"{column.table}[{column.key}]"


def wire(value: object) -> Wire:
    """As it is sent to the page."""
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        if value.adjusted() > 300:
            raise FormulaError("A result is too large to show.")
        return float(value)
    if isinstance(value, int) and not isinstance(value, bool) and abs(value) > 2**53:
        return float(value) if abs(value) < 10**300 else None
    return value


def _plain(value: object) -> object:
    """1 and True are the same to Python, and not to anyone else."""
    return ("yes", value) if isinstance(value, bool) else value


def typed(value: Wire, type: str) -> Any:
    try:
        if type == "date":
            return date.fromisoformat(str(value))
        if type == "number":
            number = Decimal(str(value))
            if number.is_finite():
                return number
        elif type == "text":
            return str(value)
    except ERRORS:
        pass
    raise FormulaError(f"“{str(value)[:40]}” isn't {'a date' if type == 'date' else 'a number'}.")


PERIODS = {
    "today": "Today", "yesterday": "Yesterday", "this week": "This week", "last week": "Last week", "this month": "This month", "last month": "Last month",
    "this quarter": "This quarter", "last quarter": "Last quarter", "this year": "This year", "last year": "Last year", "year to date": "Year to date",
    "this fiscal year": "This fiscal year", "last fiscal year": "Last fiscal year", "last 7 days": "Last 7 days", "last 30 days": "Last 30 days",
    "last 90 days": "Last 90 days", "last 12 months": "Last 12 months", "next 30 days": "Next 30 days", "next 90 days": "Next 90 days",
}  # fmt: skip


def period(name: str, today: date, fiscal_month: int) -> tuple[date, date]:
    """The first and last day. It is worked out each time a report is opened, so that it moves along."""
    day, month = timedelta(days=1), today.replace(day=1)
    week = today - timedelta(days=today.weekday())
    quarter = month.replace(month=(today.month - 1) // 3 * 3 + 1)
    fiscal = date(today.year - (today.month < fiscal_month), fiscal_month, 1)
    match name:
        case "today":
            return today, today
        case "yesterday":
            return today - day, today - day
        case "this week":
            return week, week + 6 * day
        case "last week":
            return week - 7 * day, week - day
        case "this month":
            return month, months_later(month, 0, True)
        case "last month":
            return months_later(month, -1), month - day
        case "this quarter":
            return quarter, months_later(quarter, 2, True)
        case "last quarter":
            return months_later(quarter, -3), quarter - day
        case "this year":
            return date(today.year, 1, 1), date(today.year, 12, 31)
        case "last year":
            return date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)
        case "year to date":
            return date(today.year, 1, 1), today
        case "this fiscal year":
            return fiscal, months_later(fiscal, 11, True)
        case "last fiscal year":
            return months_later(fiscal, -12), fiscal - day
        case "last 7 days" | "last 30 days" | "last 90 days":
            return today - timedelta(days=int(name.split()[1]) - 1), today
        case "last 12 months":
            return months_later(today, -12) + day, today
        case "next 30 days" | "next 90 days":
            return today, today + timedelta(days=int(name.split()[1]))
    raise FormulaError("Pick a period.")


def careful[T](work: Callable[[], T]) -> T:
    """Whatever goes wrong in a formula comes out as something that a person can read."""
    try:
        with localcontext() as numbers:
            numbers.prec = 28
            return work()
    except (FormulaError, Slow):
        raise
    except RecursionError:
        raise FormulaError("This formula has too much inside each other.") from None
    except ERRORS:
        raise FormulaError("This can't be worked out with these values.") from None


def answer(data: Dataset, fields: Sequence[CustomField], query: Query) -> dict[str, Any]:
    return careful(lambda: Visual(data, fields).answer(query))


def listed(data: Dataset, fields: Sequence[CustomField], field: str, filters: Sequence[FilterSpec], search: str, limit: int, beside: Sequence[str] = ()) -> dict[str, Any]:
    """The values of a field, for a slicer or a filter to choose from."""

    def work() -> dict[str, Any]:
        visual = Visual(data, fields)
        column, around = visual.column(field), visual.around(filters)
        mask = around.mask(column.table)
        if column.table == DATE:
            # The calendar has whole years before and after, which nobody wants to scroll through.
            mask &= data.busy_days(beside)
        found = data.distinct(column.table, column.key, mask)
        found.sort(key=visual.order(column))
        known = [value for value in found if value is not None]
        if search:
            wanted = search.casefold()
            found = [value for value in found if value is not None and wanted in str(folded(value)).casefold()]
        edges = [wire(known[0]), wire(known[-1])] if known and column.type in ("date", "number") else None
        return {"values": [wire(value) for value in found[:limit]], "more": max(len(found) - limit, 0), "edges": edges, "kind": column.kind}

    return careful(work)


__all__ = ["DATE", "PERIODS", "FilterSpec", "Query", "ValueSpec", "Visual", "answer", "careful", "flags_of", "listed"]
