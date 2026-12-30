"""Turns formulas into functions that work out numbers, with DAX's rules for filters.

Two things decide what a formula gives. The filters around it (`Context`) say which rows count, and a row, where
there is one, says which value a column has. CALCULATE changes the filters, and turns the row into filters too.
What each function does is in functions.py.
"""

import difflib
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal, DecimalException

from . import language
from .catalog import NUMBERS
from .data import Clock, Context, Dataset, Setting, mask_of, places_in
from .language import Bracket, Call, FormulaError, In, Let, Literal, Name, Node, Op, Ref, Unary, Values

# What works out a value: the filters, the row of each table that is gone through, and the variables.
Run = Callable[[Context, tuple, tuple], object]
Field = tuple[str, str]  # table, column

ZERO = Decimal(0)
LONGEST_TEXT = 20_000
MOST_NODES = 20_000


def type_of(kind: str) -> str:
    return "number" if kind in NUMBERS else kind


NOUNS = {"number": "a number", "text": "text", "date": "a date", "yes": "true or false", "any": "a value"}


@dataclass(frozen=True)
class CustomField:
    """Something a report developer made: a measure, a calculated column or a function."""

    id: str
    kind: str
    name: str
    formula: str
    # The table that a calculated column is in. A measure's only says where it is listed.
    table: str = ""
    # How it is shown. Empty follows from the formula.
    format: str = ""
    about: str = ""
    # For a function: the name of each input, and whether it is a value or an expression.
    inputs: tuple[tuple[str, str], ...] = ()
    ready: bool = False


@dataclass(frozen=True)
class Column:
    table: str
    # What it is called in the data. For a calculated column, its id.
    key: str
    name: str
    kind: str
    order: str = ""

    @property
    def type(self) -> str:
        return type_of(self.kind)

    @property
    def field(self) -> Field:
        return self.table, self.key

    @property
    def shown(self) -> str:
        table = self.table if self.table.isalnum() else f"'{self.table}'"
        return f"{table}[{self.name}]"


@dataclass(frozen=True)
class Scalar:
    type: str
    run: Run
    # How it would be shown, such as money, when that is known.
    kind: str = ""


@dataclass(frozen=True)
class Rowset:
    """A table that a formula works out. Rows of a whole table are a mask, and others are tuples."""

    columns: tuple[Column, ...]
    run: Run
    table: str | None = None


@dataclass(frozen=True)
class Frame:
    """What is known about the current row while a table is gone through."""

    table: str | None
    columns: tuple[Column, ...] = ()

    def place(self, column: Column) -> int | None:
        if self.table is not None:
            return 0 if self.table == column.table else None
        return next((place for place, one in enumerate(self.columns) if one.field == column.field), None)


@dataclass(frozen=True)
class Variable:
    slot: int
    is_: Scalar | Rowset


@dataclass(frozen=True)
class Passed:
    """An input of a function that stays an expression, with the names that count where it was written."""

    node: Node
    names: dict[str, "Variable | Passed"]


@dataclass(frozen=True)
class Scope:
    frames: tuple[Frame, ...] = ()
    names: dict[str, Variable | Passed] = field(default_factory=dict)
    slots: int = 0
    # The table that a calculated column is in, whose columns need no table name.
    home: str = ""
    # How many of the frames are filters already, because the formula is inside a CALCULATE.
    turned: int = 0

    def through(self, rows: Rowset) -> "Scope":
        return replace(self, frames=(*self.frames, Frame(rows.table, rows.columns)))


@dataclass
class Usage:
    """Which tables a formula adds up, and which ones it sets other filters on."""

    facts: set[str] = field(default_factory=set)
    opened: set[str] = field(default_factory=set)

    def add(self, other: "Usage") -> None:
        self.facts |= other.facts
        self.opened |= other.opened


class Compiler:
    """Reads formulas against what one person can see. `live` is off for only checking them, which reads no data."""

    def __init__(self, data: Dataset, fields: Iterable[CustomField], clock: Clock | None = None, live: bool = True) -> None:
        self.data = data
        self.clock = clock or Clock()
        self.live = live
        self.usage = Usage()
        self.by_id = {one.id: one for one in fields}
        self.measures = {one.name.lower(): one for one in self.by_id.values() if one.kind == "measure"}
        self.columns = {(one.table, one.name.lower()): one for one in self.by_id.values() if one.kind == "column"}
        self.functions = {one.name.upper(): one for one in self.by_id.values() if one.kind == "function"}
        self._tables = {name.lower(): name for name in data.tables}
        self._measures: dict[str, tuple[Scalar, Usage]] = {}
        self._columns: dict[str, Column] = {}
        self._open: list[str] = []
        self._nodes = 0

    # Names

    def table_named(self, name: str, at: tuple[int, int] | None = None) -> str:
        if found := self._tables.get(name.lower()):
            return found
        if known := next((table for table in self.data.all if table.lower() == name.lower()), None):
            raise FormulaError(f"You don't have access to {known}. An admin can give it to you.", at)
        raise FormulaError(f"There's no table named {name}.{_similar(name, self.data.tables)}", at)

    def column_named(self, table: str, name: str, at: tuple[int, int] | None = None) -> Column:
        for column in self.data.visible[table]:
            if column.name.lower() == name.lower():
                return Column(table, column.name, column.name, column.kind, column.order)
        if made := self.columns.get((table, name.lower())):
            return self.calculated(made, at)
        if any(column.name.lower() == name.lower() and not column.hidden for column in self.data.all[table].columns):
            raise FormulaError(f"You don't have access to {table}[{name}]. An admin can give it to you.", at)
        names = [column.name for column in self.data.visible[table]] + [one.name for key, one in self.columns.items() if key[0] == table]
        raise FormulaError(f"{table} has no field named {name}.{_similar(name, names)}", at)

    def values(self, column: Column) -> list:
        return self.data.tables[column.table].columns[column.key] if self.live else []

    def _enter(self, name: str, at: tuple[int, int] | None) -> None:
        if name in self._open:
            path = " → ".join((*self._open[self._open.index(name) :], name))
            raise FormulaError(f"This goes round in a circle: {path}.", at)
        self._open.append(name)

    def calculated(self, made: CustomField, at: tuple[int, int] | None = None) -> Column:
        """A calculated column, worked out for every row of its table the first time."""
        if found := self._columns.get(made.id):
            return found
        self._enter(f"{made.table}[{made.name}]", at)
        usage, self.usage = self.usage, Usage()
        try:
            values, scalar = self.work_out_column(made.table, made.formula, made.id)
        except FormulaError as error:
            raise _within(made, error, at) from None
        finally:
            self.usage = usage
            self._open.pop()
        if self.live:
            self.data.tables[made.table].columns.setdefault(made.id, values)
        found = Column(made.table, made.id, made.name, made.format or scalar.kind or _kind(scalar.type))
        self._columns[made.id] = found
        return found

    def work_out_column(self, table: str, formula: str, id: str | None = None) -> tuple[list, Scalar]:
        rows = self.data.tables[table]
        scope = Scope((Frame(table),), home=table)
        scalar = self.scalar(language.read(formula), scope)
        if not self.live:
            return [], scalar
        if id and id in rows.columns:
            return rows.columns[id], scalar
        around, values = Context(self.data, self.clock), []
        for place in range(rows.count):
            self.clock.tick()
            values.append(scalar.run(around, (place,), ()))
        return [*values, *[None] * (rows.size - rows.count)], scalar

    def measure(self, made: CustomField, at: tuple[int, int] | None = None) -> Scalar:
        """A measure under whatever filters there are, without a row."""
        if made.id not in self._measures:
            self._enter(f"[{made.name}]", at)
            usage, self.usage = self.usage, Usage()
            try:
                body = self.scalar(language.read(made.formula), Scope())
                self._measures[made.id] = body, self.usage
            except FormulaError as error:
                raise _within(made, error, at) from None
            finally:
                self.usage = usage
                self._open.pop()
        body, used = self._measures[made.id]
        self.usage.add(used)
        id, run = made.id, body.run

        def known(around: Context, rows: tuple, variables: tuple) -> object:
            if id not in around.known:
                around.known[id] = run(around, (), ())
            return around.known[id]

        return Scalar(body.type, known, made.format or body.kind)

    # Reading a formula

    def unwrap(self, node: Node, scope: Scope) -> tuple[Node, Scope]:
        """What someone passed to a function, in place of the input's name."""
        while isinstance(node, Name) and not node.quoted and isinstance(found := scope.names.get(node.name.lower()), Passed):
            node, scope = found.node, replace(scope, names=found.names)
        return node, scope

    def anything(self, node: Node, scope: Scope) -> Scalar | Rowset:
        self._nodes += 1
        if self._nodes > MOST_NODES:
            raise FormulaError("This formula becomes too long once its measures and functions are filled in.", node.at)
        node, scope = self.unwrap(node, scope)
        match node:
            case Literal(_, value):
                kind = "yes" if isinstance(value, bool) else "text" if isinstance(value, str) else "number"
                return Scalar(kind, lambda *_: value)
            case Ref():
                return self.read_column(self.column(node, scope), scope, node)
            case Bracket(at, name):
                if made := self.measures.get(name.lower()):
                    return self.moved(self.measure(made, at), scope)
                if scope.home:
                    return self.read_column(self.column(node, scope), scope, node)
                raise FormulaError(
                    f"There's no measure named {name}.{_similar(name, [one.name for one in self.measures.values()])} "
                    "A column needs its table, such as Ledger[Amount].", at
                )  # fmt: skip
            case Name(at, name, quoted):
                variable = None if quoted else scope.names.get(name.lower())
                if isinstance(variable, Variable):
                    slot = variable.slot
                    return replace(variable.is_, run=lambda around, rows, variables: variables[slot])
                table = self.table_named(name, at)
                self.usage.facts.add(table)
                return Rowset((), lambda around, rows, variables: around.rows(table), table)
            case Let(_, names, result):
                return self.let(names, result, scope)
            case Unary(_, sign, value):
                return self.unary(sign, value, scope)
            case Op():
                return self.operation(node, scope)
            case In():
                return self.is_in(node, scope)
            case Values(at, items):
                return self.listed(at, items, scope)
            case Call(at, name, args):
                return self.call(node, scope)
        raise FormulaError("This can't be worked out.", node.at)

    def scalar(self, node: Node, scope: Scope, wanted: str = "") -> Scalar:
        found = self.anything(node, scope)
        if isinstance(found, Rowset):
            found = self.single(found, node)
        if wanted and found.type not in (wanted, "any") and not (wanted == "number" and found.type == "yes"):
            raise FormulaError(f"This should be {NOUNS[wanted]}, and it is {NOUNS[found.type]}.", node.at)
        return found

    def single(self, found: Rowset, node: Node) -> Scalar:
        """A table with one column and one row can be used as its value."""
        if found.table is not None or len(found.columns) != 1:
            raise FormulaError(
                "One value is needed here, and this is a table. Count or add up its rows, such as with COUNTROWS or SUMX.", node.at
            )
        run, at = found.run, node.at

        def one(around: Context, rows: tuple, variables: tuple) -> object:
            values = run(around, rows, variables)
            if len(values) > 1:
                raise FormulaError("There are several values here, and only one can be used. Try MAX, or SELECTEDVALUE.", at)
            return values[0][0] if values else None

        return Scalar(found.columns[0].type, one, found.columns[0].kind)

    def rowset(self, node: Node, scope: Scope) -> Rowset:
        found = self.anything(node, scope)
        if isinstance(found, Scalar):
            raise FormulaError("A table is needed here, such as Ledger, FILTER(…) or VALUES(Accounts[Name]).", node.at)
        return found

    def column(self, node: Node, scope: Scope) -> Column:
        """The column that an argument names, without reading a value."""
        node, scope = self.unwrap(node, scope)
        if isinstance(node, Ref):
            return self.column_named(self.table_named(node.table, node.at), node.column, node.at)
        if isinstance(node, Bracket) and scope.home:
            return self.column_named(scope.home, node.name, node.at)
        raise FormulaError("A column is needed here, such as Ledger[Amount].", node.at)

    def read_column(self, column: Column, scope: Scope, node: Node, skip: int = 0) -> Scalar:
        """The value that a column has in the current row."""
        for place in range(len(scope.frames) - 1, -1, -1):
            inside = scope.frames[place].place(column)
            if inside is None:
                continue
            if skip:
                skip -= 1
                continue
            if scope.frames[place].table is None:
                return Scalar(column.type, lambda around, rows, variables: rows[place][inside], column.kind)
            values = self.values(column)
            return Scalar(column.type, lambda around, rows, variables: values[rows[place]], column.kind)
        used = "SUM" if column.type == "number" else "SELECTEDVALUE"
        linked = next((frame.table for frame in scope.frames if frame.table and column.table in self.data.all[frame.table].links), None)
        hint = f"RELATED({column.shown})" if linked else f"{used}({column.shown})"
        raise FormulaError(f"{column.shown} has many values here. Say which one, or what to do with them, such as {hint}.", node.at)

    def iterate(self, found: Rowset) -> Callable[[Context, tuple, tuple], Sequence]:
        """The rows of a table one by one, as `rows` has them."""
        run, table = found.run, found.table
        if table is None:
            return run
        size = self.data.tables[table].size
        return lambda around, rows, variables: places_in(run(around, rows, variables), size)

    # Filters

    def moved(self, scalar: Scalar, scope: Scope) -> Scalar:
        """Under the filters of the current row, if there is one. DAX calls this context transition."""
        if len(scope.frames) == scope.turned:
            return scalar
        run = scalar.run
        return replace(scalar, run=lambda around, rows, variables: run(self.row_filters(around, scope, rows), (), variables))

    def row_filters(self, around: Context, scope: Scope, rows: tuple) -> Context:
        for frame, row in zip(scope.frames[scope.turned :], rows[scope.turned :], strict=True):
            if frame.table is not None:
                around = around.narrowed(frame.table, None, 1 << row)
            else:
                around = around.applied(self.only(frame.columns, [row]))
        return around

    def only(self, columns: tuple[Column, ...], rows: Sequence[tuple], keep: bool = False) -> list[Setting]:
        """Filters that leave only these combinations of values."""
        tables = [table for table in dict.fromkeys(column.table for column in columns) if table]
        if len(tables) > 1 and len(rows) > 1:
            raise FormulaError("A filter can only list combinations of fields of one table. Use one filter for each table.")
        found = []
        for table in tables:
            places = [place for place, column in enumerate(columns) if column.table == table]
            keys = [columns[place].key for place in places]
            data = self.data.tables[table]
            if len(keys) == 1:
                mask = data.where(keys[0], {row[places[0]] for row in rows})
            else:
                wanted = {tuple(row[place] for place in places) for row in rows}
                known = data.tuples(keys, data.full)
                self.clock.tick(data.size // 10)
                mask = mask_of((place for one in wanted for place in known.get(one, ())), data.size)
            found.append((table, keys, mask, keep))
        return found

    def free_columns(self, node: Node, scope: Scope, plain: Iterable[str]) -> tuple[dict[Field, Column], bool]:
        """The columns that a condition such as Accounts[Type] = "Bank" is about, and whether nothing else changes it."""
        found: dict[Field, Column] = {}
        fixed = True

        def visit(node: Node, scope: Scope) -> None:
            nonlocal fixed
            node, scope = self.unwrap(node, scope)
            match node:
                case Ref():
                    column = self.column(node, scope)
                    found[column.field] = column
                case Bracket(at, name):
                    if name.lower() not in self.measures and scope.home:
                        column = self.column(node, scope)
                        found[column.field] = column
                        return
                    raise FormulaError("A condition here can't have a measure. Put the measure in a VAR first, or use FILTER.", at)
                case Name():
                    fixed = False
                case Unary(_, _, value):
                    visit(value, scope)
                case Op(_, _, left, right) | In(_, left, right):
                    visit(left, scope)
                    visit(right, scope)
                case Values(_, items):
                    for item in items:
                        visit(item, scope)
                case Call(_, name, args) if name in plain:
                    for arg in args:
                        visit(arg, scope)
                case Call(_, name, args) if name in self.functions:
                    fixed = False
                    for arg in args:
                        visit(arg, scope)
                case Literal():
                    pass
                case _:
                    fixed = False

        visit(node, scope)
        return found, fixed

    def condition(self, node: Node, scope: Scope, plain: Iterable[str], keep: bool = False) -> Callable[..., list[Setting]]:
        """A filter written as a condition on the columns of one table."""
        found, fixed = self.free_columns(node, scope, plain)
        columns = tuple(found.values())
        if not columns:
            raise FormulaError("A filter needs a condition on a column, such as Accounts[Type] = \"Bank\", or a table.", node.at)
        if len({column.table for column in columns}) > 1:
            raise FormulaError("One condition can only be about one table. Put the other value in a VAR first, or write two filters.", node.at)
        inner = replace(scope, frames=(*scope.frames, Frame(None, columns)))
        test, keys, table = self.scalar(node, inner, "yes").run, [column.key for column in columns], columns[0].table
        if not keep:
            self.usage.opened.add(table)
        known: list[int] = []

        def run(around: Context, rows: tuple, variables: tuple) -> list[Setting]:
            if known:
                return [(table, keys, known[0], keep)]
            data = around.data.tables[table]
            if len(keys) == 1:
                groups = (((value,), places) for value, places in data.places(keys[0]).items())
            else:
                groups = data.tuples(keys, data.full).items()
            chosen = []
            for value, places in groups:
                around.clock.tick()
                if test(around, (*rows, value), variables) is True:
                    chosen += places
            mask = mask_of(chosen, data.size)
            if fixed:
                known.append(mask)
            return [(table, keys, mask, keep)]

        return run

    # Parts of formulas

    def let(self, names: tuple[tuple[str, Node], ...], result: Node, scope: Scope) -> Scalar | Rowset:
        runs = []
        for name, node in names:
            found = self.anything(node, scope)
            runs.append(found.run)
            scope = replace(scope, names=scope.names | {name.lower(): Variable(scope.slots, found)}, slots=scope.slots + 1)
        last = self.anything(result, scope)
        inner = last.run

        def run(around: Context, rows: tuple, variables: tuple) -> object:
            for one in runs:
                variables = (*variables, one(around, rows, variables))
            return inner(around, rows, variables)

        return replace(last, run=run)

    def unary(self, sign: str, node: Node, scope: Scope) -> Scalar:
        if sign == "NOT":
            value = self.scalar(node, scope, "yes").run
            return Scalar("yes", lambda *at: not value(*at))
        found = self.scalar(node, scope, "number")
        value = found.run

        def negative(*at: object) -> object:
            number = as_number(value(*at))
            return None if number is None else -number

        return Scalar("number", negative, found.kind)

    def operation(self, node: Op, scope: Scope) -> Scalar:
        left, right = self.scalar(node.left, scope), self.scalar(node.right, scope)
        a, b, sign = left.run, right.run, node.sign
        if sign in ("&&", "||"):
            for side, found in ((node.left, left), (node.right, right)):
                if found.type not in ("yes", "any"):
                    raise FormulaError(f"{sign} needs a condition on both sides, such as [Revenue] > 100.", side.at)
            if sign == "&&":
                return Scalar("yes", lambda *at: a(*at) is True and b(*at) is True)
            return Scalar("yes", lambda *at: a(*at) is True or b(*at) is True)
        if sign == "&":
            return Scalar("text", lambda *at: join(a(*at), b(*at)))
        if sign in COMPARISONS:
            types = {left.type, right.type} - {"any"}
            if len(types) > 1 and types != {"number", "yes"}:
                raise FormulaError(f"This compares {NOUNS[left.type]} with {NOUNS[right.type]}.", node.at)
            test = COMPARISONS[sign]
            return Scalar("yes", lambda *at: test(a(*at), b(*at)))
        if "date" in (left.type, right.type) and sign in "+-":
            both = left.type == right.type
            if both and sign == "+" or (sign == "-" and right.type == "date" and left.type != "date"):
                raise FormulaError("Dates can be taken from each other, and days added to them or taken off.", node.at)
            move = days_between if both else add_days if sign == "+" else lambda one, two: add_days(one, two, -1)
            return Scalar("number" if both else "date", lambda *at: move(a(*at), b(*at)), "whole" if both else "date")
        for side, found in ((node.left, left), (node.right, right)):
            if found.type in ("date", "text"):
                raise FormulaError(f"“{sign}” needs numbers, and this is {NOUNS[found.type]}.", side.at)
        work, kinds = ARITHMETIC[sign], (left.kind, right.kind)
        kind = ""
        if sign in "+-":
            kind = left.kind if left.kind == right.kind or not right.kind else right.kind if not left.kind else "number"
        elif "money" in kinds and not (sign == "/" and right.kind == "money"):
            kind = "money"
        return Scalar("number", lambda *at: work(a(*at), b(*at)), kind)

    def is_in(self, node: In, scope: Scope) -> Scalar:
        value = self.scalar(node.left, scope)
        among = self.rowset(node.right, scope)
        if among.table is not None or len(among.columns) != 1:
            raise FormulaError("IN needs a list, such as {\"Q1\", \"Q2\"}, or a table with one column.", node.right.at)
        if len({value.type, among.columns[0].type} - {"any"}) > 1:
            raise FormulaError(f"This looks for {NOUNS[value.type]} among values that are {NOUNS[among.columns[0].type]}.", node.at)
        run, rows_of = value.run, among.run

        def test(*at: object) -> bool:
            wanted = folded(run(*at))
            return any(folded(row[0]) == wanted for row in rows_of(*at))

        return Scalar("yes", test)

    def listed(self, at: tuple[int, int], items: tuple[Node, ...], scope: Scope) -> Rowset:
        found = [self.scalar(item, scope) for item in items]
        types = {one.type for one in found} - {"any"}
        if len(types) > 1:
            raise FormulaError("The values of a list should all be of one kind.", at)
        kind = types.pop() if types else "any"
        runs = [one.run for one in found]
        # It has no table, so it can be gone through and looked in, but it doesn't filter anything.
        return Rowset((Column("", "Value", "Value", kind),), lambda *at: [(run(*at),) for run in runs])

    def call(self, node: Call, scope: Scope) -> Scalar | Rowset:
        from .functions import FUNCTIONS

        if known := FUNCTIONS.get(node.name):
            least, most = known.counts
            if not least <= len(node.args) <= most:
                raise FormulaError(f"{node.name} is written as {known.shape}.", node.at)
            return known.build(self, node, scope)
        made = self.functions.get(node.name)
        if not made:
            names = [*FUNCTIONS, *(one.name for one in self.functions.values())]
            raise FormulaError(f"There's no function named {node.name}.{_similar(node.name, names)}", node.at)
        if len(node.args) != len(made.inputs):
            raise FormulaError(f"{made.name} is written as {made.name}({', '.join(name for name, _ in made.inputs)}).", node.at)
        self._enter(f"{made.name}()", node.at)
        try:
            names: dict[str, Variable | Passed] = {}
            runs, slots = [], scope.slots
            for (name, how), arg in zip(made.inputs, node.args, strict=True):
                if how == "expression":
                    names[name.lower()] = Passed(arg, scope.names)
                    continue
                found = self.anything(arg, replace(scope, slots=slots))
                names[name.lower()] = Variable(slots, found)
                runs.append(found.run)
                slots += 1
            try:
                body = self.anything(language.read(made.formula), Scope(scope.frames, names, slots))
            except FormulaError as error:
                raise _within(made, error, node.at) from None
        finally:
            self._open.pop()
        inner = body.run

        def run(around: Context, rows: tuple, variables: tuple) -> object:
            for one in runs:
                variables = (*variables, one(around, rows, variables))
            return inner(around, rows, variables)

        return replace(body, run=run, **({"kind": made.format} if made.format and isinstance(body, Scalar) else {}))


def _similar(name: str, names: Iterable[str]) -> str:
    known = {one.lower(): one for one in names}
    found = difflib.get_close_matches(name.lower(), known, 1, 0.65)
    return f" Did you mean {known[found[0]]}?" if found else ""


def _within(made: CustomField, error: FormulaError, at: tuple[int, int] | None) -> FormulaError:
    """An error in a formula that this one uses. Its place there says nothing here."""
    text = str(error)
    if text.startswith(("In ", "This goes round", "You don't have access")):
        return FormulaError(text, at)
    return FormulaError(f"In {made.name}: {text}", at)


def _kind(type: str) -> str:
    return "text" if type == "any" else type


# Values. None is DAX's BLANK: nothing in sums, "" in text, and equal to 0.


def as_number(value: object) -> Decimal | int | None:
    if value is None or isinstance(value, int | Decimal):
        return value
    if isinstance(value, str):
        try:
            number = Decimal(value.replace(",", "").strip())
        except DecimalException:
            raise FormulaError(f"“{value[:40]}” isn't a number.") from None
        if number.is_finite():
            return number
    raise FormulaError("A date can't be used as a number.")


def whole(value: object, what: str = "This number") -> int:
    number = as_number(value) or 0
    if abs(number) > 1_000_000_000:
        raise FormulaError(f"{what} is too large.")
    return int(number)


def add(a: object, b: object) -> object:
    a, b = as_number(a), as_number(b)
    return b if a is None else a if b is None else a + b


def subtract(a: object, b: object) -> object:
    a, b = as_number(a), as_number(b)
    return a if b is None else -b if a is None else a - b


def multiply(a: object, b: object) -> object:
    a, b = as_number(a), as_number(b)
    # Whole numbers in Python have no limit, and a decimal number does.
    return None if a is None or b is None else Decimal(a) * b


def divide(a: object, b: object) -> object:
    a, b = as_number(a), as_number(b)
    return None if a is None or not b else Decimal(a) / b


def power(a: object, b: object) -> object:
    a, b = as_number(a), as_number(b)
    if a is None and b is None:
        return None
    a, b = Decimal(a or 0), Decimal(b or 0)
    if not a and b <= 0:
        return Decimal(1) if not b else None
    if a < 0 and b != b.to_integral_value():
        raise FormulaError("A negative number can't be raised to a fraction.")
    return a**b


ARITHMETIC = {"+": add, "-": subtract, "*": multiply, "/": divide, "^": power}


def add_days(day: object, days: object, sign: int = 1) -> object:
    if day is None:
        return None
    if not isinstance(day, date):
        day, days = days, day
    if not isinstance(day, date):
        raise FormulaError("Days can only be added to a date.")
    return day + timedelta(days=sign * whole(days, "This number of days"))


def days_between(a: object, b: object) -> object:
    return None if a is None or b is None else Decimal((a - b).days)


def as_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, Decimal):
        if abs(value.adjusted()) > 40:
            return f"{value:.6E}"
        # A third has no end. This is as far as a spreadsheet would write it.
        text = f"{value.quantize(Decimal(1).scaleb(max(value.adjusted() - 14, value.as_tuple().exponent))):f}"
        return (text.rstrip("0").rstrip(".") if "." in text else text) or "0"
    if isinstance(value, date):
        return f"{value.month}/{value.day}/{value.year}"
    return str(value)


def join(*parts: object) -> str:
    text = "".join(map(as_text, parts))
    if len(text) > LONGEST_TEXT:
        raise FormulaError("This text is too long.")
    return text


def folded(value: object) -> object:
    """Capital letters make no difference when texts are compared, as in DAX."""
    return value.casefold() if isinstance(value, str) else value


def _pair(a: object, b: object) -> tuple:
    if a is None or b is None:
        if a is None and b is None:
            return 0, 0
        known = b if a is None else a
        empty = "" if isinstance(known, str) else date.min if isinstance(known, date) else 0
        a, b = empty if a is None else a, empty if b is None else b
    if isinstance(a, str) and isinstance(b, str):
        return a.casefold(), b.casefold()
    if isinstance(a, str) or isinstance(b, str) or isinstance(a, date) != isinstance(b, date):
        raise FormulaError("This compares two different kinds of values, such as text with a number.")
    return a, b


def equal(a: object, b: object) -> bool:
    a, b = _pair(a, b)
    return a == b


def _compare(test: Callable[[object, object], bool]) -> Callable[[object, object], bool]:
    return lambda a, b: test(*_pair(a, b))


COMPARISONS = {
    "=": equal,
    "==": lambda a, b: (a is None) == (b is None) and equal(a, b),
    "<>": lambda a, b: not equal(a, b),
    "<": _compare(lambda a, b: a < b),
    ">": _compare(lambda a, b: a > b),
    "<=": _compare(lambda a, b: a <= b),
    ">=": _compare(lambda a, b: a >= b),
}
