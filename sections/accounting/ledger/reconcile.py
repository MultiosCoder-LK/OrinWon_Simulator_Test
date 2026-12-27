"""Compares an account with an outside record, such as a bank statement.

What is on both sides is matched. What is left fell off: it is in the ledger and
not on the statement, or the other way around. Amounts here are above zero when
they make the account's balance grow, as on a statement.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from psycopg import Connection

from orinwon.pages import InputError, money

from . import books, reports
from .books import CENT, ZERO, Header, Line, label
from .chart import Account, load_accounts

# A bank can show something some days after it was entered, and seldom before.
DAYS_AFTER = 10
DAYS_BEFORE = 3
MOST_LINES = 5000


@dataclass(frozen=True)
class Item:
    id: int
    day: date
    amount: Decimal


@dataclass(frozen=True)
class StatementLine:
    day: date
    description: str
    amount: Decimal


def match(statement: Iterable[Item], ledger: Iterable[Item]) -> list[tuple[int, int]]:
    """Pairs of the same amount on days close to each other, the closest first. Each item is used once."""
    by_amount: dict[Decimal, list[Item]] = {}
    for item in ledger:
        by_amount.setdefault(item.amount, []).append(item)
    near = []
    for line in statement:
        for item in by_amount.get(line.amount, []):
            later = (line.day - item.day).days
            if -DAYS_BEFORE <= later <= DAYS_AFTER:
                near.append((abs(later), line.day, line.id, item.id))
    pairs, used_lines, used_items = [], set(), set()
    for _, _, line, item in sorted(near):
        if line not in used_lines and item not in used_items:
            pairs.append((line, item))
            used_lines.add(line)
            used_items.add(item)
    return pairs


# Reading


def find(db: Connection, id: int) -> dict:
    row = db.execute("SELECT * FROM ledger_reconciliations WHERE id = %s", (id,)).fetchone()
    if not row:
        raise InputError("That reconciliation doesn't exist any more.")
    return row


def _of_account(db: Connection, account: int) -> list[dict]:
    return db.execute(
        "SELECT * FROM ledger_reconciliations WHERE account_id = %s ORDER BY last", (account,)
    ).fetchall()


def _account(db: Connection, id: int) -> Account:
    account = load_accounts(db).get(id)
    if not account:
        raise InputError("Choose an account.")
    return account


def _balance(db: Connection, account: Account, last: date) -> Decimal:
    return reports.balances(db, None, last).get(account.id, ZERO) * account.sign


def _open_lines(db: Connection, account: Account, first: date, last: date) -> list[dict]:
    """Ledger lines through a day that no reconciliation through that day has cleared."""
    rows = db.execute(
        """
        SELECT ledger_lines.id, ledger_transactions.id AS transaction_id, ledger_transactions.kind, number, day,
               reference, ledger_parties.name AS party, amount,
               coalesce(nullif(ledger_lines.memo, ''), ledger_transactions.memo) AS memo
        FROM ledger_lines
        JOIN ledger_transactions ON ledger_transactions.id = transaction_id
        LEFT JOIN ledger_parties ON ledger_parties.id = coalesce(ledger_lines.party_id, ledger_transactions.party_id)
        WHERE account_id = %(account)s AND NOT voided AND amount <> 0 AND day BETWEEN %(first)s AND %(last)s
          AND NOT EXISTS (
              SELECT FROM ledger_cleared
              JOIN ledger_reconciliations ON ledger_reconciliations.id = reconciliation_id
              WHERE line_id = ledger_lines.id AND ledger_reconciliations.last <= %(last)s
          )
        ORDER BY day, ledger_lines.id
        """,
        {"account": account.id, "first": first, "last": last},
    )
    return [_shown_line(row, account) for row in rows]


def _shown_line(row: dict, account: Account) -> dict:
    return row | {"amount": row["amount"] * account.sign, "label": label(row["kind"], row["number"])}


def overview(db: Connection) -> list[dict]:
    """Every account with something in it, and how far it is reconciled."""
    accounts = load_accounts(db)
    balances = reports.balances(db, None, None)
    done: dict[int, dict] = {}
    under_way: dict[int, dict] = {}
    for row in db.execute("SELECT * FROM ledger_reconciliations ORDER BY last"):
        (done if row["finished"] else under_way)[row["account_id"]] = row
    shown = [account for account in accounts.values() if {account.id} & (balances.keys() | done.keys() | under_way.keys())]
    # Banks and cards have statements, so they come first.
    shown.sort(key=lambda account: account.type not in ("bank", "credit_card"))
    return [
        {
            "account": account.id,
            "name": account.label,
            "balance": balances.get(account.id, ZERO) * account.sign,
            "through": done[account.id]["last"] if account.id in done else None,
            "in_progress": under_way[account.id]["id"] if account.id in under_way else None,
        }
        for account in shown
    ]


def history(db: Connection, account_id: int) -> dict:
    """An account's reconciliations, and where the next one starts."""
    account = _account(db, account_id)
    rows = _of_account(db, account_id)
    finished = [row for row in rows if row["finished"]]
    return {
        "account": account.id,
        "name": account.label,
        # Only the first one can choose its first day. Every later one goes on where the last one ended.
        "next_first": finished[-1]["last"] + timedelta(days=1) if finished else None,
        "opening": finished[-1]["closing"] if finished else None,
        "in_progress": next((row["id"] for row in rows if not row["finished"]), None),
        "past": [
            {key: row[key] for key in ("id", "first", "last", "closing", "finished", "finished_at")}
            for row in reversed(rows)
        ],
    }


def opening_before(db: Connection, account_id: int, first: date) -> Decimal:
    return _balance(db, _account(db, account_id), first - timedelta(days=1))


def details(db: Connection, id: int, names: dict[int, str] | None = None) -> dict:
    row = find(db, id)
    account = load_accounts(db)[row["account_id"]]
    all_rows = _of_account(db, account.id)
    start = all_rows[0]
    before_start = _balance(db, account, start["first"] - timedelta(days=1))
    opening = row["opening"]
    drift = before_start - start["opening"]
    if not start["finished"]:
        # Nothing depends on this balance yet, so it follows the ledger.
        drift = ZERO
        if row["id"] == start["id"]:
            opening = before_start
    ledger = _open_lines(db, account, start["first"], row["last"])
    statement = db.execute(
        "SELECT id, day, description, amount FROM ledger_statement_lines WHERE reconciliation_id = %s ORDER BY day, id",
        (id,),
    ).fetchall()
    cleared = db.execute(
        """
        SELECT ledger_lines.id, statement_line_id, ledger_transactions.id AS transaction_id, ledger_transactions.kind,
               number, day, reference, ledger_parties.name AS party, amount,
               coalesce(nullif(ledger_lines.memo, ''), ledger_transactions.memo) AS memo
        FROM ledger_cleared
        JOIN ledger_lines ON ledger_lines.id = line_id
        JOIN ledger_transactions ON ledger_transactions.id = transaction_id
        LEFT JOIN ledger_parties ON ledger_parties.id = coalesce(ledger_lines.party_id, ledger_transactions.party_id)
        WHERE reconciliation_id = %s ORDER BY day, ledger_lines.id
        """,
        (id,),
    ).fetchall()
    cleared = [_shown_line(line, account) for line in cleared]
    groups: dict[int, list[dict]] = {}
    for line in cleared:
        if line["statement_line_id"]:
            groups.setdefault(line["statement_line_id"], []).append(line)
    matched = [{"statement": line, "lines": groups[line["id"]]} for line in statement if line["id"] in groups]
    matched += [{"statement": None, "lines": [line]} for line in cleared if not line["statement_line_id"]]
    missing = [line for line in statement if line["id"] not in groups]

    in_ledger = sum((line["amount"] for line in ledger), ZERO)
    on_statement = sum((line["amount"] for line in missing), ZERO)
    balance = _balance(db, account, row["last"])
    expected = balance - in_ledger + on_statement
    # What is matched has to bring the opening balance to the statement's closing one.
    difference = row["closing"] - opening - sum((line["amount"] for line in cleared), ZERO)
    return {
        "id": id,
        "account": account.id,
        "name": account.label,
        "first": row["first"],
        "last": row["last"],
        "opening": opening,
        "closing": row["closing"],
        "finished": row["finished"],
        "finished_at": row["finished_at"],
        "finished_by": (names or {}).get(row["finished_by"], "someone who has left") if row["finished"] else None,
        "is_latest": row["id"] == all_rows[-1]["id"],
        "has_statement": bool(statement),
        "balance": balance,
        "only_in_ledger": ledger,
        "only_in_ledger_total": in_ledger,
        "only_on_statement": missing,
        "only_on_statement_total": on_statement,
        "matched": matched,
        "expected": expected,
        "unexplained": row["closing"] - expected,
        "difference": difference,
        # How much the ledger before the very first reconciliation changed after it was finished.
        "drift": drift,
        "drift_before": start["first"],
        "can_finish": not row["finished"] and not difference and not missing,
    }


# Changing


def _in_progress(db: Connection, id: int) -> dict:
    row = find(db, id)
    if row["finished"]:
        raise InputError("This reconciliation is finished. Reopen it to change it.")
    return row


def start(
    db: Connection, account_id: int, first: date, last: date, closing: Decimal, lines: list[StatementLine]
) -> int:
    account = _account(db, account_id)
    so_far = _of_account(db, account_id)
    if any(not row["finished"] for row in so_far):
        raise InputError(f"There's already a reconciliation of {account.name} in progress.")
    opening = None
    if so_far:
        first, opening = so_far[-1]["last"] + timedelta(days=1), so_far[-1]["closing"]
    if not (2000 <= first.year <= 2100 and 2000 <= last.year <= 2100):
        raise InputError("Choose dates from 2000 to 2100.")
    if last < first:
        raise InputError(f"The statement has to end on or after {reports.shown(first)}.")
    if opening is None:
        opening = opening_before(db, account_id, first)
    outside = sum(not first <= line.day <= last for line in lines)
    if outside:
        raise InputError(f"{outside} of the statement's lines are outside its dates.")
    if any(not line.amount or line.amount != line.amount.quantize(CENT) for line in lines):
        raise InputError("Every line of the statement needs an amount with at most 2 decimals.")
    id = db.execute(
        """
        INSERT INTO ledger_reconciliations (account_id, first, last, opening, closing)
        VALUES (%s, %s, %s, %s, %s) RETURNING id
        """,
        (account_id, first, last, opening, closing),
    ).fetchone()["id"]
    with db.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO ledger_statement_lines (reconciliation_id, day, description, amount) VALUES (%s, %s, %s, %s)",
            [(id, line.day, line.description, line.amount) for line in lines],
        )
    match_all(db, id)
    return id


def set_closing(db: Connection, id: int, closing: Decimal) -> None:
    _in_progress(db, id)
    db.execute("UPDATE ledger_reconciliations SET closing = %s WHERE id = %s", (closing, id))


def match_all(db: Connection, id: int) -> int:
    """Match what is certain enough to match without asking. Returns how many."""
    _in_progress(db, id)
    now = details(db, id)
    pairs = match(
        [Item(line["id"], line["day"], line["amount"]) for line in now["only_on_statement"]],
        [Item(line["id"], line["day"], line["amount"]) for line in now["only_in_ledger"]],
    )
    _clear(db, id, pairs)
    return len(pairs)


def match_lines(db: Connection, id: int, statement_line: int | None, lines: list[int]) -> None:
    """Match ledger lines with one line of the statement, or tick them off when there is no file."""
    _in_progress(db, id)
    now = details(db, id)
    left = {line["id"]: line["amount"] for line in now["only_in_ledger"]}
    if not lines or not set(lines) <= left.keys():
        raise InputError("Choose lines of your ledger that aren't matched yet.")
    if statement_line is None:
        if now["has_statement"]:
            raise InputError("Choose the line of the statement that these belong to.")
    else:
        missing = {line["id"]: line["amount"] for line in now["only_on_statement"]}
        if statement_line not in missing:
            raise InputError("Choose a line of the statement that isn't matched yet.")
        difference = missing[statement_line] - sum(left[line] for line in set(lines))
        if difference:
            raise InputError(f"The two sides differ by {money(abs(difference))}, so they can't be matched.")
    _clear(db, id, [(statement_line, line) for line in set(lines)])


def unmatch(db: Connection, id: int, line: int) -> None:
    """Undo a match, with everything that belongs to the same line of the statement."""
    _in_progress(db, id)
    db.execute(
        """
        DELETE FROM ledger_cleared WHERE reconciliation_id = %(id)s AND (line_id = %(line)s OR statement_line_id = (
            SELECT statement_line_id FROM ledger_cleared WHERE line_id = %(line)s AND reconciliation_id = %(id)s
        ))
        """,
        {"id": id, "line": line},
    )


def add_to_ledger(
    db: Connection, user_id: int, id: int, statement_line: int, account: int, party: int | None, memo: str
) -> int:
    """Post what only the statement has, such as a bank fee, and match it."""
    row = _in_progress(db, id)
    now = details(db, id)
    found = next((line for line in now["only_on_statement"] if line["id"] == statement_line), None)
    if not found:
        raise InputError("Choose a line of the statement that isn't matched yet.")
    if account == row["account_id"]:
        raise InputError("Choose the other account, the one this was for.")
    amount = found["amount"] * _account(db, row["account_id"]).sign
    # In books that hold nothing but the example, this is part of it and goes when the example goes.
    real = db.execute("SELECT 1 FROM ledger_transactions WHERE NOT example LIMIT 1").fetchone()
    transaction = books.save(
        db,
        user_id,
        Header("journal", found["day"], memo=memo or found["description"][:200]),
        [Line(row["account_id"], amount, party=party), Line(account, -amount, party=party)],
        example=not real,
    )
    line = next(line for line in books.lines_of(db, transaction) if line["account_id"] == row["account_id"])
    _clear(db, id, [(statement_line, line["id"])])
    return transaction


def finish(db: Connection, user_id: int, id: int) -> None:
    _in_progress(db, id)
    now = details(db, id)
    if now["only_on_statement"]:
        raise InputError("Some lines of the statement aren't in your ledger yet. Match them or add them first.")
    if now["difference"]:
        raise InputError(f"There is still a difference of {money(abs(now['difference']))}.")
    db.execute(
        """
        UPDATE ledger_reconciliations
        SET finished = true, finished_at = now(), finished_by = %s, opening = %s WHERE id = %s
        """,
        (user_id, now["opening"], id),
    )


def reopen(db: Connection, id: int) -> None:
    row = find(db, id)
    if not row["finished"]:
        return
    if _of_account(db, row["account_id"])[-1]["id"] != id:
        raise InputError("Only an account's latest reconciliation can be reopened. Reopen or delete the later one first.")
    db.execute(
        "UPDATE ledger_reconciliations SET finished = false, finished_at = NULL, finished_by = NULL WHERE id = %s", (id,)
    )


def delete(db: Connection, id: int) -> None:
    _in_progress(db, id)
    db.execute("DELETE FROM ledger_reconciliations WHERE id = %s", (id,))


def _clear(db: Connection, id: int, pairs: Iterable[tuple[int | None, int]]) -> None:
    with db.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO ledger_cleared (reconciliation_id, statement_line_id, line_id) VALUES (%s, %s, %s)",
            [(id, statement_line, line) for statement_line, line in pairs],
        )


# Statements


def turned(db: Connection, account_id: int, lines: list[StatementLine]) -> bool:
    """Whether a statement counts the other way around, as some card statements do.

    It does when more of its amounts are in the ledger with the opposite sign.
    """
    account = _account(db, account_id)
    if not lines:
        return False
    days = [line.day for line in lines]
    margin = timedelta(days=DAYS_AFTER)
    known = {line["amount"] for line in _open_lines(db, account, min(days) - margin, max(days))}
    same = sum(line.amount in known for line in lines)
    return sum(-line.amount in known for line in lines) > same


def made_up(db: Connection, account_id: int, first: date, last: date) -> tuple[list[StatementLine], Decimal]:
    """A statement to try with: the ledger's lines with the usual kinds of differences."""
    account = _account(db, account_id)
    lines = _open_lines(db, account, first, last)
    if len(lines) < 4:
        raise InputError("There are too few transactions in these dates to make up a statement. Choose another period.")
    # The last two haven't reached the bank yet, and one was typed with two digits swapped.
    swapped = next((line for line in lines[:-2] if line["kind"] == "journal"), lines[0])
    statement = [
        StatementLine(
            min(line["day"] + timedelta(days=index % 3), last),
            " ".join(part for part in (line["party"], line["memo"]) if part),
            line["amount"] - 36 if line is swapped else line["amount"],
        )
        for index, line in enumerate(lines[:-2])
    ]
    statement = [line for line in statement if line.amount]
    statement += [StatementLine(last, "Monthly account fee", Decimal("-35.00")), StatementLine(last, "Interest", Decimal("12.40"))]
    opening = opening_before(db, account_id, first)
    past = [row for row in _of_account(db, account_id) if row["finished"]]
    if past:
        opening = past[-1]["closing"]
    return sorted(statement, key=lambda line: line.day), opening + sum((line.amount for line in statement), ZERO)
