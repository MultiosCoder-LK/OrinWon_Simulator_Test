"""The calculations, modeled on TM1.

- Totals add up from what is below them: accounts and months.
- Rules work out some accounts from others.
- Typing on a total spreads the number over the cells that make it up.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal, localcontext

from orinwon.pages import InputError

from .formulas import accounts_in, parse, work_out

ZERO = Decimal(0)
CENT = Decimal("0.01")
# How finely typed and spread numbers are kept.
STEPS = {"money": CENT, "number": CENT, "percent": Decimal("0.000001")}
LARGEST = Decimal("1e12")

YEAR = tuple(range(1, 13))
Months = tuple[int, ...]
Leaf = tuple[int, int]  # account, month
Cells = dict[Leaf, Decimal]


@dataclass(frozen=True)
class Account:
    id: int
    name: str
    parent_id: int | None
    weight: int
    format: str
    month_rule: str | None
    total_rule: str | None
    headline: bool
    statement: str = "income"
    # For a balance: each month starts with what that account had a month earlier.
    carries_from: int | None = None


class Tree:
    """Accounts in display order, each one before the items below it."""

    def __init__(self, items: Iterable[Account]) -> None:
        self.children: dict[int | None, list[int]] = defaultdict(list)
        self.items: dict[int, Account] = {}
        self.depth: dict[int, int] = {}
        # An account is on the statement of the one at the top.
        self.statement: dict[int, str] = {}
        by_id = {item.id: item for item in items}
        for item in by_id.values():
            self.children[item.parent_id].append(item.id)

        def place(parent: int | None, depth: int) -> None:
            for child in self.children.get(parent, []):
                self.items[child] = by_id[child]
                self.depth[child] = depth
                self.statement[child] = by_id[child].statement if parent is None else self.statement[parent]
                place(child, depth + 1)

        place(None, 0)

    def below(self, item: int) -> list[int]:
        """The item and everything under it."""
        return [item] + [found for child in self.children.get(item, []) for found in self.below(child)]

    def leaves(self, item: int) -> list[int]:
        return [found for found in self.below(item) if not self.children.get(found)]


@dataclass(frozen=True)
class Model:
    accounts: Tree

    def feeding_rules(self, account: int) -> set[int]:
        """The lines that rules below this account depend on, directly or through other rules."""
        found: set[int] = set()
        waiting = self.accounts.leaves(account)
        while waiting:
            for used in accounts_in(self.accounts.items[waiting.pop()].month_rule):
                new = set(self.accounts.leaves(used)) - found
                found |= new
                waiting += new
        return found

    def check_rules(self) -> None:
        """Refuse rules that, through each other, depend on themselves."""
        for kind in ("month_rule", "total_rule"):
            finished: set[int] = set()

            def visit(account: int, path: tuple[int, ...], kind: str = kind, finished: set[int] = finished) -> None:
                if account in path:
                    names = " → ".join(self.accounts.items[a].name for a in (*path[path.index(account) :], account))
                    raise InputError(f"That formula goes round in a circle: {names}.")
                if account in finished:
                    return
                used = accounts_in(getattr(self.accounts.items[account], kind))
                for other in (*self.accounts.children.get(account, []), *sorted(used)):
                    visit(other, (*path, account))
                finished.add(account)

            for account in self.accounts.items:
                visit(account, ())


class Cube:
    """One version of one year. Each value is worked out once, when first asked for.

    In `actual_months` the numbers are actuals. There, lines such as payroll taxes
    are typed instead of worked out, and only ratios still follow their rule.
    """

    def __init__(self, model: Model, cells: Cells, actual_months: Iterable[int] = ()) -> None:
        self.model = model
        self.cells = cells
        self.actual_months = frozenset(actual_months)
        self._known: dict[tuple[int, Months], Decimal | None] = {}

    def value(self, account: int, months: Months) -> Decimal | None:
        """None means there's no answer, such as a margin without revenue."""
        key = (account, months)
        if key not in self._known:
            self._known[key] = self._work_out(*key)
        return self._known[key]

    def _amount(self, account: int, months: Months) -> Decimal:
        return self.value(account, months) or ZERO

    def _work_out(self, account: int, months: Months) -> Decimal | None:
        parts = self.model.accounts.children.get(account)
        if parts:
            weights = self.model.accounts.items
            return sum((weights[part].weight * self._amount(part, months) for part in parts), ZERO)
        carries_from = self.model.accounts.items[account].carries_from
        if carries_from is not None:
            # A quarter or year starts with what its first month starts with.
            if months[0] == 1:
                return self.cells.get((account, 1), ZERO)
            return self.value(carries_from, (months[0] - 1,))
        rule = self.rule(account, months[0] if len(months) == 1 else None)
        if rule:
            result = work_out(parse(rule), lambda other: self._amount(other, months))
            is_money = self.model.accounts.items[account].format == "money"
            return result.quantize(CENT, ROUND_HALF_EVEN) if is_money and result is not None else result
        if len(months) > 1:
            return sum((self._amount(account, (month,)) for month in months), ZERO)
        return self.cells.get((account, months[0]), ZERO)

    def rule(self, account: int, month: int | None) -> str | None:
        """The rule for a single month, or for a total when month is None."""
        item = self.model.accounts.items[account]
        return item.total_rule if month is None or month in self.actual_months else item.month_rule

    def is_typed(self, account: int, month: int) -> bool:
        """Whether this line's number for this month is typed, not worked out or carried over."""
        carries = self.model.accounts.items[account].carries_from is not None
        return not self.rule(account, month) and not (carries and month != 1)


@dataclass(frozen=True)
class Planner:
    """Changes a version's numbers. `closed` months of a forecast can't be changed."""

    cube: Cube
    closed: frozenset[int] = frozenset()

    def is_empty(self, statement: str) -> bool:
        """Whether every month of a statement that can be typed in is still without numbers."""
        on = self.cube.model.accounts.statement
        return len(self.closed) < len(YEAR) and not any(
            value
            for (account, month), value in self.cube.cells.items()
            if month not in self.closed and on[account] == statement
        )

    def with_cells(self, cells: dict[Leaf, Decimal | None]) -> "Planner":
        merged = self.cube.cells | {leaf: value for leaf, value in cells.items() if value is not None}
        return Planner(Cube(self.cube.model, merged, self.cube.actual_months), self.closed)

    def why_locked(self, account: int, months: Months) -> str:
        """Why a cell can't be typed in, or nothing when it can."""
        below = self.cube.model.accounts.leaves(account)
        if len({self._sign(account, leaf) for leaf in below}) > 1:
            return "mixed"
        open_months = [month for month in months if month not in self.closed]
        if not open_months:
            return "closed"
        if not any(self.cube.is_typed(leaf, month) for leaf in below for month in open_months):
            return "rule" if self.cube.model.accounts.items[account].carries_from is None else "carried"
        return ""

    def _sign(self, top: int, account: int) -> int:
        sign = 1
        while account != top:
            item = self.cube.model.accounts.items[account]
            sign *= item.weight
            account = item.parent_id
        return sign

    def leaves(self, account: int, months: Months) -> list[Leaf]:
        """The cells below that hold typed numbers."""
        return [
            (line, month)
            for line in self.cube.model.accounts.leaves(account)
            for month in months
            if month not in self.closed and self.cube.is_typed(line, month)
        ]

    def spread(self, account: int, months: Months, typed: str) -> Cells:
        """The cells to change so that this one shows what was typed."""
        item = self.cube.model.accounts.items[account]
        if locked := self.why_locked(account, months):
            raise InputError(f"{item.name}: {LOCKED[locked]}")
        return self.reach(account, months, read_amount(typed, item, self.cube.value(account, months) or ZERO))

    def reach(self, account: int, months: Months, target: Decimal) -> Cells:
        """The cells to change so that this one shows the target. It must not be locked."""
        item = self.cube.model.accounts.items[account]
        leaves = self.leaves(account, months)
        step = STEPS[item.format]
        if leaves == [(account, months[0])] or item.total_rule:
            # A single cell, or a rate, which is the same everywhere rather than shared out.
            return dict.fromkeys(leaves, target.quantize(step, ROUND_HALF_EVEN))
        return self._share_out((account, months), leaves, target, step)

    def _share_out(self, cell: tuple[int, Months], leaves: list[Leaf], target: Decimal, step: Decimal) -> Cells:
        def total(cells: Cells) -> Decimal:
            trial = Cube(self.cube.model, self.cube.cells | cells, self.cube.actual_months)
            return trial.value(*cell) or ZERO

        # What stays put, such as closed months, even when every open cell is zero.
        fixed = total(dict.fromkeys(leaves, ZERO))
        # In proportion to the current numbers, or equally when there are none.
        shape = {leaf: self.cube.cells.get(leaf, ZERO) for leaf in leaves}
        if total(shape) == fixed:
            shape = dict.fromkeys(leaves, Decimal(1))
        reach = total(shape) - fixed
        if not reach:
            raise InputError("The rules below this total leave nothing to change.")
        with localcontext(prec=40):
            factor = (target - fixed) / reach
            # Rounding the running sum, not each cell, keeps every group of cells true to its share.
            shared, exact, given = {}, ZERO, ZERO
            for leaf, value in shape.items():
                exact += value * factor
                shared[leaf] = exact.quantize(step, ROUND_HALF_EVEN) - given
                given += shared[leaf]

        # Rules round too, which can leave a few cents over. They go to the largest cell no rule depends on.
        left_over = target - total(shared)
        feeding_rules = self.cube.model.feeding_rules(cell[0])
        spare = [leaf for leaf in leaves if shape[leaf] and leaf[0] not in feeding_rules]
        if left_over and spare:
            largest = max(spare, key=lambda leaf: abs(shared[leaf]))
            shared[largest] += left_over.quantize(step, ROUND_HALF_EVEN) * self._sign(cell[0], largest[0])
            left_over = target - total(shared)
        if abs(left_over) > max(Decimal(1), CENT * len(leaves)):
            raise InputError("The rules below this total don't allow that number. Change the lines below it instead.")
        if any(abs(value) > LARGEST for value in shared.values()):
            raise InputError("That number is too large.")
        return shared


LOCKED = {
    "mixed": "this adds some lines and subtracts others. Change the lines below it instead.",
    "closed": "this month is closed, so it shows the actual number.",
    "rule": "this is worked out by a formula.",
    "carried": "this carries over from the month before. Type the amount for January instead.",
}


def read_amount(typed: str, item: Account, current: Decimal) -> Decimal:
    """What was typed, as a number. Takes 1,200 and (500) and 1.5k and +10%."""
    text = typed.strip().lower().replace("−", "-").replace(",", "").replace("$", "").replace(" ", "")
    if not text:
        return ZERO
    if text.startswith("(") and text.endswith(")"):
        text = f"-{text[1:-1]}"
    try:
        if text.endswith("%") and item.format != "percent":
            change = Decimal(text[:-1]) / 100
            if text[0] not in "+-":
                raise InputError(f"Type +{text} or -{text} to raise or lower the number by that much.")
            if not current:
                raise InputError("There's no number here to change by a percentage yet.")
            amount = current * (1 + change)
        elif item.format == "percent":
            amount = Decimal(text.removesuffix("%")) / 100
        else:
            size = {"k": 1_000, "m": 1_000_000, "b": 1_000_000_000}.get(text[-1])
            amount = Decimal(text[:-1]) * size if size else Decimal(text)
    except ArithmeticError:
        raise InputError(f"{item.name}: enter a number, such as 1200, 1.5k or +10%.") from None
    if not amount.is_finite() or abs(amount) > LARGEST:
        raise InputError("That number is too large.")
    return amount
