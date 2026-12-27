"""The statements. Each is worked out from the ledger's lines every time it is opened.

A report is columns and rows. A row that stands for an account or a person says
so, which lets the screen open what is behind each of its numbers.
"""

import calendar
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal
from itertools import groupby
from typing import Literal

from psycopg import Connection

from orinwon.pages import InputError

from .books import ZERO, label, load_settings
from .chart import Account, load_accounts

Numbers = list[Decimal | None]
MOST_COLUMNS = 24
MOST_LINES = 5000


@dataclass(frozen=True)
class Column:
    label: str
    kind: str = "money"  # or "percent"
    # The days whose lines add up to this column. None has no beginning.
    first: date | None = None
    last: date | None = None


@dataclass(frozen=True)
class Row:
    name: str
    values: Numbers = field(default_factory=list)
    depth: int = 0
    kind: str = "line"  # or "heading", "total" and "result"
    account: int | None = None
    party: int | None = None
    # Balance sheet accounts count everything so far, whatever a column's first day is.
    first: date | None = None
    # Another report that explains this row.
    link: str | None = None
    # A line of the cash flow statement, which opens the transactions it adds up.
    cash: str | None = None


@dataclass(frozen=True)
class Report:
    title: str
    period: str
    columns: list[Column]
    rows: list[Row]
    # Something the reader should know, such as a statement that doesn't add up.
    warning: str = ""


# Days


def fiscal_start(day: date, month: int) -> date:
    """The first day of the fiscal year that a day is in."""
    return date(day.year if day.month >= month else day.year - 1, month, 1)


def add_months(day: date, months: int) -> date:
    """The same day some months later, or the last one of a shorter month. A month's end stays an end."""
    place = day.year * 12 + day.month - 1 + months
    year, month = place // 12, place % 12 + 1
    end = calendar.monthrange(year, month)[1]
    return date(year, month, end if _is_month_end(day) else min(day.day, end))


def _is_month_end(day: date) -> bool:
    return (day + timedelta(days=1)).day == 1


def before(first: date, last: date) -> tuple[date, date]:
    """The period of the same length right before this one."""
    if first.day == 1 and _is_month_end(last):
        months = (last.year - first.year) * 12 + last.month - first.month + 1
        return add_months(first, -months), first - timedelta(days=1)
    return first - (last - first) - timedelta(days=1), first - timedelta(days=1)


def shown(day: date) -> str:
    return f"{day:%b %-d, %Y}"


def shown_period(first: date, last: date) -> str:
    if first.day == 1 and _is_month_end(last):
        if (first.year, first.month) == (last.year, last.month):
            return f"{first:%b %Y}"
        if first.month == 1 and last.month == 12 and first.year == last.year:
            return str(first.year)
        return f"{first:%b %Y} – {last:%b %Y}"
    if first == last:
        return shown(first)
    if (first.year, first.month) == (last.year, last.month):
        return f"{first:%b %-d} – {last:%-d, %Y}"
    return f"{shown(first)} – {shown(last)}"


# Balances


def balances(db: Connection, first: date | None, last: date | None) -> dict[int, Decimal]:
    """What each account's lines add up to over these days, with debits above zero."""
    rows = db.execute(
        """
        SELECT account_id, sum(amount) AS amount
        FROM ledger_lines JOIN ledger_transactions ON ledger_transactions.id = transaction_id
        WHERE NOT voided
          AND (%(first)s::date IS NULL OR day >= %(first)s)
          AND (%(last)s::date IS NULL OR day <= %(last)s)
        GROUP BY account_id
        """,
        {"first": first, "last": last},
    )
    return {row["account_id"]: row["amount"] for row in rows}


def total_of(accounts: dict[int, Account], amounts: dict[int, Decimal], types: tuple[str, ...]) -> Decimal:
    """The accounts of these types together, above zero on the side where they grow."""
    return sum((amounts.get(a.id, ZERO) * a.sign for a in accounts.values() if a.type in types), ZERO)


def net_income(accounts: dict[int, Account], amounts: dict[int, Decimal]) -> Decimal:
    return -sum((amounts.get(a.id, ZERO) for a in accounts.values() if a.is_income), ZERO)


# Statements

Compare = Literal["none", "previous", "year"]


def period_columns(first: date, last: date, by: Literal["total", "month", "quarter"], compare: Compare) -> list[Column]:
    """One column, one for each part of the period and a total, or one next to an earlier period."""
    if last < first:
        raise InputError("The last day can't be before the first.")
    columns = [Column(shown_period(first, last), first=first, last=last)]
    if by != "total":
        return [*_split(first, last, 1 if by == "month" else 3), replace(columns[0], label="Total")]
    if compare != "none":
        other = before(first, last) if compare == "previous" else (add_months(first, -12), add_months(last, -12))
        columns.append(Column(shown_period(*other), first=other[0], last=other[1]))
    return columns


def income_statement(
    db: Connection, first: date, last: date, by: Literal["total", "month", "quarter"] = "total", compare: Compare = "none"
) -> Report:
    columns = period_columns(first, last, by, compare)
    accounts = load_accounts(db)
    amounts = [balances(db, column.first, column.last) for column in columns]

    def group(title: str, type: str) -> tuple[list[Row], Numbers]:
        rows = _account_rows(accounts, amounts, (type,), 1)
        totals = [total_of(accounts, column, (type,)) for column in amounts]
        if not rows:
            return [], totals
        return [Row(title, kind="heading"), *rows, Row(f"Total {title.lower()}", totals, kind="total")], totals

    income, incomes = group("Income", "income")
    cost, costs = group("Cost of sales", "cost_of_sales")
    expense, expenses = group("Operating expenses", "expense")
    more, others = group("Other income", "other_income")
    less, spent = group("Other expenses", "other_expense")
    gross = [a - b for a, b in zip(incomes, costs, strict=True)]
    operating = [a - b for a, b in zip(gross, expenses, strict=True)]
    net = [a + b - c for a, b, c in zip(operating, others, spent, strict=True)]
    rows = [
        *income,
        *cost,
        Row("Gross profit", gross, kind="result"),
        *expense,
        Row("Operating income", operating, kind="result"),
        *more,
        *less,
        Row("Net income", net, kind="result"),
    ]
    report = Report("Income statement", shown_period(first, last), columns, rows)
    return with_change(report) if by == "total" and compare != "none" else report


def balance_sheet(db: Connection, day: date, compare: Compare = "none") -> Report:
    days = [day]
    if compare == "previous":
        days.append(day.replace(day=1) - timedelta(days=1))
    elif compare == "year":
        days.append(add_months(day, -12))
    accounts = load_accounts(db)
    month = load_settings(db)["fiscal_month"]
    amounts = [balances(db, None, column) for column in days]
    starts = [fiscal_start(column, month) for column in days]
    this_year = [net_income(accounts, balances(db, *span)) for span in zip(starts, days, strict=True)]
    # Income of earlier years is in retained earnings without an entry to move it there.
    earlier = [net_income(accounts, all) - year for all, year in zip(amounts, this_year, strict=True)]
    columns = [Column(shown(column), last=column) for column in days]

    def group(title: str, types: tuple[str, ...], depth: int = 1) -> tuple[list[Row], Numbers]:
        rows = _account_rows(accounts, amounts, types, depth + 1)
        totals = [total_of(accounts, column, types) for column in amounts]
        if not rows:
            return [], totals
        heading = Row(title, depth=depth, kind="heading")
        return [heading, *rows, Row(f"Total {title.lower()}", totals, depth, "total")], totals

    def add(*parts: Numbers) -> Numbers:
        return [sum(values, ZERO) for values in zip(*parts, strict=True)]

    current, currents = group("Current assets", ("bank", "receivable", "current_asset"))
    fixed, fixeds = group("Fixed assets", ("fixed_asset",))
    other, others = group("Other assets", ("other_asset",))
    owed, oweds = group("Current liabilities", ("payable", "credit_card", "current_liability"))
    long, longs = group("Long-term liabilities", ("long_term_liability",))
    retained = next(account for account in accounts.values() if account.role == "retained")
    put_in = _account_rows(accounts, amounts, ("equity",), 1, leave_out=retained.id)
    kept = add([-column.get(retained.id, ZERO) for column in amounts], earlier)
    equity = [
        *put_in,
        Row(retained.label, kept, 1),
        Row("Net income this fiscal year", this_year, 1, link="income"),
    ]
    assets = add(currents, fixeds, others)
    liabilities = add(oweds, longs)
    equities = add([total_of(accounts, column, ("equity",)) for column in amounts], earlier, this_year)
    both = add(liabilities, equities)
    rows = [
        Row("Assets", kind="heading"),
        *current,
        *fixed,
        *other,
        Row("Total assets", assets, kind="result"),
        Row("Liabilities", kind="heading"),
        *owed,
        *long,
        Row("Total liabilities", liabilities, kind="total"),
        Row("Equity", kind="heading"),
        *equity,
        Row("Total equity", equities, kind="total"),
        Row("Total liabilities and equity", both, kind="result"),
    ]
    warning = "" if assets == both else "Assets don't match liabilities and equity. Tell whoever looks after OrinWon."
    report = Report("Balance sheet", f"As of {shown(day)}", columns, rows, warning)
    return with_change(report) if compare != "none" else report


def trial_balance(db: Connection, day: date) -> Report:
    """Every account's balance. Income and expenses count from the start of the fiscal year."""
    accounts = load_accounts(db)
    start = fiscal_start(day, load_settings(db)["fiscal_month"])
    so_far, this_year = balances(db, None, day), balances(db, start, day)
    earlier = net_income(accounts, so_far) - net_income(accounts, this_year)
    rows, debits, credits = [], ZERO, ZERO
    for account in accounts.values():
        amount = (this_year if account.is_income else so_far).get(account.id, ZERO)
        if account.role == "retained":
            amount -= earlier
        if not amount:
            continue
        debits += max(amount, ZERO)
        credits += max(-amount, ZERO)
        sides: Numbers = [amount, None] if amount > 0 else [None, -amount]
        opens = None if account.role == "retained" else account.id
        rows.append(Row(account.label, sides, account=opens, first=start if account.is_income else None))
    rows.append(Row("Total", [debits, credits], kind="result"))
    columns = [Column("Debit", last=day), Column("Credit", last=day)]
    warning = "" if debits == credits else "Debits don't match credits. Tell whoever looks after OrinWon."
    return Report("Trial balance", f"As of {shown(day)}", columns, rows, warning)


BUCKETS = ["Not due yet", "1–30 days", "31–60 days", "61–90 days", "Over 90 days"]


def aging(db: Connection, day: date, kind: Literal["customer", "vendor"]) -> Report:
    """What each customer owes, or each vendor is owed, by how long it is overdue.

    Counting everything on the control account keeps the total equal to the balance sheet's.
    """
    rows = db.execute(
        """
        SELECT party.id, party.name, open.due, open.amount
        FROM ledger_parties AS party JOIN (
            SELECT party_id, due, total - coalesce((
                SELECT sum(amount) FROM ledger_applications
                JOIN ledger_transactions AS payment ON payment.id = payment_id
                WHERE document_id = document.id AND NOT payment.voided AND payment.day <= %(day)s
            ), 0) AS amount
            FROM ledger_transactions AS document
            WHERE kind = %(document)s AND NOT voided AND day <= %(day)s
            UNION ALL
            -- Journal entries aren't paid off, so they count from their own date.
            SELECT ledger_lines.party_id, day, amount * %(sign)s
            FROM ledger_lines
            JOIN ledger_transactions ON ledger_transactions.id = transaction_id
            JOIN ledger_accounts ON ledger_accounts.id = account_id
            WHERE ledger_transactions.kind = 'journal' AND NOT voided AND day <= %(day)s AND role = %(role)s
        ) AS open ON open.party_id = party.id
        WHERE open.amount <> 0
        ORDER BY lower(party.name)
        """,
        {
            "day": day,
            "document": "invoice" if kind == "customer" else "bill",
            "role": "receivable" if kind == "customer" else "payable",
            "sign": 1 if kind == "customer" else -1,
        },
    )
    found: dict[int, tuple[str, list[Decimal]]] = {}
    for row in rows:
        _, amounts = found.setdefault(row["id"], (row["name"], [ZERO] * len(BUCKETS)))
        late = (day - row["due"]).days
        amounts[0 if late <= 0 else min((late - 1) // 30 + 1, 4)] += row["amount"]
    lines = [
        Row(name, [*amounts, sum(amounts, ZERO)], party=party) for party, (name, amounts) in found.items() if any(amounts)
    ]
    totals: Numbers = [sum(column, ZERO) for column in zip(*(row.values for row in lines), strict=True)]
    lines.append(Row("Total", totals or [ZERO] * (len(BUCKETS) + 1), kind="result"))
    title = "Unpaid invoices by age" if kind == "customer" else "Unpaid bills by age"
    return Report(title, f"As of {shown(day)}", [Column(name) for name in [*BUCKETS, "Total"]], lines)


def register(db: Connection, account_id: int, first: date | None, last: date | None) -> dict:
    """An account's lines, with the balance after each."""
    account = load_accounts(db).get(account_id)
    if not account:
        raise InputError("Choose an account.")
    opening = ZERO
    if first:
        opening = balances(db, None, first - timedelta(days=1)).get(account_id, ZERO) * account.sign
    rows = db.execute(
        """
        SELECT ledger_transactions.id, ledger_transactions.kind, number, day, reference, ledger_parties.name AS party,
               coalesce(nullif(ledger_lines.memo, ''), ledger_transactions.memo) AS memo, amount,
               EXISTS (
                   SELECT FROM ledger_cleared JOIN ledger_reconciliations ON ledger_reconciliations.id = reconciliation_id
                   WHERE line_id = ledger_lines.id AND finished
               ) AS reconciled
        FROM ledger_lines
        JOIN ledger_transactions ON ledger_transactions.id = transaction_id
        LEFT JOIN ledger_parties ON ledger_parties.id = coalesce(ledger_lines.party_id, ledger_transactions.party_id)
        WHERE account_id = %(account)s AND NOT voided
          AND (%(first)s::date IS NULL OR day >= %(first)s) AND (%(last)s::date IS NULL OR day <= %(last)s)
        ORDER BY day, ledger_transactions.id, ledger_lines.id LIMIT %(most)s
        """,
        {"account": account_id, "first": first, "last": last, "most": MOST_LINES + 1},
    ).fetchall()
    if len(rows) > MOST_LINES:
        raise InputError(f"There are more than {MOST_LINES:,} lines. Choose a shorter period.")
    balance = opening
    lines = []
    for row in rows:
        amount = row.pop("amount")
        balance += amount * account.sign
        lines.append(
            row
            | {
                "label": label(row["kind"], row["number"]),
                "debit": max(amount, ZERO) or None,
                "credit": max(-amount, ZERO) or None,
                "balance": balance,
            }
        )
    return {
        "account": account.id,
        "name": account.label,
        "type": account.type_name,
        "opening": opening,
        "closing": balance,
        "lines": lines,
    }


def _split(first: date, last: date, months: int) -> list[Column]:
    """A column for each calendar month or quarter, cut off where the period starts and ends."""
    columns, start = [], first
    while start <= last:
        begins = start.replace(day=1, month=(start.month - 1) // months * months + 1)
        end = min(add_months(begins, months) - timedelta(days=1), last)
        name = f"{start:%b %Y}" if months == 1 else f"Q{(start.month - 1) // 3 + 1} {start.year}"
        columns.append(Column(name, first=start, last=end))
        start = end + timedelta(days=1)
        if len(columns) > MOST_COLUMNS:
            raise InputError(f"That is more than {MOST_COLUMNS} columns. Choose a shorter period.")
    return columns


def _account_rows(
    accounts: dict[int, Account],
    amounts: list[dict[int, Decimal]],
    types: tuple[str, ...],
    depth: int,
    leave_out: int | None = None,
) -> list[Row]:
    """Accounts in the order of their types. A type that an admin added is a group with a total."""
    rows: list[Row] = []
    shown = [account for account in accounts.values() if account.type in types and account.id != leave_out]
    shown.sort(key=lambda account: account.type_position)
    for _, group in groupby(shown, lambda account: account.type_id):
        members = list(group)
        kind = members[0]
        inside = depth if kind.type_standard else depth + 1
        lines = []
        for account in members:
            values: Numbers = [column.get(account.id, ZERO) * account.sign for column in amounts]
            if any(values):
                lines.append(Row(account.label, values, inside, account=account.id))
        if lines and not kind.type_standard:
            totals: Numbers = [sum(column, ZERO) for column in zip(*(line.values for line in lines), strict=True)]
            lines = [
                Row(kind.type_name, depth=depth, kind="heading"),
                *lines,
                Row(f"Total {kind.type_name}", totals, depth, "total"),
            ]
        rows += lines
    return rows


def with_change(report: Report) -> Report:
    """Add how much the first of two columns differs from the second."""

    def change(values: Numbers) -> Numbers:
        if not values:
            return []
        now, then = values
        return [now, then, now - then, (now - then) / abs(then) if then else None]

    columns = [*report.columns, Column("Change"), Column("Change %", "percent")]
    return replace(report, columns=columns, rows=[replace(row, values=change(row.values)) for row in report.rows])


REPORTS: dict[str, Callable[..., Report]] = {
    "income": income_statement,
    "balance": balance_sheet,
    "trial": trial_balance,
    "receivable": lambda db, day: aging(db, day, "customer"),
    "payable": lambda db, day: aging(db, day, "vendor"),
}
