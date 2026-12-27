"""Brings actuals in from the ledger in Accounting.

Every ledger account that isn't cash goes to a line of the plan. Debits and credits are
equal, so what those accounts did together is what cash did, and a plan that takes in all
of them ends with the cash that the bank accounts have.

A choice is "skip", "use:7" for the line with id 7, "use:7/9" for money in on 7 and money
out on 9, or "add:5" for a new line that is part of 5.
"""

import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from psycopg import Connection

from orinwon.pages import InputError
from sections.accounting.ledger.chart import BASES, load_accounts
from sections.accounting.ledger.chart import Account as LedgerAccount

from .cube import LARGEST, ZERO, Leaf, Model
from .imports import ALIASES, MOST_NEW, add_line, plain
from .store import Plan

CASH = "bank"
OPERATING = ("income", "cost_of_sales", "expense")
# Lines that belong together: money in, and money out.
PAIRS = (
    ("loans received", "loans paid back"),
    ("equipment sold", "equipment bought"),
    ("paid in by owners", "paid out to owners"),
    ("taken out of savings", "moved to savings"),
    ("other cash in", "other cash out"),
)
OTHER_CASH = "other cash in"
# Where a kind of account goes when no line has its name. The first one that the plan has is taken.
LINES = {
    "direct wages": ("direct labor", "consultant pay", "customer support", "salaries", "pay", "costs"),
    "wages": ("salaries", "office pay", "pay", "administration", "costs"),
    "payroll taxes": ("payroll taxes", "salaries", "office pay", "pay", "administration", "costs"),
    "benefits": ("benefits", "salaries", "office pay", "pay", "administration", "costs"),
    "goods": ("materials", "product costs", "costs"),
    "income": ("other revenue", "income"),
    "cost_of_sales": ("costs",),
    "expense": ("other expenses", "costs"),
    "other_income": ("other revenue", "other income", "income"),
    "other_expense": ("other expenses", "costs"),
    "interest": ("interest paid",),
    "income_tax": ("income taxes paid",),
    "receivable": ("increase in unpaid customer invoices",),
    "stock": ("increase in stock",),
    "assets": ("equipment sold",),
    "loans": ("loans received", "money borrowed"),
    "owners": ("paid in by owners",),
    "owed": ("increase in unpaid bills",),
}
# Which total a new line would be part of.
TOTALS = {
    "income": ("revenue", "income"),
    "cost_of_sales": ("cost of sales", "cost of services", "cost of service", "operating expenses", "spending"),
    "expense": ("operating expenses", "spending"),
    "other_income": ("revenue", "income"),
    "other_expense": ("operating expenses", "spending"),
    "cash": ("cash from operations", "change in cash"),
}
WAGE_NAMES = ("salaries", "wages", "payroll", "salaries and wages")


@dataclass(frozen=True)
class Months:
    """Full months of one year."""

    year: int
    first: int
    last: int

    def __post_init__(self) -> None:
        if self.last < self.first:
            raise InputError("The last month can't be before the first.")

    @property
    def all(self) -> tuple[int, ...]:
        return tuple(range(self.first, self.last + 1))

    @property
    def start(self) -> date:
        return date(self.year, self.first, 1)

    @property
    def end(self) -> date:
        return date(self.year + self.last // 12, self.last % 12 + 1, 1) - timedelta(days=1)


@dataclass(frozen=True)
class Amount:
    """What an account did in a month: its credits above zero, its debits below."""

    into: Decimal
    out: Decimal


Activity = dict[int, dict[int, Amount]]  # ledger account, month


def load_activity(db: Connection, months: Months) -> Activity:
    rows = db.execute(
        """
        SELECT account_id, extract(month FROM day)::integer AS month,
               coalesce(-sum(amount) FILTER (WHERE amount < 0), 0) AS into,
               coalesce(-sum(amount) FILTER (WHERE amount > 0), 0) AS out
        FROM ledger_lines JOIN ledger_transactions ON ledger_transactions.id = transaction_id
        WHERE NOT voided AND day BETWEEN %s AND %s
        GROUP BY 1, 2
        """,
        (months.start, months.end),
    )
    found: Activity = {}
    for row in rows:
        found.setdefault(row["account_id"], {})[row["month"]] = Amount(row["into"], row["out"])
    return found


def cash_on(db: Connection, day: date) -> Decimal:
    """What the bank accounts have at the end of a day."""
    row = db.execute(
        """
        SELECT coalesce(sum(amount), 0) AS cash
        FROM ledger_lines JOIN ledger_transactions ON ledger_transactions.id = transaction_id
        JOIN ledger_accounts ON ledger_accounts.id = account_id
        WHERE NOT voided AND type = %s AND day <= %s
        """,
        (CASH, day),
    ).fetchone()
    return row["cash"]


class Lines:
    """The lines of a plan that can take amounts from the ledger."""

    def __init__(self, model: Model) -> None:
        self.accounts = model.accounts
        self.names = {plain(item.name): item.id for item in model.accounts.items.values()}
        # Total rules also work out actuals, so those lines and balances can't be filled.
        self.open = {
            id
            for id, item in model.accounts.items.items()
            if item.format == "money" and not (model.accounts.children.get(id) or item.total_rule)
            and item.carries_from is None
        }  # fmt: skip
        self.totals = {
            id for id, item in model.accounts.items.items() if item.format == "money" and model.accounts.children.get(id)
        }
        self.pairs = [
            (self.names[into], self.names[out])
            for into, out in PAIRS
            if {self.names.get(into), self.names.get(out)} <= self.open
            and self.sign(self.names[into]) > 0 > self.sign(self.names[out])
        ]

    def sign(self, id: int) -> int:
        """1 when the line raises the result or the cash of its statement, and -1 when it lowers it."""
        sign, item = 1, self.accounts.items[id]
        while item.parent_id is not None:
            sign *= item.weight
            item = self.accounts.items[item.parent_id]
        return sign

    def first_of(self, names: tuple[str, ...], among: set[int]) -> int | None:
        return next((id for name in names if (id := self.names.get(name)) in among), None)

    def read(self, choice: str) -> tuple[int | None, int | None]:
        """The lines of a "use" choice, for money in and money out."""
        match = re.fullmatch(r"use:(\d{1,9})(?:/(\d{1,9}))?", choice)
        into, out = (int(id) if id else None for id in match.groups()) if match else (None, None)
        if into not in self.open or (out and (into, out) not in self.pairs):
            return None, None
        return into, out

    def cash_start(self) -> int | None:
        """The balance that the year's opening cash goes to."""
        items = self.accounts.items.values()
        return next((i.id for i in items if i.carries_from is not None and self.accounts.statement[i.id] == "cash"), None)


def payroll_kinds(db: Connection) -> dict[int, str]:
    """What the accounts that payroll posts to are for."""
    kinds = {"wages": "wages", "taxexp": "payroll taxes", "contribexp": "benefits"}
    rows = db.execute("SELECT account_id, split_part(key, ':', 1) AS kind FROM pay_accounts")
    return {row["account_id"]: kinds[row["kind"]] for row in rows if row["kind"] in kinds}


def _kind(account: LedgerAccount, payroll: str | None) -> str:
    name, type = plain(account.name), account.type
    if account.is_income:
        if payroll or (type in ("cost_of_sales", "expense") and (name in WAGE_NAMES or account.cash_flow == "employees")):
            kind = payroll or ("payroll taxes" if "tax" in name else "wages")
            return "direct wages" if kind == "wages" and type == "cost_of_sales" else kind
        if name in ("cost of goods sold", "cogs"):
            return "goods"
        if type.startswith("other_") and account.cash_flow in ("interest", "income_tax"):
            return account.cash_flow
        return type
    if type == "receivable" or account.cash_flow == "customers":
        return "receivable"
    if "inventory" in name or "stock" in name.split():
        return "stock"
    return {"fixed_asset": "assets", "long_term_liability": "loans", "equity": "owners"}.get(type, "owed")


def _is_depreciation(account: LedgerAccount) -> bool:
    return account.type == "fixed_asset" and bool(re.search("depreciation|amortization", account.name, re.I))


def suggest(lines: Lines, account: LedgerAccount, payroll: str | None, can_add: bool) -> str:
    """Where an account would go, by its name and then by what kind of account it is."""
    statement = "income" if account.is_income else "cash"
    on_statement = {id for id in lines.open if lines.accounts.statement[id] == statement}
    alike = next((group for group in ALIASES if plain(account.name) in group), ())
    if not payroll and (line := lines.first_of((plain(account.name), *alike), on_statement)):
        return f"use:{line}"
    if _is_depreciation(account):
        # It isn't paid, so it is added back to the operating income that it lowered.
        line = next((id for id in on_statement if "depreciation" in plain(lines.accounts.items[id].name)), None)
    else:
        # Interest and income taxes are below operating income, so plans have them with the cash.
        names = LINES[_kind(account, payroll)]
        if account.type not in OPERATING:
            names = (*names, OTHER_CASH)
        line = lines.first_of(names, lines.open)
    if line:
        out = next((out for into, out in lines.pairs if into == line), None)
        return f"use:{line}/{out}" if out else f"use:{line}"
    parent = lines.first_of(TOTALS[account.type if account.is_income else "cash"], lines.totals)
    return f"add:{parent}" if can_add and parent else "skip"


def load_choices(plan: Plan, lines: Lines) -> dict[int, str]:
    """What was chosen before, where those lines can still be used."""
    saved = {}
    for row in plan.db.execute("SELECT ledger_id, account_id, out_id FROM plan_ledger_links WHERE plan_id = %s", (plan.id,)):
        choice = "skip"
        if row["account_id"]:
            choice = f"use:{row['account_id']}" + (f"/{row['out_id']}" if row["out_id"] else "")
            if lines.read(choice) == (None, None):
                continue
        saved[row["ledger_id"]] = choice
    return saved


def overview(plan: Plan, months: Months, can_add: bool) -> dict:
    """The accounts with amounts in these months, each with its line of the plan or a choice to start from."""
    lines = Lines(plan.load_model())
    saved, payroll = load_choices(plan, lines), payroll_kinds(plan.db)
    activity = load_activity(plan.db, months)
    accounts = [
        {
            "id": id,
            "label": account.label,
            "place": BASES[account.type].section,
            "amount": float(-account.sign * sum((amount.into + amount.out for amount in activity[id].values()), ZERO)),
            "choice": saved.get(id) or suggest(lines, account, payroll.get(id), can_add),
            "is_saved": id in saved,
        }
        for id, account in load_accounts(plan.db).items()
        if id in activity and account.type != CASH
    ]
    return {"accounts": accounts, "pairs": lines.pairs, "lines": sorted(lines.open), "totals": sorted(lines.totals)}


def bring_in(plan: Plan, user_id: int, months: Months, choices: dict[int, str], is_admin: bool) -> dict:
    """Replace the actuals of these months with what the ledger has, as one change to undo.

    Only admins decide where accounts go. For others, what was chosen before or is suggested counts.
    """
    db = plan.db
    ledger = load_accounts(db)
    activity = {id: by_month for id, by_month in load_activity(db, months).items() if ledger[id].type != CASH}
    if not activity:
        raise InputError("Accounting has no transactions in these months.")
    lines = Lines(plan.load_model())
    saved, payroll = load_choices(plan, lines), payroll_kinds(db)
    if not is_admin:
        choices = {}
    links: dict[int, tuple[int | None, int | None]] = {}
    added, skipped = [], []
    for id in activity:
        account = ledger[id]
        choice = choices.get(id) or saved.get(id) or suggest(lines, account, payroll.get(id), is_admin)
        if choice == "skip":
            links[id] = (None, None)
            skipped.append(account.label)
        elif choice.startswith("add:"):
            parent = int(choice[4:]) if re.fullmatch(r"add:\d{1,9}", choice) else None
            if parent not in lines.totals:
                raise InputError(f"{account.label}: choose where the new line goes.")
            is_cash = lines.accounts.statement[parent] == "cash"
            name = "Depreciation, which isn't paid" if is_cash and _is_depreciation(account) else account.name
            links[id] = (add_line(plan, name, parent), None)
            added.append(name)
            if len(added) > MOST_NEW:
                raise InputError(f"That adds more than {MOST_NEW} lines. Put some accounts into lines that are there.")
        else:
            links[id] = lines.read(choice)
            if links[id] == (None, None):
                raise InputError(f"{account.label}: that line of the plan can't be used. Choose another one.")
    lines = Lines(plan.load_model())

    # Every line that takes in an account, now or before, starts from nothing.
    filled = {line for pair in links.values() for line in pair if line}
    filled |= {line for choice in saved.values() for line in lines.read(choice) if line}
    cells: dict[Leaf, Decimal] = {(line, month): ZERO for line in filled for month in months.all}
    for id, (into, out) in links.items():
        if not into:
            continue
        for month, amount in activity[id].items():
            for line, value in ((into, amount.into), (out or into, amount.out)):
                cells[line, month] += value * lines.sign(line)
    start = lines.cash_start()
    if start and months.first == 1:
        cells[start, 1] = cash_on(db, months.start - timedelta(days=1))
    if any(abs(value) > LARGEST for value in cells.values()):
        raise InputError("Accounting has an amount that is too large for a plan.")

    actual = next(version for version in plan.load_versions().values() if version.kind == "actual")
    changed = plan.save(user_id, f"Actuals from Accounting, {months.year}", actual, months.year, dict(cells))
    if is_admin:
        _save_links(plan, links)
    return {
        "lines": len(filled),
        "cells": changed,
        "added": added,
        "skipped": skipped,
        "checks": _checks(plan, months, activity, ledger, start),
        "version": actual.id,
    }


def _save_links(plan: Plan, links: dict[int, tuple[int | None, int | None]]) -> None:
    with plan.db.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO plan_ledger_links (plan_id, ledger_id, account_id, out_id) VALUES (%s, %s, %s, %s)
            ON CONFLICT (plan_id, ledger_id) DO UPDATE SET account_id = excluded.account_id, out_id = excluded.out_id
            """,
            [(plan.id, id, *pair) for id, pair in links.items()],
        )


def _checks(
    plan: Plan, months: Months, activity: Activity, ledger: dict[int, LedgerAccount], start: int | None
) -> list[dict]:
    """The two numbers that show whether the plan took in everything, next to those of the books."""
    model = plan.load_model()
    actual = next(version for version in plan.load_versions().values() if version.kind == "actual")
    cube = plan.load_planner(model, actual, months.year).cube
    items, checks = model.accounts.items, []

    def check(name: str, books: Decimal, line: int, period: tuple[int, ...]) -> None:
        checks.append(
            {
                "name": name,
                "line": items[line].name,
                "books": float(books),
                "plan": float(cube.value(line, period) or ZERO),
            }
        )

    tops = model.accounts.children[None]
    result = next((t for t in tops if model.accounts.statement[t] == "income" and model.accounts.children.get(t)), None)
    if result:
        earned = sum(
            (a.into + a.out for id, by in activity.items() if ledger[id].type in OPERATING for a in by.values()), ZERO
        )
        check("Operating income", earned, result, months.all)
    if start:
        check("Cash at the end", cash_on(plan.db, months.end), items[start].carries_from, (months.last,))
    return checks
