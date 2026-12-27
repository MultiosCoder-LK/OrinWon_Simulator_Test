"""The cash flow statement by the direct method: what cash came in and went out, and for what.

It reads every transaction that moved money through a bank account. The other
lines of the transaction say what the money was for. A payment of a bill or an
invoice says only that, so what it was for comes from the bill or invoice.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from psycopg import Connection

from orinwon.pages import InputError

from .books import ZERO, cents, label
from .chart import Account, load_accounts
from .reports import Column, Compare, Numbers, Report, Row, balances, period_columns, shown_period, total_of, with_change

# What an account's payments are for, unless the account says otherwise.
BY_TYPE = {
    "receivable": "customers",
    "income": "customers",
    "payable": "vendors",
    "credit_card": "vendors",
    "cost_of_sales": "vendors",
    "expense": "vendors",
    "current_asset": "vendors",
    "current_liability": "operating",
    "other_income": "operating",
    "other_expense": "operating",
    "fixed_asset": "assets",
    "other_asset": "assets",
    "long_term_liability": "loans",
    "equity": "owners",
}
# Not part of the business's daily work, so a bill or invoice for these isn't an ordinary one.
APART = ("assets", "loans", "owners")

LINES = {
    "Operating activities": {
        "customers": "Received from customers",
        "vendors": "Paid to vendors and for expenses",
        "employees": "Paid to employees and for payroll taxes",
        "sales_tax": "Sales tax paid",
        "interest_in": "Interest received",
        "interest_out": "Interest paid",
        "income_tax": "Income taxes paid",
        "operating": "Other operating cash",
    },
    "Investing activities": {
        "assets_in": "Received for long-term assets",
        "assets_out": "Paid for long-term assets",
    },
    "Financing activities": {
        "loans_in": "Borrowed",
        "loans_out": "Loans repaid",
        "owners_in": "Put in by owners",
        "owners_out": "Paid to owners",
    },
}
NAMES = {line: name for lines in LINES.values() for line, name in lines.items()}


@dataclass(frozen=True)
class Movement:
    """Cash that came in (above zero) or went out for one purpose, in one transaction."""

    transaction: int
    day: date
    line: str
    amount: Decimal


def purpose(account: Account) -> str:
    if account.role in ("receivable", "payable"):
        return BY_TYPE[account.type]
    if account.role == "sales_tax":
        return "sales_tax"
    return account.cash_flow or BY_TYPE[account.type]


def _line(purpose: str, amount: Decimal) -> str:
    if purpose == "sales_tax" and amount > 0:
        return "customers"  # Tax that comes in is part of what customers pay.
    if purpose in ("interest", *APART):
        return f"{purpose}_{'in' if amount > 0 else 'out'}"
    return purpose


def _share(parts: dict[str, Decimal], total: Decimal) -> dict[str, Decimal]:
    """Divide a total like these parts. What rounding leaves goes to the largest."""
    whole = sum(parts.values(), ZERO)
    if whole == total or not whole:
        return parts
    shares = {name: cents(total * part / whole) for name, part in parts.items()}
    largest = max(parts, key=lambda name: abs(parts[name]))
    shares[largest] += total - sum(shares.values(), ZERO)
    return shares


def _by_purpose(lines: Iterable[tuple[str, Decimal]]) -> dict[str, Decimal]:
    sums: dict[str, Decimal] = {}
    for name, amount in lines:
        sums[name] = sums.get(name, ZERO) + amount
    return {name: amount for name, amount in sums.items() if amount}


def split(banks: list[Decimal], others: list[tuple[str, Decimal]]) -> dict[str, Decimal]:
    """What a journal entry's cash was for. Debits are above zero.

    An entry can have more than cash in it, such as opening balances or a fee
    taken out of a deposit. Only what went through the bank counts.
    """
    came_in = sum((amount for amount in banks if amount > 0), ZERO)
    went_out = -sum((amount for amount in banks if amount < 0), ZERO)
    sums = _by_purpose((name, -amount) for name, amount in others)
    more = {name: amount for name, amount in sums.items() if amount > 0}
    less = {name: amount for name, amount in sums.items() if amount < 0}
    if sum(more.values(), ZERO) > came_in:
        more, less = _share(more, came_in), _share(less, -went_out)
    return {name: amount for name, amount in (more | less).items() if amount}


def movements(db: Connection, accounts: dict[int, Account], first: date, last: date) -> list[Movement]:
    period = {"first": first, "last": last}
    rows = db.execute(
        """
        SELECT ledger_transactions.id, kind, day, account_id, amount
        FROM ledger_lines JOIN ledger_transactions ON ledger_transactions.id = transaction_id
        WHERE NOT voided AND day BETWEEN %(first)s AND %(last)s AND EXISTS (
            SELECT FROM ledger_lines AS cash JOIN ledger_accounts ON ledger_accounts.id = cash.account_id
            WHERE cash.transaction_id = ledger_transactions.id AND type = 'bank'
        )
        ORDER BY day, ledger_transactions.id, ledger_lines.id
        """,
        period,
    )
    entries: dict[int, dict] = {}
    for row in rows:
        entry = entries.setdefault(row["id"], {"kind": row["kind"], "day": row["day"], "banks": [], "others": []})
        account = accounts[row["account_id"]]
        if account.type == "bank":
            entry["banks"].append(row["amount"])
        else:
            entry["others"].append((purpose(account), row["amount"]))
    # What each paid invoice and bill was for.
    paid: dict[int, dict[tuple[int, Decimal], list[tuple[str, Decimal]]]] = {}
    for row in db.execute(
        """
        SELECT payment_id, document_id, ledger_applications.amount AS paid, account_id, ledger_lines.amount
        FROM ledger_applications
        JOIN ledger_transactions AS payment ON payment.id = payment_id
        JOIN ledger_lines ON ledger_lines.transaction_id = document_id AND part <> 'main'
        WHERE NOT payment.voided AND payment.day BETWEEN %(first)s AND %(last)s
        ORDER BY payment_id, document_id, ledger_lines.id
        """,
        period,
    ):
        documents = paid.setdefault(row["payment_id"], {})
        lines = documents.setdefault((row["document_id"], row["paid"]), [])
        lines.append((purpose(accounts[row["account_id"]]), row["amount"]))

    found = []
    for id, entry in entries.items():
        kind = entry["kind"]
        if kind in ("payment", "bill_payment"):
            came_in = kind == "payment"
            parts = _by_purpose(
                share
                for (_, amount), lines in paid.get(id, {}).items()
                for share in _share(
                    _by_purpose((_of_document(name, came_in), line) for name, line in lines),
                    amount if came_in else -amount,
                ).items()
            )
        else:
            parts = split(entry["banks"], entry["others"])
        sums = _by_purpose((_line(name, amount), amount) for name, amount in parts.items())
        found += [Movement(id, entry["day"], line, amount) for line, amount in sums.items()]
    return found


def _of_document(purpose: str, is_invoice: bool) -> str:
    if purpose in APART:
        return purpose
    if is_invoice:
        return "customers"
    # What a vendor's bill charges is paid to the vendor, whatever else the account is used for.
    return "vendors" if purpose in ("customers", "operating", "sales_tax") else purpose


def cash_flow(
    db: Connection, first: date, last: date, by: Literal["total", "month", "quarter"] = "total", compare: Compare = "none"
) -> Report:
    columns = period_columns(first, last, by, compare)
    accounts = load_accounts(db)
    moved = movements(db, accounts, min(c.first for c in columns), max(c.last for c in columns))

    def cash(day: date) -> Decimal:
        return total_of(accounts, balances(db, None, day), ("bank",))

    sums = [_by_purpose((m.line, m.amount) for m in moved if c.first <= m.day <= c.last) for c in columns]
    rows, change = [], [ZERO] * len(columns)
    for title, lines in LINES.items():
        used = [
            Row(name, [column.get(line, ZERO) for column in sums], 1, cash=line)
            for line, name in lines.items()
            if any(line in column for column in sums)
        ]
        total: Numbers = [sum((column.get(line, ZERO) for line in lines), ZERO) for column in sums]
        change = [a + b for a, b in zip(change, total, strict=True)]
        rows += [Row(title, kind="heading"), *used] if used else []
        rows.append(Row(f"Net cash from {title.lower()}", total, kind="total"))
    starts = [cash(column.first - timedelta(days=1)) for column in columns]
    ends = [cash(column.last) for column in columns]
    rows += [
        Row("Net change in cash", change, kind="result"),
        Row("Cash at the start", starts),
        Row("Cash at the end", ends, kind="result"),
    ]
    adds_up = all(a + b == c for a, b, c in zip(starts, change, ends, strict=True))
    warning = "" if adds_up else "The change in cash doesn't match the bank accounts. Tell whoever looks after OrinWon."
    report = Report("Cash flow statement", shown_period(first, last), columns, rows, warning)
    return with_change(report) if by == "total" and compare != "none" else report


def behind(db: Connection, line: str, first: date, last: date) -> dict:
    """The transactions that one line of the statement adds up."""
    if line not in NAMES:
        raise InputError("Choose a line of the cash flow statement.")
    amounts = {m.transaction: m.amount for m in movements(db, load_accounts(db), first, last) if m.line == line}
    rows = db.execute(
        """
        SELECT ledger_transactions.id, ledger_transactions.kind, number, day, memo, ledger_parties.name AS party
        FROM ledger_transactions LEFT JOIN ledger_parties ON ledger_parties.id = party_id
        WHERE ledger_transactions.id = ANY(%s) ORDER BY day, ledger_transactions.id
        """,
        (list(amounts),),
    )
    return {
        "name": NAMES[line],
        "period": shown_period(first, last),
        "total": sum(amounts.values(), ZERO),
        "rows": [row | {"label": label(row["kind"], row["number"]), "amount": amounts[row["id"]]} for row in rows],
    }
