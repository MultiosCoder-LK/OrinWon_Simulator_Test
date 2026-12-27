"""Puts the statements from a file into a plan.

First `suggest` says what each line of the file would become. Then `put_in` does it, with what the
person chose for the lines that the plan doesn't have.

A choice is "skip", "use:7" for the account with id 7, "add:7" for a new account that is part of 7,
"add:" for a new one that isn't part of anything, or "row:3" for one that is part of line 3 of its sheet.
"""

import re
from decimal import ROUND_HALF_EVEN, Decimal

from orinwon.pages import InputError

from .cube import LARGEST, STEPS, ZERO, Account, Cells, Model, Months, Planner
from .files import Row, Sheet
from .setup import save_account
from .store import Key, Plan, Version

MOST_NEW = 300
# Other names for the same thing. The first one that the plan has is suggested.
ALIASES = (
    ("revenue", "sales", "income", "net sales", "net revenue", "turnover"),
    ("cost of sales", "cost of services", "cost of service", "cost of goods sold", "cogs", "cost of revenue"),
    ("operating expenses", "expenses", "costs", "spending", "opex", "overhead"),
    ("operating income", "operating profit", "net operating income", "result", "money left over"),
    ("change in cash", "net change in cash", "net increase in cash", "net cash flow"),
    ("cash from operations", "cash from operating activities", "net cash from operating activities"),
    ("cash from investing", "cash from investing activities", "net cash from investing activities"),
    ("cash from financing", "cash from financing activities", "net cash from financing activities"),
    ("cash at the start", "opening cash", "beginning cash", "opening balance", "cash at beginning of period"),
    ("cash at the end", "closing cash", "ending cash", "closing balance", "cash at end of period"),
    ("salaries", "wages", "salaries and wages", "payroll"),
    ("advertising", "marketing", "marketing and advertising", "advertising and marketing"),
    ("rent and utilities", "rent"),
)
# Lines that are usually worked out from others, so adding them would count things twice.
RESULTS = re.compile(r"(sub-?)?total\b|net\b|gross\b|ebit|.*\b(margin|profit|loss|operating income)\b", re.I)


def plain(name: str) -> str:
    return " ".join(name.lower().rstrip(": ").split())


def without_total(name: str) -> str:
    return re.sub(r"^total( for)? | total$", "", plain(name))


def find_account(names: dict[str, int], name: str) -> int | None:
    return names.get(plain(name), names.get(without_total(name)))


def _names(model: Model) -> dict[str, int]:
    return {plain(item.name): item.id for item in model.accounts.items.values()}


def _has_numbers(row: Row) -> bool:
    return any(value is not None for value in row.values)


def _parents(rows: list[Row]) -> list[int | None]:
    """The line that each line is part of, going by indents, or else by headings without numbers."""
    found: list[int | None] = []
    open_rows: list[int] = []
    if len({row.indent for row in rows}) > 1:
        for number, row in enumerate(rows):
            while open_rows and rows[open_rows[-1]].indent >= row.indent:
                open_rows.pop()
            found.append(open_rows[-1] if open_rows else None)
            open_rows.append(number)
        return found
    # Where each heading's total is.
    ends = {
        without_total(row.name): number
        for number, row in enumerate(rows)
        if plain(row.name) != without_total(row.name)
    }
    for number, row in enumerate(rows):
        name = without_total(row.name)
        if ends.get(name) == number and name in (closing := [plain(rows[n].name) for n in open_rows]):
            del open_rows[closing.index(name) :]
            found.append(open_rows[-1] if open_rows else None)
            continue
        if not _has_numbers(row):
            # A heading without a total of its own ends where the next one starts.
            while open_rows and plain(rows[open_rows[-1]].name) not in ends:
                open_rows.pop()
        found.append(open_rows[-1] if open_rows else None)
        if not _has_numbers(row):
            open_rows.append(number)
    return found


def suggest(model: Model, sheets: list[Sheet], can_add: bool) -> list[list[dict]]:
    """For each line, the account with the same name, or else a choice to start from."""
    names = _names(model)
    return [_suggest_sheet(model, names, sheet, can_add) for sheet in sheets]


def _suggest_sheet(model: Model, names: dict[str, int], sheet: Sheet, can_add: bool) -> list[dict]:
    accounts = model.accounts
    parents = _parents(sheet.rows)
    has_lines = set(parents)
    matches = [find_account(names, row.name) for row in sheet.rows]
    used = {match for match, row in zip(matches, sheet.rows, strict=True) if match and _has_numbers(row)}
    choices: list[str] = []

    def takes_lines(account: int) -> bool:
        item = accounts.items[account]
        return item.format == "money" and not (item.month_rule or item.total_rule or item.carries_from is not None)

    def place(number: int) -> str:
        above = parents[number]
        while above is not None:
            account = matches[above]
            if account is None and choices[above].startswith("use:"):
                account = int(choices[above][4:])
            if account is not None:
                # A line with numbers of its own can't also have lines below it.
                if takes_lines(account) and (accounts.children.get(account) or not _has_numbers(sheet.rows[above])):
                    return f"add:{account}"
            elif choices[above] != "skip":
                return f"row:{above}"
            above = parents[above]
        for near in range(number - 1, -1, -1):
            # Next to a line that the plan has.
            if parents[near] == parents[number] and matches[near] and not accounts.children.get(matches[near]):
                parent = accounts.items[matches[near]].parent_id
                return f"add:{parent}" if parent else "add:"
        return "add:"

    for number, row in enumerate(sheet.rows):
        name = without_total(row.name)
        alike = next((group for group in ALIASES if name in group), ())
        account = next((names[other] for other in alike if other in names), None)
        if matches[number]:
            choices.append(f"use:{matches[number]}")
        elif account and account not in used:
            choices.append(f"use:{account}")
            if _has_numbers(row):
                used.add(account)
        elif number not in has_lines and (RESULTS.match(plain(row.name)) or not _has_numbers(row)):
            choices.append("skip")
        elif number in has_lines and plain(row.name) != name:
            choices.append("skip")
        else:
            choices.append(place(number) if can_add else "skip")
    return [
        {"account": match, "choice": choice, "has_numbers": _has_numbers(row), "parent": parent}
        for match, choice, row, parent in zip(matches, choices, sheet.rows, parents, strict=True)
    ]


Place = tuple[int, int, Months]  # account, year, months


def put_in(
    plan: Plan,
    user_id: int,
    version: Version,
    year: int,
    sheets: list[Sheet],
    choices: dict[str, str],
    can_add: bool,
) -> dict:
    """Store the numbers, as one change to undo, and say what happened."""
    added, skipped, repeated = [], [], []
    rows: list[tuple[int, Sheet, Row]] = []
    names = _names(plan.load_model())
    by_name: set[int] = set()
    for sheet_number, sheet in enumerate(sheets):
        statement = _statement(plan.load_model(), names, sheet)
        new: dict[int, int] = {}
        for number, row in enumerate(sheet.rows):
            account = find_account(names, row.name)
            if account:
                if _has_numbers(row):
                    if account in by_name:
                        repeated.append(row.name)
                        continue
                    by_name.add(account)
            else:
                kind, _, target = choices.get(f"{sheet_number}.{number}", "skip").partition(":")
                if kind == "skip":
                    if _has_numbers(row):
                        skipped.append(row.name)
                    continue
                if not re.fullmatch(r"\d{0,9}", target) or kind not in ("use", "add", "row"):
                    raise InputError(f"{row.name}: choose what to do with this line.")
                if kind == "use":
                    account = int(target or 0)
                    if account not in names.values():
                        raise InputError(f"{row.name}: that account doesn't exist any more. Choose the file again.")
                else:
                    if not can_add:
                        raise InputError("Only admins can add accounts.")
                    parent = int(target) if target else None
                    if kind == "row":
                        if parent not in new:
                            raise InputError(f"{row.name}: the line above it is skipped. Choose another place.")
                        parent = new[parent]
                    new[number] = account = add_line(plan, row.name, parent, statement)
                    added.append(row.name)
                    if len(added) > MOST_NEW:
                        raise InputError(f"That adds more than {MOST_NEW} accounts. Import the file in parts.")
            if _has_numbers(row):
                rows.append((account, sheet, row))

    model = plan.load_model()
    amounts: dict[Place, Decimal] = {}
    for account, sheet, row in rows:
        for period, value in zip(sheet.columns, row.values, strict=True):
            if value is not None:
                key = (account, period.year or year, period.months)
                amounts[key] = amounts.get(key, ZERO) + _amount(row, value, model.accounts.items[account].format)
    turned = _turn_costs(model, amounts)

    wanted: dict[Key, Decimal | None] = {}
    differences: list[dict] = []
    lines: set[int] = set()
    closed = 0
    for one_year in sorted({key[1] for key in amounts}):
        planner = plan.load_planner(model, version, one_year)
        here = {(account, months): value for (account, y, months), value in amounts.items() if y == one_year}
        cells, in_closed, compared = _fit(planner, here)
        closed += in_closed
        lines |= {account for account, _ in cells}
        after = planner.with_cells(cells).cube
        for account, months in compared:
            item = model.accounts.items[account]
            is_now, in_file = after.value(account, months) or ZERO, here[account, months]
            if abs(is_now - in_file) > (Decimal("0.001") if item.format == "percent" else 2):
                differences.append(
                    {
                        "name": item.name,
                        "format": item.format,
                        "year": one_year,
                        "months": months,
                        "file": float(in_file),
                        "plan": float(is_now),
                    }
                )
        wanted |= plan.differences(version, one_year, cells)
    if not wanted and not added:
        raise InputError("Nothing in this file fits here. Check the version, the months and the account names.")
    plan.change(user_id, f"Imported into {version.name}", wanted)
    return {
        "lines": len(lines),
        "cells": len(wanted),
        "years": sorted({key[1] for key in amounts}),
        "added": added,
        "skipped": skipped,
        "repeated": repeated,
        "closed": closed,
        "turned": turned,
        "differences": differences[:12],
        "more_differences": max(0, len(differences) - 12),
    }


def _statement(model: Model, names: dict[str, int], sheet: Sheet) -> str:
    """Which statement a sheet's new accounts go on when they aren't part of anything."""
    if "cash" in sheet.name.lower():
        return "cash"
    known = [model.accounts.statement[id] for row in sheet.rows if (id := find_account(names, row.name))]
    return "cash" if known.count("cash") > len(known) / 2 else "income"


def add_line(plan: Plan, name: str, parent: int | None, statement: str = "income") -> int:
    """A new account for amounts. One that is part of another is on the same statement."""
    try:
        return save_account(
            plan,
            None,
            name=re.sub(r"[\[\]{}]", "", name),
            parent_id=parent,
            weight=1,
            format="money",
            month_rule="",
            total_rule="",
            headline=False,
            statement=statement,
        )
    except InputError as problem:
        raise InputError(f"{name[:60]}: {problem}") from None


def _amount(row: Row, value: str, format: str) -> Decimal:
    amount = Decimal(value)
    if format == "percent" and abs(amount) > 1:
        amount /= 100  # Written as 7.65 instead of 7.65%.
    if abs(amount) > LARGEST:
        raise InputError(f"{row.name[:60]} has a number that is too large.")
    return amount.quantize(STEPS[format], ROUND_HALF_EVEN)


def _turn_costs(model: Model, amounts: dict[Place, Decimal]) -> bool:
    """Some statements show costs as negative numbers. In a plan they are positive and get subtracted."""

    def subtracts(item: Account) -> bool:
        sign = 1
        while item.parent_id is not None:
            sign *= item.weight
            item = model.accounts.items[item.parent_id]
        return sign < 0

    turned = False
    for statement in ("income", "cash"):
        costs = {
            key: value
            for key, value in amounts.items()
            if value and model.accounts.statement[key[0]] == statement and subtracts(model.accounts.items[key[0]])
        }
        if costs and all(value < 0 for value in costs.values()):
            amounts |= {key: -value for key, value in costs.items()}
            turned = True
    return turned


def _fit(
    planner: Planner, amounts: dict[tuple[int, Months], Decimal]
) -> tuple[Cells, int, list[tuple[int, Months]]]:
    """The cells to change, how many amounts fall in closed months, and which are only compared."""
    accounts = planner.cube.model.accounts
    in_file = {account for account, _ in amounts}
    cells: Cells = {}
    compared, totals, closed = [], [], 0
    for (account, months), amount in amounts.items():
        locked = planner.why_locked(account, months)
        if locked == "closed":
            closed += 1
        elif locked or in_file.intersection(accounts.below(account)[1:]):
            compared.append((account, months))
        elif accounts.children.get(account):
            totals.append((account, months))
        else:
            cells |= planner.reach(account, months, amount)
    # A total without any of its lines is shared out over them, as if it was typed after the rest.
    for account, months in totals:
        try:
            cells |= planner.with_cells(cells).reach(account, months, amounts[account, months])
        except InputError:
            compared.append((account, months))
    return cells, closed, compared
