"""Reads transactions for the lists, the search, one transaction's page and the home page."""

import re
from datetime import date, timedelta
from decimal import Decimal

from psycopg import Connection

from . import reports
from .books import KINDS, PAID_BY, PAYS, ZERO, label, lines_of, load_settings, reconciled_in
from .chart import load_accounts

PAGE = 50

# Every transaction with who it is with, what is still to pay, and where it stands.
TRANSACTIONS = """
    SELECT entry.*, party.name AS party,
        CASE WHEN voided OR entry.kind NOT IN ('invoice', 'bill') THEN 0 ELSE total - paid END AS open,
        CASE
            WHEN voided THEN 'voided'
            WHEN entry.kind NOT IN ('invoice', 'bill') THEN 'posted'
            WHEN paid >= total THEN 'paid'
            WHEN due < %(today)s THEN 'overdue'
            WHEN paid > 0 THEN 'partial'
            ELSE 'open'
        END AS status
    FROM ledger_transactions AS entry
    LEFT JOIN ledger_parties AS party ON party.id = entry.party_id
    CROSS JOIN LATERAL (
        SELECT coalesce(sum(amount), 0) AS paid FROM ledger_applications
        JOIN ledger_transactions AS payment ON payment.id = payment_id AND NOT payment.voided
        WHERE document_id = entry.id
    ) AS payments
"""


def shown(row: dict) -> dict:
    names = ("id", "kind", "day", "due", "party_id", "party", "reference", "memo", "total", "open", "status")
    return {name: row[name] for name in names} | {"label": label(row["kind"], row["number"])}


def transactions(
    db: Connection,
    kinds: list[str] | None = None,
    status: str | None = None,
    party: int | None = None,
    text: str = "",
    first: date | None = None,
    last: date | None = None,
    page: int = 1,
    size: int | None = PAGE,
) -> dict:
    """One page of a list, newest first, with the count and sums of the whole list."""
    kind_of_number, number = _read_label(text)
    values = {
        "today": date.today(),
        "kinds": kinds,
        # "Unpaid" is everything that still has something to pay.
        "statuses": ["open", "partial", "overdue"] if status == "unpaid" else [status] if status else None,
        "party": party,
        "text": f"%{_escaped(text)}%" if text.strip() else None,
        "label_kind": kind_of_number,
        "number": number,
        "first": first,
        "last": last,
        "size": size,
        "skip": (page - 1) * (size or 0),
    }
    where = """
        (%(kinds)s::text[] IS NULL OR kind = ANY(%(kinds)s))
        AND (%(statuses)s::text[] IS NULL OR status = ANY(%(statuses)s))
        -- A journal entry has names on its lines instead.
        AND (%(party)s::integer IS NULL OR party_id = %(party)s OR EXISTS (
            SELECT FROM ledger_lines WHERE transaction_id = found.id AND ledger_lines.party_id = %(party)s
        ))
        AND (%(first)s::date IS NULL OR day >= %(first)s)
        AND (%(last)s::date IS NULL OR day <= %(last)s)
        AND (
            %(text)s::text IS NULL OR party ILIKE %(text)s OR reference ILIKE %(text)s OR memo ILIKE %(text)s
            OR (number = %(number)s::integer AND (%(label_kind)s::text IS NULL OR kind = %(label_kind)s))
        )
    """
    found = f"FROM ({TRANSACTIONS}) AS found WHERE {where}"
    totals = db.execute(
        f"""
        SELECT count(*) AS count, coalesce(sum(total) FILTER (WHERE status <> 'voided'), 0) AS total,
               coalesce(sum(open), 0) AS open {found}
        """,
        values,
    ).fetchone()
    rows = db.execute(f"SELECT * {found} ORDER BY day DESC, id DESC LIMIT %(size)s OFFSET %(skip)s", values)
    return totals | {"rows": [shown(row) for row in rows], "page_size": size}


def _escaped(text: str) -> str:
    return re.sub(r"([\\%_])", r"\\\1", text.strip())


def _read_label(text: str) -> tuple[str | None, int | None]:
    """INV1003, inv: 1003 and 1003 all find a number."""
    match = re.fullmatch(r"([a-z]*)[\s:#-]*(\d{1,9})", text.strip().lower())
    if not match:
        return None, None
    kinds = [key for key, kind in KINDS.items() if kind.prefix.lower() == match[1]]
    return (kinds[0], int(match[2])) if kinds else (None, None if match[1] else int(match[2]))


def search(db: Connection, text: str, kinds: list[str], party_kinds: list[str], sees_accounts: bool) -> list[dict]:
    """A few of everything that matches, for the search box."""
    if not text.strip():
        return []
    like = {"like": f"%{_escaped(text)}%", "kinds": party_kinds}
    found = [
        {"type": "transaction", "id": row["id"], "name": row["label"], "detail": _detail(row), "total": row["total"]}
        for row in transactions(db, kinds, text=text, size=8)["rows"]
    ]
    people = db.execute(
        "SELECT id, name, kind FROM ledger_parties WHERE kind = ANY(%(kinds)s) AND (name ILIKE %(like)s OR email ILIKE %(like)s) ORDER BY name LIMIT 5",
        like,
    )
    found = [
        {"type": "party", "id": row["id"], "name": row["name"], "detail": row["kind"].capitalize(), "total": None}
        for row in people
    ] + found
    if not sees_accounts:
        return found
    accounts = db.execute(
        """
        SELECT id, number, name FROM ledger_accounts
        WHERE number || ' ' || name ILIKE %(like)s ORDER BY number LIMIT 5
        """,
        like,
    )
    return found + [
        {"type": "account", "id": row["id"], "name": f"{row['number']} {row['name']}", "detail": "Account", "total": None}
        for row in accounts
    ]


def _detail(row: dict) -> str:
    return " · ".join(part for part in (KINDS[row["kind"]].name, row["party"], reports.shown(row["day"])) if part)


def transaction(db: Connection, id: int, names: dict[int, str]) -> dict | None:
    """Everything on one transaction's page."""
    row = db.execute(
        f"SELECT * FROM ({TRANSACTIONS}) AS found WHERE id = %(id)s", {"id": id, "today": date.today()}
    ).fetchone()
    if not row:
        return None
    accounts = load_accounts(db)
    lines = lines_of(db, id)
    people = {found["id"]: found["name"] for found in db.execute("SELECT id, name FROM ledger_parties")}
    details = [
        {
            "part": line["part"],
            "account": line["account_id"],
            "name": accounts[line["account_id"]].label,
            "party": line["party_id"],
            "party_name": people.get(line["party_id"]),
            "memo": line["memo"],
            "debit": max(line["amount"], ZERO) or None,
            "credit": max(-line["amount"], ZERO) or None,
            # As typed: a bill's lines are debits and an invoice's are credits, and both are above zero.
            "amount": -line["amount"] * (KINDS[row["kind"]].side if row["kind"] in PAID_BY else 1),
            "quantity": line["quantity"],
            "rate": line["rate"],
        }
        for line in lines
    ]
    # From a payment to what it paid, or the other way around.
    mine, theirs = ("payment_id", "document_id") if row["kind"] in PAYS else ("document_id", "payment_id")
    related = db.execute(
        f"""
        SELECT other.id, other.kind, number, day, total, voided, amount FROM ledger_applications
        JOIN ledger_transactions AS other ON other.id = {theirs} WHERE {mine} = %s ORDER BY day, other.id
        """,
        (id,),
    )
    notes = db.execute("SELECT at, user_id, action, changes FROM ledger_notes WHERE transaction_id = %s ORDER BY id", (id,))
    settings = load_settings(db)
    closed = settings["closed_through"]
    return shown(row) | {
        "version": row["version"],
        # The tool that posted it, such as payroll. It can only be changed there.
        "source": row["source"],
        "tax_rate": row["tax_rate"],
        "party_details": db.execute(
            "SELECT name, email, phone, address FROM ledger_parties WHERE id = %s", (row["party_id"],)
        ).fetchone(),
        "company": settings["company"],
        "lines": details,
        "related": [
            other | {"label": label(other["kind"], other["number"]), "kind_name": KINDS[other["kind"]].name}
            for other in related
        ],
        "notes": [
            {
                "at": note["at"],
                "who": names.get(note["user_id"], "Someone who has left"),
                "action": note["action"],
                "changes": note["changes"],
            }
            for note in notes
        ],
        "locked": bool(closed and row["day"] <= closed),
        "reconciled": reconciled_in(db, id),
    }


def home(db: Connection, first: date, last: date, kinds: list[str]) -> dict:
    today = date.today()
    accounts = load_accounts(db)
    now = reports.balances(db, None, today)
    earlier = reports.before(first, last)
    if first <= today < last:
        # Compare the days so far with as many days of the period before.
        earlier = (earlier[0], min(earlier[1], earlier[0] + (today - first)))
    this, then = reports.balances(db, first, last), reports.balances(db, *earlier)

    def income(amounts: dict[int, Decimal]) -> Decimal:
        return reports.total_of(accounts, amounts, ("income", "other_income"))

    def costs(amounts: dict[int, Decimal]) -> Decimal:
        return reports.total_of(accounts, amounts, ("cost_of_sales", "expense", "other_expense"))

    spending = [account for account in accounts.values() if account.type in ("cost_of_sales", "expense", "other_expense")]
    largest = sorted(spending, key=lambda account: this.get(account.id, ZERO), reverse=True)[:6]
    month = today.replace(day=1)
    trend = [reports.add_months(month, -back) for back in range(11, -1, -1)]
    monthly = {
        (row["month"], row["id"]): row["amount"]
        for row in db.execute(
            """
            SELECT date_trunc('month', day)::date AS month, account_id AS id, sum(amount) AS amount
            FROM ledger_lines JOIN ledger_transactions ON ledger_transactions.id = transaction_id
            WHERE NOT voided AND day >= %s AND day < %s GROUP BY 1, 2
            """,
            (trend[0], reports.add_months(month, 1)),
        )
    }
    by_month = [{id: amount for (start, id), amount in monthly.items() if start == day} for day in trend]
    settings = load_settings(db)
    return {
        "compared_with": reports.shown_period(*earlier),
        "kpis": [
            {"key": "income", "name": "Income", "good": 1, "value": income(this), "before": income(then)},
            {"key": "costs", "name": "Costs and expenses", "good": -1, "value": costs(this), "before": costs(then)},
            {
                "key": "net",
                "name": "Net income",
                "good": 1,
                "value": reports.net_income(accounts, this),
                "before": reports.net_income(accounts, then),
            },
        ],
        "cash": reports.total_of(accounts, now, ("bank",)),
        "receivable": reports.total_of(accounts, now, ("receivable",)),
        "payable": reports.total_of(accounts, now, ("payable",)),
        "reminders": _reminders(db, settings, today),
        "banks": [
            {"id": account.id, "name": account.label, "balance": now.get(account.id, ZERO) * account.sign}
            for account in accounts.values()
            if account.type in ("bank", "credit_card") and (account.active or now.get(account.id))
        ],
        "largest": [
            {"id": account.id, "name": account.name, "amount": this[account.id]}
            for account in largest
            if this.get(account.id, ZERO) > 0
        ],
        "trend": {
            "months": trend,
            "income": [income(amounts) for amounts in by_month],
            "costs": [costs(amounts) for amounts in by_month],
        },
        "recent": [
            shown(row)
            for row in db.execute(
                f"SELECT * FROM ({TRANSACTIONS}) AS found WHERE kind = ANY(%(kinds)s) ORDER BY id DESC LIMIT 8",
                {"today": today, "kinds": kinds},
            )
        ],
    }


def _reminders(db: Connection, settings: dict, today: date) -> list[dict]:
    soon = today + timedelta(days=7)
    row = db.execute(
        f"""
        SELECT
            count(*) FILTER (WHERE kind = 'invoice' AND due < %(today)s) AS late_invoices,
            sum(open) FILTER (WHERE kind = 'invoice' AND due < %(today)s) AS late_invoices_total,
            count(*) FILTER (WHERE kind = 'bill' AND due < %(today)s) AS late_bills,
            sum(open) FILTER (WHERE kind = 'bill' AND due < %(today)s) AS late_bills_total,
            count(*) FILTER (WHERE kind = 'bill' AND due BETWEEN %(today)s AND %(soon)s) AS bills,
            sum(open) FILTER (WHERE kind = 'bill' AND due BETWEEN %(today)s AND %(soon)s) AS bills_total
        FROM ({TRANSACTIONS}) AS found WHERE open > 0
        """,
        {"today": today, "soon": soon},
    ).fetchone()
    reminders = [
        {"key": key, "count": row[key], "total": row[f"{key}_total"]}
        for key in ("late_invoices", "late_bills", "bills")
        if row[key]
    ]
    # Last month is over, so its numbers can be checked and closed.
    last_month = today.replace(day=1) - timedelta(days=1)
    closed = settings["closed_through"]
    used = db.execute("SELECT 1 FROM ledger_transactions WHERE day <= %s LIMIT 1", (last_month,)).fetchone()
    if used and (not closed or closed < last_month):
        reminders.append({"key": "close", "month": f"{last_month:%B %Y}", "count": None, "total": None})
    return reminders
