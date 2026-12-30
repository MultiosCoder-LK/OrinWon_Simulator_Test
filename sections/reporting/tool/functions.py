"""What each function of the formula language does. They have the names and the rules of DAX.

`FUNCTIONS` is also the list that the formula editor shows, with how each one is written and what it is for.
"""

import calendar
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_CEILING, ROUND_DOWN, ROUND_FLOOR, ROUND_HALF_UP, ROUND_UP, Decimal, DecimalException
from itertools import compress, product

from . import formats
from .catalog import DATE
from .data import Context, Setting, Slow, flags_of, mask_of
from .formulas import (
    LONGEST_TEXT, Column, Compiler, Rowset, Run, Scalar, Scope, as_number, as_text, divide, equal, folded, join, power, whole,
)  # fmt: skip
from .language import Call, FormulaError, Literal, Name, Node

# What can go wrong while a formula is worked out, apart from taking too long.
ERRORS = (DecimalException, ArithmeticError, ValueError)
MOST_ROWS = 100_000

Build = Callable[[Compiler, Call, Scope], "Scalar | Rowset"]


@dataclass(frozen=True)
class Function:
    name: str
    shape: str
    about: str
    group: str
    counts: tuple[int, int]
    build: Build
    is_table: bool = False
    # Works out a value from other values and nothing else, so a condition can have it.
    plain: bool = False


FUNCTIONS: dict[str, Function] = {}
MANY = 60


def function(group: str, shape: str, about: str, least: int, most: int | None = None, is_table: bool = False) -> Callable[[Build], Build]:
    def keep(build: Build) -> Build:
        name = shape.partition("(")[0]
        FUNCTIONS[name] = Function(name, shape, about, group, (least, most or least), build, is_table)
        return build

    return keep


# Adding up a column

GATHER = "Add up and count"


def total(values: Sequence) -> object:
    return sum(values) if values else None


def average(values: Sequence) -> object:
    return Decimal(sum(values)) / len(values) if values else None


def median(values: Sequence) -> object:
    ordered, half = sorted(values), len(values) // 2
    if not ordered:
        return None
    return ordered[half] if len(ordered) % 2 else Decimal(ordered[half - 1] + ordered[half]) / 2


def spread(values: Sequence, less: int) -> object:
    if len(values) <= less:
        return None
    middle = Decimal(sum(values)) / len(values)
    return (sum((value - middle) ** 2 for value in values) / (len(values) - less)).sqrt()


def least(values: Sequence) -> object:
    return min(values, key=folded, default=None)


def most(values: Sequence) -> object:
    return max(values, key=folded, default=None)


def count(values: Sequence) -> object:
    return len(values) or None


# How a column can be summed up: what it is worked out with, the kinds of columns it works for, and what it gives.
GATHERS: dict[str, tuple[Callable[[Sequence], object], tuple[str, ...], str]] = {
    "SUM": (total, ("number",), "same"),
    "AVERAGE": (average, ("number",), "same"),
    "MIN": (least, ("number", "date", "text"), "same"),
    "MAX": (most, ("number", "date", "text"), "same"),
    "COUNT": (count, ("number", "date", "text", "yes"), "whole"),
    "COUNTA": (count, ("number", "date", "text", "yes"), "whole"),
    "MEDIAN": (median, ("number",), "same"),
    "STDEV.S": (lambda values: spread(values, 1), ("number",), "same"),
    "STDEV.P": (lambda values: spread(values, 0), ("number",), "same"),
}


def gathered(compiler: Compiler, name: str, column: Column, at: tuple[int, int] | None = None) -> Scalar:
    work, types, gives = GATHERS[name]
    if column.type not in types and column.type != "any":
        hint = " Use COUNTA or DISTINCTCOUNT." if name not in ("COUNT", "COUNTA") else ""
        raise FormulaError(f"{name} can't be used with {column.shown}, which isn't a number.{hint}", at)
    table = column.table
    compiler.usage.facts.add(table)
    values = compiler.values(column)
    # A percentage or a price has no meaning once added up, but how it is shown stays the best guess.
    kind = column.kind if gives == "same" else gives
    if name in ("AVERAGE", "MEDIAN", "STDEV.S", "STDEV.P") and kind == "whole":
        kind = "number"

    def run(around: Context, rows: tuple, variables: tuple) -> object:
        return work(around.data.tables[table].pick(values, around.rows(table)))

    return Scalar("number" if gives == "whole" else column.type, run, kind)


def distinct_count(compiler: Compiler, column: Column) -> Scalar:
    compiler.usage.facts.add(column.table)
    values, table = compiler.values(column), column.table

    def run(around: Context, rows: tuple, variables: tuple) -> object:
        mask, size = around.rows(table), around.data.tables[table].size
        return len(set(compress(values, flags_of(mask, size)))) or None if mask else None

    return Scalar("number", run, "whole")


def _gather(name: str, shape: str, about: str) -> None:
    def build(compiler: Compiler, node: Call, scope: Scope) -> Scalar:
        if len(node.args) == 2:
            pair = [compiler.scalar(arg, scope) for arg in node.args]
            choose, runs = GATHERS[name][0], [one.run for one in pair]
            return Scalar(pair[0].type, lambda *at: choose([value for run in runs if (value := run(*at)) is not None]), pair[0].kind)
        return gathered(compiler, name, compiler.column(node.args[0], scope), node.args[0].at)

    function(GATHER, shape, about, 1, 2 if name in ("MIN", "MAX") else 1)(build)


_gather("SUM", "SUM(column)", "Adds up a column.")
_gather("AVERAGE", "AVERAGE(column)", "The average of a column, without empty cells.")
_gather("MIN", "MIN(column)", "The smallest value of a column, or of two values.")
_gather("MAX", "MAX(column)", "The largest value of a column, or of two values.")
_gather("COUNT", "COUNT(column)", "How many rows have something in this column.")
_gather("COUNTA", "COUNTA(column)", "The same as COUNT.")
_gather("MEDIAN", "MEDIAN(column)", "The value in the middle.")
_gather("STDEV.S", "STDEV.S(column)", "How far values are from their average, for a sample.")
_gather("STDEV.P", "STDEV.P(column)", "How far values are from their average, for all there are.")


@function(GATHER, "DISTINCTCOUNT(column)", "How many different values a column has.", 1)
def _distinctcount(compiler: Compiler, node: Call, scope: Scope) -> Scalar:
    return distinct_count(compiler, compiler.column(node.args[0], scope))


@function(GATHER, "COUNTBLANK(column)", "How many rows have nothing in this column.", 1)
def _countblank(compiler: Compiler, node: Call, scope: Scope) -> Scalar:
    column = compiler.column(node.args[0], scope)
    compiler.usage.facts.add(column.table)
    values, table = compiler.values(column), column.table

    def run(around: Context, rows: tuple, variables: tuple) -> object:
        mask = around.rows(table)
        return mask.bit_count() - len(around.data.tables[table].pick(values, mask)) or None

    return Scalar("number", run, "whole")


@function(GATHER, "COUNTROWS(table)", "How many rows a table has.", 1)
def _countrows(compiler: Compiler, node: Call, scope: Scope) -> Scalar:
    found = compiler.rowset(node.args[0], scope)
    run = found.run
    if found.table:
        return Scalar("number", lambda *at: run(*at).bit_count() or None, "whole")
    return Scalar("number", lambda *at: len(run(*at)) or None, "whole")


# Going through a table row by row

ROWS = "Row by row"


def going(compiler: Compiler, node: Call, scope: Scope, wanted: str = "") -> tuple[Run, Scalar]:
    """The table in the first argument, and what is worked out for each of its rows."""
    found = compiler.rowset(node.args[0], scope)
    value = compiler.scalar(node.args[1], scope.through(found), wanted)
    each, work = compiler.iterate(found), value.run

    def run(around: Context, rows: tuple, variables: tuple) -> list:
        tick, results = around.clock.tick, []
        for row in each(around, rows, variables):
            tick()
            results.append(work(around, (*rows, row), variables))
        return results

    return run, value


def _going(name: str, plain: str, about: str) -> None:
    work, types, gives = GATHERS[plain]

    def build(compiler: Compiler, node: Call, scope: Scope) -> Scalar:
        run, value = going(compiler, node, scope, "number" if types == ("number",) else "")
        kind = "whole" if gives == "whole" else value.kind
        return Scalar("number" if gives == "whole" else value.type, lambda *at: work([one for one in run(*at) if one is not None]), kind)

    function(ROWS, f"{name}(table, expression)", about, 2)(build)


_going("SUMX", "SUM", "Works something out for every row of a table, and adds it up.")
_going("AVERAGEX", "AVERAGE", "Works something out for every row of a table, and takes the average.")
_going("MINX", "MIN", "Works something out for every row of a table, and takes the smallest.")
_going("MAXX", "MAX", "Works something out for every row of a table, and takes the largest.")
_going("COUNTX", "COUNT", "Works something out for every row of a table, and counts what isn't blank.")
_going("MEDIANX", "MEDIAN", "Works something out for every row of a table, and takes the middle one.")


def _word(node: Node, words: Sequence[str], what: str) -> str:
    """An argument that is one of a few words, such as MONTH or DESC."""
    if isinstance(node, Name) and node.name.upper() in words:
        return node.name.upper()
    raise FormulaError(f"{what} has to be {', '.join(words[:-1])} or {words[-1]}.", node.at)


def _order_key(value: object) -> tuple:
    """Blanks come first. The kinds of values can't be compared with each other, so they stay apart."""
    if value is None:
        return (0, 0)
    if isinstance(value, str):
        return (2, value.casefold())
    return (3, value) if isinstance(value, date) else (1, value)


@function(ROWS, "CONCATENATEX(table, expression, [delimiter], [order by], [ASC or DESC])", "Joins a text from every row of a table.", 2, 5)
def _concatenatex(compiler: Compiler, node: Call, scope: Scope) -> Scalar:
    run, _ = going(compiler, node, scope)
    between = compiler.scalar(node.args[2], scope).run if len(node.args) > 2 else lambda *at: ""
    by = going(compiler, Call(node.at, node.name, (node.args[0], node.args[3])), scope)[0] if len(node.args) > 3 else None
    down = len(node.args) > 4 and _word(node.args[4], ("ASC", "DESC"), "The order") == "DESC"

    def join_all(*at: object) -> object:
        parts = run(*at)
        if by:
            order = by(*at)
            parts = [parts[place] for place in sorted(range(len(parts)), key=lambda place: _order_key(order[place]), reverse=down)]
        text = as_text(between(*at)).join(map(as_text, parts))
        if len(text) > LONGEST_TEXT:
            raise FormulaError("This text is too long.", node.at)
        return text or None

    return Scalar("text", join_all)


@function(
    ROWS, "RANKX(table, expression, [value], [ASC or DESC], [SKIP or DENSE])",
    "The place of a value among those of a table, 1 for the largest. RANKX(ALL(Accounts[Name]), [Revenue])", 2, 5,
)  # fmt: skip
def _rankx(compiler: Compiler, node: Call, scope: Scope) -> Scalar:
    run, _ = going(compiler, node, scope)
    own = compiler.scalar(node.args[2] if len(node.args) > 2 else node.args[1], scope).run
    up = len(node.args) > 3 and _word(node.args[3], ("ASC", "DESC"), "The order") == "ASC"
    dense = len(node.args) > 4 and _word(node.args[4], ("SKIP", "DENSE"), "Ties") == "DENSE"

    def rank(*at: object) -> object:
        mine, values = _order_key(own(*at)), list(map(_order_key, run(*at)))
        ahead = [value for value in values if (value < mine if up else value > mine)]
        return len(set(ahead) if dense else ahead) + 1

    return Scalar("number", rank, "whole")


@function(ROWS, "RELATED(column)", "The value from a linked table, such as RELATED(Accounts[Type]) for a row of Ledger.", 1)
def _related(compiler: Compiler, node: Call, scope: Scope) -> Scalar:
    column = compiler.column(node.args[0], scope)
    for place in range(len(scope.frames) - 1, -1, -1):
        frame = scope.frames[place]
        if frame.place(column) is not None:
            return compiler.read_column(column, scope, node)
        link = compiler.data.all[frame.table].links.get(column.table) if frame.table else None
        if link:
            values = compiler.values(column)
            matches = compiler.data.matches(frame.table, column.table, link) if compiler.live else []
            return Scalar(column.type, lambda around, rows, variables: values[matches[rows[place]]], column.kind)
    raise FormulaError(f"RELATED needs a current row of a table that is linked to {column.table}.", node.at)


@function(ROWS, "RELATEDTABLE(table)", "The rows of another table that belong to the current row.", 1, is_table=True)
def _relatedtable(compiler: Compiler, node: Call, scope: Scope) -> Rowset:
    return calculate(compiler, compiler.rowset(node.args[0], turned(scope)), (), scope)


@function(ROWS, "EARLIER(column)", "The value in the row around the current one, when one table is gone through inside another.", 1)
def _earlier(compiler: Compiler, node: Call, scope: Scope) -> Scalar:
    return compiler.read_column(compiler.column(node.args[0], scope), scope, node.args[0], skip=1)


# Changing the filters

FILTERS = "Filters"
Change = Callable[[Context, Context, tuple, tuple], Context]
Set = Callable[[Context, tuple, tuple], list[Setting]]


def turned(scope: Scope) -> Scope:
    """Inside of a CALCULATE, where the current row is a filter already."""
    return Scope(scope.frames, scope.names, scope.slots, scope.home, len(scope.frames))


def _columns(compiler: Compiler, nodes: Iterable[Node], scope: Scope) -> list[Column]:
    return [compiler.column(node, scope) for node in nodes]


def _whole(compiler: Compiler, node: Node, scope: Scope) -> str | None:
    """The table that an argument names, or None when it is something else."""
    node, scope = compiler.unwrap(node, scope)
    return compiler.table_named(node.name, node.at) if isinstance(node, Name) and node.name.lower() not in scope.names else None


def _modifier(compiler: Compiler, node: Call, scope: Scope) -> Change | None:
    """ALL and the others that take filters away when they are an argument of CALCULATE."""
    opened, args = compiler.usage.opened, node.args
    if node.name in ("ALL", "REMOVEFILTERS", "ALLSELECTED"):
        table = _whole(compiler, args[0], scope) if len(args) == 1 else None
        if table:
            targets: list[tuple[str | None, frozenset | None]] = [(table, None)]
            opened.update((table, *(name for name in compiler.data.all[table].links if name in compiler.data.tables)))
        elif args:
            by_table: dict[str, set[str]] = {}
            for column in _columns(compiler, args, scope):
                by_table.setdefault(column.table, set()).add(column.key)
            targets = [(name, frozenset(keys)) for name, keys in by_table.items()]
            opened.update(by_table)
        else:
            targets = [(None, None)]
            opened.update(compiler.data.tables)

        def clear(result: Context, *_: object) -> Context:
            for name, keys in targets:
                if node.name == "ALLSELECTED":
                    result = result.restored(name, keys)
                else:
                    result = result.cleared() if name is None else result.widened(name, keys)
            return result

        return clear
    if node.name == "ALLEXCEPT":
        table, kept = _except(compiler, node, scope)
        opened.update(kept)
        return lambda result, *_: result.only_about(kept)
    if node.name == "USERELATIONSHIP":
        pair = _columns(compiler, args, scope)
        for one, other in (pair, pair[::-1]):
            if compiler.data.all[one.table].spare_links.get(other.table) == one.key or compiler.data.all[one.table].links.get(other.table) == one.key:
                opened.add(other.table)
                return lambda result, *_: result.linked(one.table, other.table, one.key)
        raise FormulaError("These two aren't linked. It is written as USERELATIONSHIP(Invoices[Due date], 'Date'[Date]).", node.at)
    return None


def _except(compiler: Compiler, node: Call, scope: Scope) -> tuple[str, dict[str, frozenset[str]]]:
    table = _whole(compiler, node.args[0], scope)
    if not table:
        raise FormulaError("ALLEXCEPT starts with a table, and then has the columns whose filters stay.", node.args[0].at)
    kept: dict[str, set[str]] = {name: set() for name in (table, *compiler.data.all[table].links) if name in compiler.data.tables}
    for column, arg in zip(_columns(compiler, node.args[1:], scope), node.args[1:], strict=True):
        if column.table not in kept:
            raise FormulaError(f"{column.shown} isn't a field of {table} or of a table linked to it.", arg.at)
        kept[column.table].add(column.key)
    return table, {name: frozenset(keys) for name, keys in kept.items()}


def _setting(compiler: Compiler, node: Node, scope: Scope, keep: bool = False) -> Set:
    """A filter that is an argument of CALCULATE, as a condition or as a table."""
    inner, around_it = compiler.unwrap(node, scope)
    if isinstance(inner, Call) and inner.name == "KEEPFILTERS":
        if len(inner.args) != 1:
            raise FormulaError("KEEPFILTERS is written as KEEPFILTERS(condition).", inner.at)
        return _setting(compiler, inner.args[0], around_it, True)
    known = FUNCTIONS.get(inner.name) if isinstance(inner, Call) else None
    is_rows = isinstance(inner, Name) or (known is not None and known.is_table)
    if isinstance(inner, Call) and inner.name in compiler.functions:
        # Whether someone's own function gives a table shows once it is read. Reading it twice changes nothing.
        before = set(compiler.usage.facts)
        try:
            is_rows = isinstance(compiler.anything(inner, around_it), Rowset)
        except FormulaError:
            is_rows = False
        compiler.usage.facts = before
    if not is_rows:
        return compiler.condition(node, scope, [name for name, one in FUNCTIONS.items() if one.plain], keep)
    before = set(compiler.usage.facts)
    found = compiler.rowset(node, scope)
    # Rows that only filter aren't added up.
    compiler.usage.facts = before
    run, columns, table = found.run, found.columns, found.table
    if not keep:
        compiler.usage.opened.update({table} if table else {column.table for column in columns if column.table})
    if table:
        return lambda *at: [(table, None, run(*at), keep)]
    if not any(column.table for column in columns):
        raise FormulaError("These values don't belong to a column. Write Table[Column] IN {…}, or use TREATAS.", node.at)
    return lambda *at: compiler.only(columns, run(*at), keep)


def calculate(compiler: Compiler, inner: Scalar | Rowset, filters: Iterable[Node], scope: Scope, more: Iterable[Set] = ()) -> Scalar | Rowset:
    changes: list[Change] = []
    settings: list[Set] = list(more)
    for node in filters:
        bare, around_it = compiler.unwrap(node, scope)
        change = _modifier(compiler, bare, around_it) if isinstance(bare, Call) else None
        if change:
            changes.append(change)
        else:
            settings.append(_setting(compiler, node, scope))
    work, moves = inner.run, len(scope.frames) > scope.turned

    def run(around: Context, rows: tuple, variables: tuple) -> object:
        # The filters are worked out before anything changes.
        found = [setting for one in settings for setting in one(around, rows, variables)]
        result = compiler.row_filters(around, scope, rows) if moves else around
        for change in changes:
            result = change(result, around, rows, variables)
        return work(result.applied(found) if found else result, rows, variables)

    if isinstance(inner, Scalar):
        return Scalar(inner.type, run, inner.kind)
    return Rowset(inner.columns, run, inner.table)


@function(
    FILTERS, "CALCULATE(expression, filter, …)",
    'Works something out under other filters. CALCULATE([Amount], Accounts[Type] = "Income", ALL(\'Date\'))', 1, MANY,
)  # fmt: skip
def _calculate(compiler: Compiler, node: Call, scope: Scope) -> Scalar:
    return calculate(compiler, compiler.scalar(node.args[0], turned(scope)), node.args[1:], scope)


@function(FILTERS, "CALCULATETABLE(table, filter, …)", "The rows of a table under other filters.", 1, MANY, is_table=True)
def _calculatetable(compiler: Compiler, node: Call, scope: Scope) -> Rowset:
    return calculate(compiler, compiler.rowset(node.args[0], turned(scope)), node.args[1:], scope)


@function(FILTERS, "FILTER(table, condition)", "The rows of a table for which a condition holds.", 2, is_table=True)
def _filter(compiler: Compiler, node: Call, scope: Scope) -> Rowset:
    found = compiler.rowset(node.args[0], scope)
    test = compiler.scalar(node.args[1], scope.through(found), "yes").run
    each, table = compiler.iterate(found), found.table

    def run(around: Context, rows: tuple, variables: tuple) -> object:
        tick, kept = around.clock.tick, []
        for row in each(around, rows, variables):
            tick()
            if test(around, (*rows, row), variables) is True:
                kept.append(row)
        return _mask(around, table, kept) if table else kept

    return Rowset(found.columns, run, table)


def _mask(around: Context, table: str, places: Iterable[int]) -> int:
    return mask_of(places, around.data.tables[table].size)


def _values(compiler: Compiler, columns: Sequence[Column], blank: bool, of: Callable[[Context, str], int]) -> Rowset:
    """The different values, or combinations of values, that columns of one table have."""
    tables = {column.table for column in columns}
    if len(tables) > 1:
        raise FormulaError("These columns have to be of one table. SUMMARIZE can use columns of linked tables.")
    (table,), keys = tables, [column.key for column in columns]

    def run(around: Context, rows: tuple, variables: tuple) -> list[tuple]:
        around.clock.tick(5)
        data, mask = around.data, of(around, table)
        if len(keys) == 1:
            return [(value,) for value in data.distinct(table, keys[0], mask, blank)]
        around.clock.tick(data.tables[table].size // 10)
        return list(data.tables[table].tuples(keys, mask & data.tables[table].real))

    return Rowset(tuple(columns), run)


def _seen(around: Context, table: str) -> int:
    return around.mask(table)


def _everything(around: Context, table: str) -> int:
    return around.data.tables[table].full


def _column_or_table(blank: bool, of: Callable[[Context, str], int]) -> Build:
    def build(compiler: Compiler, node: Call, scope: Scope) -> Rowset:
        if not node.args:
            raise FormulaError(f"{node.name} needs a table or columns, unless it is a filter of CALCULATE.", node.at)
        if len(node.args) == 1 and (table := _whole(compiler, node.args[0], scope)):
            compiler.usage.facts.add(table)
            return Rowset((), lambda around, rows, variables: of(around, table) & around.data.tables[table].real, table)
        if node.name in ("VALUES", "DISTINCT") and len(node.args) == 1:
            inner, at = compiler.unwrap(node.args[0], scope)
            if isinstance(inner, Call):
                found = compiler.rowset(inner, at)
                if found.table:
                    return found
                each = found.run
                return Rowset(found.columns, lambda *at: list(dict.fromkeys(each(*at))))
        return _values(compiler, _columns(compiler, node.args, scope), blank, of)

    return build


function(FILTERS, "VALUES(column or table)", "The different values of a column that the filters leave.", 1, is_table=True)(_column_or_table(True, _seen))
function(FILTERS, "DISTINCT(column or table)", "The same as VALUES, without what has no match.", 1, is_table=True)(_column_or_table(False, _seen))
function(
    FILTERS, "ALL(table or column, …)", "All rows or values, whatever the filters are. As a filter of CALCULATE, it takes filters away.", 0, MANY,
    is_table=True,
)(_column_or_table(True, _everything))  # fmt: skip
function(
    FILTERS, "ALLSELECTED([table or column], …)", "What the slicers and filters leave, without the rows and columns of the visual.", 0, MANY, is_table=True
)(_column_or_table(True, lambda around, table: (around.outer or around).mask(table)))


def _only_a_filter(compiler: Compiler, node: Call, scope: Scope) -> Rowset:
    raise FormulaError(f"{node.name} can only be a filter of CALCULATE.", node.at)


for _shape, _about, _least in (
    ("REMOVEFILTERS([table or column], …)", "Takes filters away inside of CALCULATE.", 0),
    ("KEEPFILTERS(condition)", "Adds a filter of CALCULATE to those there are, instead of replacing them.", 1),
    ("USERELATIONSHIP(column, column)", "Uses another link inside of CALCULATE, such as USERELATIONSHIP(Invoices[Due date], 'Date'[Date]).", 2),
):
    function(FILTERS, _shape, _about, _least, MANY, is_table=True)(_only_a_filter)


@function(FILTERS, "ALLEXCEPT(table, column, …)", "Takes away all filters on a table, apart from those on these columns.", 2, MANY, is_table=True)
def _allexcept(compiler: Compiler, node: Call, scope: Scope) -> Rowset:
    table, kept = _except(compiler, node, scope)
    compiler.usage.facts.add(table)
    return Rowset((), lambda around, rows, variables: around.only_about(kept).rows(table), table)


@function(FILTERS, "SELECTEDVALUE(column, [otherwise])", "The value of a column when the filters leave only one.", 1, 2)
def _selectedvalue(compiler: Compiler, node: Call, scope: Scope) -> Scalar:
    column = compiler.column(node.args[0], scope)
    other = compiler.scalar(node.args[1], scope) if len(node.args) > 1 else None
    otherwise, table, key = other.run if other else lambda *at: None, column.table, column.key
    types = {column.type, *([other.type] if other else [])} - {"any"}

    def run(around: Context, rows: tuple, variables: tuple) -> object:
        found = around.data.distinct(table, key, around.mask(table))
        return found[0] if len(found) == 1 else otherwise(around, rows, variables)

    return Scalar(types.pop() if len(types) == 1 else "any", run, column.kind)


@function(FILTERS, "HASONEVALUE(column)", "Whether the filters leave only one value of a column.", 1)
def _hasonevalue(compiler: Compiler, node: Call, scope: Scope) -> Scalar:
    column = compiler.column(node.args[0], scope)
    table, key = column.table, column.key
    return Scalar("yes", lambda around, *_: len(around.data.distinct(table, key, around.mask(table))) == 1)


@function(FILTERS, "ISFILTERED(column or table)", "Whether there is a filter on a column or table.", 1)
def _isfiltered(compiler: Compiler, node: Call, scope: Scope) -> Scalar:
    if table := _whole(compiler, node.args[0], scope):
        return Scalar("yes", lambda around, *_: bool(around.filters.get(table)))
    column = compiler.column(node.args[0], scope)
    name, key = column.table, column.key
    return Scalar("yes", lambda around, *_: any(one.columns is None or key in one.columns for one in around.filters.get(name, ())))


@function(FILTERS, "ISINSCOPE(column)", "Whether the visual is grouped by this column here. It is false in totals.", 1)
def _isinscope(compiler: Compiler, node: Call, scope: Scope) -> Scalar:
    column = compiler.column(node.args[0], scope).field
    return Scalar("yes", lambda around, *_: column in around.scope)


# Tables

TABLE = "Tables"


@function(TABLE, "TOPN(count, table, expression, [ASC or DESC])", "The first rows of a table, by what the expression gives. Ties are all kept.", 3, 4, is_table=True)
def _topn(compiler: Compiler, node: Call, scope: Scope) -> Rowset:
    number = compiler.scalar(node.args[0], scope, "number").run
    found = compiler.rowset(node.args[1], scope)
    each, table = compiler.iterate(found), found.table
    values, _ = going(compiler, Call(node.at, node.name, node.args[1:3]), scope)
    up = len(node.args) > 3 and _word(node.args[3], ("ASC", "DESC"), "The order") == "ASC"

    def run(around: Context, rows: tuple, variables: tuple) -> object:
        wanted = whole(number(around, rows, variables))
        order = list(map(_order_key, values(around, rows, variables)))
        ranked = sorted(zip(order, each(around, rows, variables), strict=True), key=lambda pair: pair[0], reverse=not up)
        last = ranked[min(wanted, len(ranked)) - 1][0] if wanted > 0 and ranked else None
        kept = [row for key, row in ranked if last is not None and (key == last or (key < last) == up)]
        return _mask(around, table, kept) if table else kept

    return Rowset(found.columns, run, table)


def combinations(around: Context, table: str, columns: Sequence[Column], extra: int | None = None) -> dict[tuple, list[int]]:
    """The combinations of values that the rows of a table have, in its own columns and those of linked tables."""
    data = around.data
    rows, lists = data.tables[table], []
    mask = around.rows(table) if extra is None else extra
    for column in columns:
        values = data.tables[column.table].columns[column.key]
        if column.table != table:
            link = around.links.get((table, column.table), rows.table.links[column.table])
            values = list(map(values.__getitem__, data.matches(table, column.table, link)))
        lists.append(values)
    around.clock.tick(rows.size // 5 + 1)
    flags, found = flags_of(mask, rows.size) if rows.size else b"", {}
    for place, row in zip(compress(range(rows.size), flags), compress(zip(*lists, strict=True), flags) if lists else iter(())):
        found.setdefault(row, []).append(place)
    return found


@function(TABLE, "SUMMARIZE(table, column, …)", "The combinations that a table has in these columns, which can be of linked tables too.", 2, MANY, is_table=True)
def _summarize(compiler: Compiler, node: Call, scope: Scope) -> Rowset:
    table = _whole(compiler, node.args[0], scope)
    if not table:
        raise FormulaError("SUMMARIZE starts with a table, such as Ledger.", node.args[0].at)
    columns = _columns(compiler, node.args[1:], scope)
    for column, arg in zip(columns, node.args[1:], strict=True):
        if column.table != table and column.table not in compiler.data.all[table].links:
            raise FormulaError(f"{column.shown} isn't a field of {table} or of a table linked to it.", arg.at)
    return Rowset(tuple(columns), lambda around, rows, variables: list(combinations(around, table, columns)))


@function(TABLE, "CROSSJOIN(table, table, …)", "Every combination of the rows of tables that VALUES, ALL or SUMMARIZE gives.", 2, 6, is_table=True)
def _crossjoin(compiler: Compiler, node: Call, scope: Scope) -> Rowset:
    found = [compiler.rowset(arg, scope) for arg in node.args]
    for one, arg in zip(found, node.args, strict=True):
        if one.table:
            raise FormulaError("CROSSJOIN needs columns, such as VALUES(Accounts[Name]).", arg.at)
    runs = [one.run for one in found]

    def run(*at: object) -> list[tuple]:
        parts, size = [one(*at) for one in runs], 1
        for part in parts:
            size *= len(part)
        if size > MOST_ROWS:
            raise FormulaError("These are too many combinations.", node.at)
        return [tuple(value for row in rows for value in row) for rows in product(*parts)]

    return Rowset(tuple(column for one in found for column in one.columns), run)


def _sets(name: str, about: str, masks: Callable[[int, int], int], rows_of: Callable[[list, list], list]) -> None:
    def build(compiler: Compiler, node: Call, scope: Scope) -> Rowset:
        one, two = (compiler.rowset(arg, scope) for arg in node.args)
        if one.table != two.table or len(one.columns) != len(two.columns):
            raise FormulaError(f"{name} needs two tables with the same columns.", node.at)
        a, b, work = one.run, two.run, masks if one.table else rows_of
        return Rowset(one.columns, lambda *at: work(a(*at), b(*at)), one.table)

    function(TABLE, f"{name}(table, table)", about, 2, is_table=True)(build)


_sets("EXCEPT", "The rows of the first table that aren't in the second.", lambda a, b: a & ~b, lambda a, b: [row for row in a if row not in set(b)])
_sets("INTERSECT", "The rows that both tables have.", lambda a, b: a & b, lambda a, b: [row for row in a if row in set(b)])
_sets("UNION", "The rows of both tables.", lambda a, b: a | b, lambda a, b: [*a, *b])


@function(TABLE, "TREATAS(values, column)", "Uses a list of values as a filter on a column.", 2, is_table=True)
def _treatas(compiler: Compiler, node: Call, scope: Scope) -> Rowset:
    found, column = compiler.rowset(node.args[0], scope), compiler.column(node.args[1], scope)
    if found.table or len(found.columns) != 1:
        raise FormulaError("TREATAS needs values of one column, such as {\"A\", \"B\"}.", node.args[0].at)
    return Rowset((column,), found.run)


@function(TABLE, "LOOKUPVALUE(result column, search column, value, …)", "Finds the row where a column has a value, and gives another column of it.", 3, 9)
def _lookupvalue(compiler: Compiler, node: Call, scope: Scope) -> Scalar:
    result = compiler.column(node.args[0], scope)
    pairs, rest = [], node.args[1:]
    for place in range(0, len(rest) - 1, 2):
        column = compiler.column(rest[place], scope)
        if column.table != result.table:
            raise FormulaError("LOOKUPVALUE searches the table that the result is in.", rest[place].at)
        pairs.append((column, compiler.scalar(rest[place + 1], scope).run))
    otherwise = compiler.scalar(rest[-1], scope).run if len(rest) % 2 else lambda *at: None

    def run(around: Context, rows: tuple, variables: tuple) -> object:
        data = around.data.tables[result.table]
        mask = data.real
        for column, value in pairs:
            mask &= data.where(column.key, (value(around, rows, variables),))
        found = around.data.distinct(result.table, result.key, mask, False)
        return found[0] if len(found) == 1 else otherwise(around, rows, variables)

    return Scalar(result.type, run, result.kind)


# Conditions

LOGIC = "Conditions"


def _merged(parts: Iterable[Scalar]) -> tuple[str, str]:
    """The type and kind of a value that is one of several."""
    parts = [part for part in parts if part.type != "any" or part.kind]
    types, kinds = {part.type for part in parts}, {part.kind for part in parts if part.kind}
    return types.pop() if len(types) == 1 else "any", kinds.pop() if len(kinds) == 1 else ""


@function(LOGIC, "IF(condition, value, [otherwise])", "One value when a condition holds, and another when it doesn't.", 2, 3)
def _if(compiler: Compiler, node: Call, scope: Scope) -> Scalar:
    test = compiler.scalar(node.args[0], scope, "yes").run
    parts = [compiler.scalar(arg, scope) for arg in node.args[1:]]
    yes, no = parts[0].run, parts[1].run if len(parts) > 1 else lambda *at: None
    type, kind = _merged(parts)
    return Scalar(type, lambda *at: yes(*at) if test(*at) else no(*at), kind)


@function(
    LOGIC, "SWITCH(value, case, result, …, [otherwise])", "The result of the first case that matches. SWITCH(TRUE(), condition, result, …) works too.",
    3, MANY,
)  # fmt: skip
def _switch(compiler: Compiler, node: Call, scope: Scope) -> Scalar:
    value, rest = compiler.scalar(node.args[0], scope).run, node.args[1:]
    cases = [(compiler.scalar(rest[place], scope).run, compiler.scalar(rest[place + 1], scope)) for place in range(0, len(rest) - 1, 2)]
    last = compiler.scalar(rest[-1], scope) if len(rest) % 2 else None
    type, kind = _merged([result for _, result in cases] + ([last] if last else []))

    def run(*at: object) -> object:
        wanted = value(*at)
        for case, result in cases:
            if equal(case(*at), wanted):
                return result.run(*at)
        return last.run(*at) if last else None

    return Scalar(type, run, kind)


@function(LOGIC, "COALESCE(value, value, …)", "The first value that isn't blank.", 2, MANY)
def _coalesce(compiler: Compiler, node: Call, scope: Scope) -> Scalar:
    parts = [compiler.scalar(arg, scope) for arg in node.args]
    type, kind = _merged(parts)
    return Scalar(type, lambda *at: next((value for part in parts if (value := part.run(*at)) is not None), None), kind)


@function(LOGIC, "IFERROR(value, otherwise)", "Another value when something can't be worked out.", 2)
def _iferror(compiler: Compiler, node: Call, scope: Scope) -> Scalar:
    parts = [compiler.scalar(arg, scope) for arg in node.args]
    type, kind = _merged(parts)

    def run(*at: object) -> object:
        try:
            return parts[0].run(*at)
        except Slow:
            raise
        except ERRORS:
            return parts[1].run(*at)

    return Scalar(type, run, kind)


# Functions that only need their values


def simple(
    group: str, shape: str, about: str, takes: Sequence[str], gives: str, work: Callable, kind: str = "", spare: int = 0, blank: bool = True, most: int = 0
) -> None:
    """`spare` arguments can be left out, and `kind` is how the result is shown, or "same" for that of the first argument.

    With `blank`, nothing comes out when nothing goes in.
    """
    name = shape.partition("(")[0]

    def build(compiler: Compiler, node: Call, scope: Scope) -> Scalar:
        parts = [compiler.scalar(arg, scope, takes[min(place, len(takes) - 1)]) for place, arg in enumerate(node.args)]
        runs, at = [part.run for part in parts], node.at

        def run(*where: object) -> object:
            values = [one(*where) for one in runs]
            if blank and values and values[0] is None:
                return None
            try:
                return work(*values)
            except FormulaError as error:
                raise error if error.at else FormulaError(str(error), at) from None
            except ERRORS:
                raise FormulaError(f"{name} can't work with these values.", at) from None

        return Scalar(gives, run, parts[0].kind if kind == "same" and parts else "" if kind == "same" else kind)

    FUNCTIONS[name] = Function(name, shape, about, group, (len(takes) - spare, most or len(takes)), build, plain=True)


simple(LOGIC, "AND(condition, condition)", "Whether both conditions hold.", ("yes", "yes"), "yes", lambda a, b: bool(a and b), blank=False)
simple(LOGIC, "OR(condition, condition)", "Whether one of the conditions holds.", ("yes", "yes"), "yes", lambda a, b: bool(a or b), blank=False)
simple(LOGIC, "NOT(condition)", "The opposite of a condition.", ("yes",), "yes", lambda a: not a, blank=False)
simple(LOGIC, "ISBLANK(value)", "Whether there is nothing.", ("",), "yes", lambda a: a is None, blank=False)
simple(LOGIC, "BLANK()", "Nothing.", (), "any", lambda: None, blank=False)
simple(LOGIC, "TRUE()", "True.", (), "yes", lambda: True, blank=False)
simple(LOGIC, "FALSE()", "False.", (), "yes", lambda: False, blank=False)

MATH = "Numbers"


def _rounded(way: str) -> Callable:
    def work(value: object, places: object = 0) -> object:
        unit = Decimal(1).scaleb(-max(min(whole(places), 12), -12))
        return (Decimal(as_number(value)) / unit).quantize(Decimal(1), way) * unit

    return work


def _multiple(way: str) -> Callable:
    def work(value: object, step: object = 1) -> object:
        step = abs(Decimal(as_number(step) or 0))
        return (Decimal(as_number(value)) / step).quantize(Decimal(1), way) * step if step else Decimal(0)

    return work


def _mod(value: object, by: object) -> object:
    a, b = Decimal(as_number(value)), Decimal(as_number(by) or 0)
    return a - b * (a / b).quantize(Decimal(1), ROUND_FLOOR) if b else None


def _logarithm(value: object, base: object = 10) -> object:
    return Decimal(as_number(value)).ln() / Decimal(as_number(base)).ln()


NUMBER = ("number",)
simple(MATH, "DIVIDE(number, by, [otherwise])", "Divides, and gives nothing, or something else, when dividing by zero.", NUMBER * 3, "number",
       lambda a, b, other=None: other if not as_number(b) else divide(a, b), spare=1)  # fmt: skip
simple(MATH, "ROUND(number, places)", "Rounds to a number of decimal places.", NUMBER * 2, "number", _rounded(ROUND_HALF_UP), "same", 1)
simple(MATH, "ROUNDUP(number, places)", "Rounds away from zero.", NUMBER * 2, "number", _rounded(ROUND_UP), "same", 1)
simple(MATH, "ROUNDDOWN(number, places)", "Rounds toward zero.", NUMBER * 2, "number", _rounded(ROUND_DOWN), "same", 1)
simple(MATH, "TRUNC(number, [places])", "Cuts off decimal places.", NUMBER * 2, "number", _rounded(ROUND_DOWN), "same", 1)
simple(MATH, "INT(number)", "Rounds down to a whole number.", NUMBER, "number", lambda a: _rounded(ROUND_FLOOR)(a), "same")
simple(MATH, "CEILING(number, [step])", "Rounds up to a multiple of the step.", NUMBER * 2, "number", _multiple(ROUND_CEILING), "same", 1)
simple(MATH, "FLOOR(number, [step])", "Rounds down to a multiple of the step.", NUMBER * 2, "number", _multiple(ROUND_FLOOR), "same", 1)
simple(MATH, "ABS(number)", "Without the minus sign.", NUMBER, "number", lambda a: abs(as_number(a)), "same")
simple(MATH, "SIGN(number)", "1, 0 or -1.", NUMBER, "number", lambda a: (as_number(a) > 0) - (as_number(a) < 0), "whole")
simple(MATH, "MOD(number, by)", "What is left after dividing.", NUMBER * 2, "number", _mod)
simple(MATH, "QUOTIENT(number, by)", "Divides, and leaves out the fraction.", NUMBER * 2, "number",
       lambda a, b: None if not as_number(b) else divide(a, b).quantize(Decimal(1), ROUND_DOWN), "whole")  # fmt: skip
simple(MATH, "POWER(number, exponent)", "Raises to a power, like ^.", NUMBER * 2, "number", power)
simple(MATH, "SQRT(number)", "The square root.", NUMBER, "number", lambda a: Decimal(as_number(a)).sqrt())
simple(MATH, "EXP(number)", "e raised to a power.", NUMBER, "number", lambda a: Decimal(as_number(a)).exp())
simple(MATH, "LN(number)", "The natural logarithm.", NUMBER, "number", lambda a: Decimal(as_number(a)).ln())
simple(MATH, "LOG(number, [base])", "The logarithm, with base 10 unless another is given.", NUMBER * 2, "number", _logarithm, "", 1)
simple(MATH, "LOG10(number)", "The logarithm with base 10.", NUMBER, "number", _logarithm)

TEXT = "Text"


def _length(value: object) -> int:
    found = whole(value)
    if found < 0:
        raise FormulaError("A number of characters can't be below zero.")
    return found


def _search(fold: bool) -> Callable:
    def work(wanted: object, text: object, start: object = 1, otherwise: object = None) -> object:
        wanted, text = as_text(wanted), as_text(text)
        if fold:
            wanted, text = wanted.lower(), text.lower()
        place = text.find(wanted, max(whole(start or 1) - 1, 0))
        return place + 1 if place >= 0 else otherwise

    return work


def _substitute(text: object, old: object, new: object, which: object = None) -> str:
    text, old, new = as_text(text), as_text(old), as_text(new)
    if not old:
        return text
    if len(text) + text.count(old) * len(new) > LONGEST_TEXT:
        raise FormulaError("This text is too long.")
    if which is None:
        return text.replace(old, new)
    parts, wanted = text.split(old), whole(which)
    return old.join(parts[:wanted]) + new + old.join(parts[wanted:]) if 0 < wanted < len(parts) else text


def _repeat(text: object, times: object) -> str:
    text, times = as_text(text), _length(times)
    if len(text) * times > LONGEST_TEXT:
        raise FormulaError("This text is too long.")
    return text * times


def _middle(text: object, start: object, length: object) -> str:
    first = _length(start)
    return as_text(text)[max(first - 1, 0) :][: _length(length)]


def _replace(text: object, start: object, length: object, new: object) -> str:
    text, first = as_text(text), max(_length(start) - 1, 0)
    return join(text[:first], new, text[first + _length(length) :])


def _format(value: object, how: object) -> object:
    return formats.shown(value, as_text(how))


simple(TEXT, "FORMAT(value, format)", 'A number or date as text, such as FORMAT([Revenue], "$#,##0") or FORMAT(TODAY(), "MMM yyyy").', ("", "text"), "text", _format)
simple(TEXT, "CONCATENATE(text, text)", "Joins two texts, like &.", ("", ""), "text", join, blank=False)
simple(TEXT, "LEFT(text, [count])", "The first characters.", ("", "number"), "text", lambda a, n=1: as_text(a)[: _length(n)], spare=1)
simple(TEXT, "RIGHT(text, [count])", "The last characters.", ("", "number"), "text",
       lambda a, n=1: as_text(a)[-_length(n) :] if _length(n) else "", spare=1)  # fmt: skip
simple(TEXT, "MID(text, start, count)", "Characters from the middle.", ("", "number", "number"), "text", _middle)
simple(TEXT, "LEN(text)", "How many characters a text has.", ("",), "number", lambda a: len(as_text(a)), "whole")
simple(TEXT, "UPPER(text)", "In capital letters.", ("",), "text", lambda a: as_text(a).upper())
simple(TEXT, "LOWER(text)", "In small letters.", ("",), "text", lambda a: as_text(a).lower())
simple(TEXT, "TRIM(text)", "Without spaces around it, or several after each other.", ("",), "text", lambda a: " ".join(as_text(a).split()))
simple(TEXT, "SUBSTITUTE(text, old, new, [which])", "Replaces a text by another wherever it is.", ("", "", "", "number"), "text", _substitute, spare=1)
simple(TEXT, "REPLACE(text, start, count, new)", "Replaces characters by where they are.", ("", "number", "number", ""), "text", _replace)
simple(TEXT, "SEARCH(find, text, [start], [otherwise])", "Where a text begins inside another, or nothing. Capital letters make no difference.",
       ("", "", "number", "number"), "number", _search(True), "whole", 2)  # fmt: skip
simple(TEXT, "FIND(find, text, [start], [otherwise])", "The same as SEARCH, but capital letters count.", ("", "", "number", "number"), "number",
       _search(False), "whole", 2)  # fmt: skip
simple(TEXT, "CONTAINSSTRING(text, find)", "Whether a text has another one inside.", ("", ""), "yes",
       lambda a, b: as_text(b).lower() in as_text(a).lower(), blank=False)  # fmt: skip
simple(TEXT, "EXACT(text, text)", "Whether two texts are the same, with capital letters.", ("", ""), "yes", lambda a, b: as_text(a) == as_text(b), blank=False)
simple(TEXT, "REPT(text, times)", "Repeats a text.", ("", "number"), "text", _repeat)
simple(TEXT, "VALUE(text)", "The number that a text has.", ("",), "number", as_number)

# Dates

DAYS = "Dates"
INTERVALS = ("DAY", "MONTH", "QUARTER", "YEAR")
ONE_DAY = timedelta(days=1)


def month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def months_later(day: date, months: int, end: bool = False) -> date:
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    if not 1 <= year <= 9998:
        raise FormulaError("This date is too far away.")
    last = month_end(year, month + 1)
    return last if end else last.replace(day=min(day.day, last.day))


def _make_date(year: object, month: object, day: object) -> date:
    first = months_later(date(min(max(whole(year), 1), 9998), 1, 1), whole(month) - 1)
    return first + timedelta(days=whole(day) - 1)


def _weekday(day: date, kind: object = 1) -> int:
    kind = whole(kind)
    return day.isoweekday() % 7 + 1 if kind == 1 else day.isoweekday() if kind == 2 else day.weekday()


def _weeknum(day: date, kind: object = 1) -> int:
    if whole(kind) == 21:
        return day.isocalendar().week
    first = date(day.year, 1, 1)
    before = first.isoweekday() % 7 if whole(kind) == 1 else first.weekday()
    return (day.timetuple().tm_yday + before - 1) // 7 + 1


def _between(start: date, end: date, interval: str) -> int | None:
    if start is None or end is None:
        return None
    if interval == "DAY":
        return (end - start).days
    if interval == "WEEK":
        return ((end - timedelta(days=end.isoweekday() % 7)) - (start - timedelta(days=start.isoweekday() % 7))).days // 7
    size = {"MONTH": 1, "QUARTER": 3, "YEAR": 12}[interval]
    return (end.year * 12 + end.month - 1) // size - (start.year * 12 + start.month - 1) // size


def _workdays(start: date, end: date) -> int | None:
    if start is None or end is None:
        return None
    if end < start:
        return -_workdays(end, start)
    weeks, rest = divmod((end - start).days + 1, 7)
    return weeks * 5 + sum((start.weekday() + place) % 7 < 5 for place in range(rest))


DAY = ("date",)
simple(DAYS, "DATE(year, month, day)", "A date from its parts.", NUMBER * 3, "date", _make_date, "date")
simple(DAYS, "YEAR(date)", "The year of a date.", DAY, "number", lambda a: a.year, "whole")
simple(DAYS, "QUARTER(date)", "The quarter of a date, 1 to 4.", DAY, "number", lambda a: (a.month + 2) // 3, "whole")
simple(DAYS, "MONTH(date)", "The month of a date, 1 to 12.", DAY, "number", lambda a: a.month, "whole")
simple(DAYS, "DAY(date)", "The day of the month.", DAY, "number", lambda a: a.day, "whole")
simple(DAYS, "WEEKDAY(date, [type])", "The day of the week. 1 is Sunday, or Monday with type 2.", ("date", "number"), "number", _weekday, "whole", 1)
simple(DAYS, "WEEKNUM(date, [type])", "The week of the year.", ("date", "number"), "number", _weeknum, "whole", 1)
simple(DAYS, "EDATE(date, months)", "The same day some months later.", ("date", "number"), "date", lambda a, n: months_later(a, whole(n)), "date")
simple(DAYS, "EOMONTH(date, months)", "The last day of the month, some months later.", ("date", "number"), "date",
       lambda a, n: months_later(a, whole(n), True), "date")  # fmt: skip
simple(DAYS, "NETWORKDAYS(start, end)", "How many Mondays to Fridays there are from one date to another.", ("date", "date"), "number", _workdays, "whole")


@function(DAYS, "TODAY()", "Today's date.", 0)
def _today(compiler: Compiler, node: Call, scope: Scope) -> Scalar:
    return Scalar("date", lambda around, *_: around.data.today, "date")


@function(DAYS, "DATEDIFF(start, end, interval)", "How many days, weeks, months, quarters or years are between two dates.", 3)
def _datediff(compiler: Compiler, node: Call, scope: Scope) -> Scalar:
    a, b = (compiler.scalar(arg, scope, "date").run for arg in node.args[:2])
    interval = _word(node.args[2], ("DAY", "WEEK", "MONTH", "QUARTER", "YEAR"), "The interval")
    return Scalar("number", lambda *at: _between(a(*at), b(*at), interval), "whole")


# Other periods. All of them go by 'Date'[Date].

PERIODS = "Periods"
Days = Callable[[Context, tuple, tuple], list[date]]


def _period_start(day: date, interval: str) -> date:
    month = {"MONTH": day.month, "QUARTER": (day.month - 1) // 3 * 3 + 1, "YEAR": 1}[interval]
    return date(day.year, month, 1)


def _period_end(day: date, interval: str) -> date:
    return months_later(_period_start(day, interval), {"MONTH": 0, "QUARTER": 2, "YEAR": 11}[interval], True)


def _from(first: date | None, last: date | None) -> list[date]:
    if first is None or last is None or last < first:
        return []
    if (last - first).days > 40_000:
        raise FormulaError("This period is too long.")
    return [first + timedelta(days=place) for place in range((last - first).days + 1)]


def _shifted(days: list[date], number: int, interval: str) -> list[date]:
    if interval == "DAY":
        return [day + timedelta(days=number) for day in days]
    months = number * {"MONTH": 1, "QUARTER": 3, "YEAR": 12}[interval]
    counts: dict[tuple[int, int], int] = {}
    for day in days:
        counts[day.year, day.month] = counts.get((day.year, day.month), 0) + 1
    found = {months_later(day, months) for day in days}
    for (year, month), count in counts.items():
        # A whole month becomes a whole month, even when it is a longer one.
        if count == calendar.monthrange(year, month)[1]:
            first = months_later(date(year, month, 1), months)
            found.update(_from(first, months_later(first, 0, True)))
    return sorted(found)


def _dates(compiler: Compiler, node: Node, scope: Scope) -> tuple[Column, Days, bool]:
    """The days that an argument is about, and whether it is simply the Date column."""
    inner, around_it = compiler.unwrap(node, scope)
    hint = "This works with 'Date'[Date]."
    if isinstance(inner, Call) or (isinstance(inner, Name) and inner.name.lower() in around_it.names):
        found = compiler.rowset(node, scope)
        if found.table or len(found.columns) != 1 or found.columns[0].field != (DATE, "Date"):
            raise FormulaError(hint, node.at)
        run = found.run
        return found.columns[0], lambda *at: sorted(row[0] for row in run(*at) if row[0]), False
    column = compiler.column(node, scope)
    if column.field != (DATE, "Date"):
        raise FormulaError(hint, node.at)

    def seen(around: Context, rows: tuple, variables: tuple) -> list[date]:
        data = around.data.tables[DATE]
        return data.pick(data.columns["Date"], around.rows(DATE))

    return column, seen, True


def _unfiltered(around: Context) -> bool:
    return not around.filters.get(DATE)


def _of_period(name: str, shape: str, about: str, least: int, most: int, work: Callable, now: bool = False) -> None:
    """A function that gives other days. `work` gets the days, today and whatever values follow."""

    def build(compiler: Compiler, node: Call, scope: Scope) -> Rowset:
        column, days, is_plain = _dates(compiler, node.args[0], scope)
        extra: list = []
        for arg in node.args[1:]:
            inner, _ = compiler.unwrap(arg, scope)
            is_word = isinstance(inner, Name) and inner.name.upper().rstrip("S") in INTERVALS and inner.name.lower() not in scope.names
            word = inner.name.upper().rstrip("S") if is_word else None
            extra.append((lambda word: lambda *at: word)(word) if word else compiler.scalar(arg, scope).run)

        def run(around: Context, rows: tuple, variables: tuple) -> list[tuple]:
            found = days(around, rows, variables)
            around.clock.tick(len(found) // 20 + 1)
            values = [one(around, rows, variables) for one in extra]
            if now and is_plain and _unfiltered(around):
                # Without any filter the calendar ends years from now. What people mean is up to today.
                found = [around.data.today]
            return [(day,) for day in work(found, *values)] if found or name in ("DATESBETWEEN", "DATESINPERIOD") else []

        return Rowset((column,), run)

    function(PERIODS, shape, about, least, most, is_table=True)(build)


def _to_date(interval: str) -> Callable:
    def work(days: list[date], year_end: object = None) -> list[date]:
        last = days[-1]
        first = _period_start(last, interval)
        if year_end is not None:
            month, day = _year_end(year_end)
            end = date(last.year, month, min(day, month_end(last.year, month).day))
            first = (end if last > end else months_later(end, -12, end == month_end(end.year, end.month))) + ONE_DAY
        return _from(first, last)

    return work


def _year_end(value: object) -> tuple[int, int]:
    match = re.fullmatch(r"\s*(\d{1,2})[/-](\d{1,2})\s*", as_text(value))
    if not match or not 1 <= int(match[1]) <= 12 or not 1 <= int(match[2]) <= 31:
        raise FormulaError('The end of the year is written as "6/30".')
    return int(match[1]), int(match[2])


def _interval(value: object) -> str:
    if value not in INTERVALS:
        raise FormulaError("The interval has to be DAY, MONTH, QUARTER or YEAR.")
    return value


def _parallel(days: list[date], number: object, interval: object) -> list[date]:
    interval = _interval(interval)
    if interval == "DAY":
        return _shifted(days, whole(number), "DAY")
    months = whole(number) * {"MONTH": 1, "QUARTER": 3, "YEAR": 12}[interval]
    first, last = (months_later(_period_start(day, interval), months) for day in (days[0], days[-1]))
    return _from(first, _period_end(last, interval))


def _beside(interval: str, way: int) -> Callable:
    def work(days: list[date]) -> list[date]:
        if interval == "DAY":
            return [days[0] - ONE_DAY] if way < 0 else [days[-1] + ONE_DAY]
        day = _period_start(days[0], interval) - ONE_DAY if way < 0 else _period_end(days[-1], interval) + ONE_DAY
        return _from(_period_start(day, interval), _period_end(day, interval))

    return work


def _in_period(days: list[date], start: object, number: object, interval: object) -> list[date]:
    number, interval = whole(number), _interval(interval)
    if start is None or not number:
        return []
    if not isinstance(start, date):
        raise FormulaError("DATESINPERIOD needs a date to start from, such as MAX('Date'[Date]).")
    if interval == "DAY":
        other = start + timedelta(days=number)
    else:
        months = number * {"MONTH": 1, "QUARTER": 3, "YEAR": 12}[interval]
        # From the end of one month to the end of another, whatever their lengths.
        ends = number < 0 and start == month_end(start.year, start.month)
        other = months_later(start, months, ends)
    return _from(start, other - ONE_DAY) if number > 0 else _from(other + ONE_DAY, start)


_of_period("DATESYTD", "DATESYTD(dates, [year end])", 'The days from the start of the year. A fiscal year can end on "6/30".', 1, 2, _to_date("YEAR"), True)
_of_period("DATESQTD", "DATESQTD(dates)", "The days from the start of the quarter.", 1, 1, _to_date("QUARTER"), True)
_of_period("DATESMTD", "DATESMTD(dates)", "The days from the start of the month.", 1, 1, _to_date("MONTH"), True)
_of_period("SAMEPERIODLASTYEAR", "SAMEPERIODLASTYEAR(dates)", "The same days a year earlier.", 1, 1, lambda days: _shifted(days, -1, "YEAR"))
_of_period("DATEADD", "DATEADD(dates, number, interval)", "The same days some days, months, quarters or years later, or earlier with a minus.", 3, 3,
           lambda days, number, interval: _shifted(days, whole(number), _interval(interval)))  # fmt: skip
_of_period("PARALLELPERIOD", "PARALLELPERIOD(dates, number, interval)", "Like DATEADD, but always whole months, quarters or years.", 3, 3, _parallel)
for _part in INTERVALS:
    _of_period(f"PREVIOUS{_part}", f"PREVIOUS{_part}(dates)", f"The {_part.lower()} before.", 1, 1, _beside(_part, -1), True)
    _of_period(f"NEXT{_part}", f"NEXT{_part}(dates)", f"The {_part.lower()} after.", 1, 1, _beside(_part, 1), True)
_of_period("DATESINPERIOD", "DATESINPERIOD(dates, start, number, interval)",
           "The days of a period from a date on, or up to it with a minus. DATESINPERIOD('Date'[Date], MAX('Date'[Date]), -3, MONTH)", 4, 4, _in_period)  # fmt: skip
_of_period("DATESBETWEEN", "DATESBETWEEN(dates, start, end)", "The days from one date to another.", 3, 3, lambda days, start, end: _from(start, end))
_of_period("FIRSTDATE", "FIRSTDATE(dates)", "The first day.", 1, 1, lambda days: days[:1])
_of_period("LASTDATE", "LASTDATE(dates)", "The last day.", 1, 1, lambda days: days[-1:])
for _part in INTERVALS[1:]:
    _of_period(f"STARTOF{_part}", f"STARTOF{_part}(dates)", f"The first day of the {_part.lower()}.", 1, 1,
               lambda days, part=_part: [_period_start(days[0], part)], True)  # fmt: skip
    _of_period(f"ENDOF{_part}", f"ENDOF{_part}(dates)", f"The last day of the {_part.lower()}.", 1, 1,
               lambda days, part=_part: [_period_end(days[-1], part)], True)  # fmt: skip


def _total(name: str, dates: str, about: str, most: int) -> None:
    def build(compiler: Compiler, node: Call, scope: Scope) -> Scalar:
        # The third argument is a filter, or the end of the fiscal year as text.
        ends = [arg for arg in node.args[2:] if isinstance(arg, Literal) and isinstance(arg.value, str)]
        filters = [arg for arg in node.args[2:] if arg not in ends]
        period = Call(node.at, dates, (node.args[1], *ends[:1]))
        return calculate(compiler, compiler.scalar(node.args[0], turned(scope)), (period, *filters), scope)

    shape = f"{name}(expression, dates, [filter]{', [year end]' if most > 3 else ''})"
    function(PERIODS, shape, about, 2, most)(build)


_total("TOTALYTD", "DATESYTD", "Something from the start of the year. TOTALYTD([Revenue], 'Date'[Date])", 4)
_total("TOTALQTD", "DATESQTD", "Something from the start of the quarter.", 3)
_total("TOTALMTD", "DATESMTD", "Something from the start of the month.", 3)
