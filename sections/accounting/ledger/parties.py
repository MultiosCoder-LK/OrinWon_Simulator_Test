"""Customers and vendors."""

from psycopg import Connection
from psycopg.errors import UniqueViolation

from orinwon.pages import InputError


def find(db: Connection, id: int | None, kind: str | None = None) -> dict:
    row = db.execute("SELECT * FROM ledger_parties WHERE id = %s", (id,)).fetchone()
    if not row or (kind and row["kind"] != kind):
        raise InputError(f"Choose a {kind or 'customer or vendor'}.")
    return row


def load(db: Connection, kind: str | None = None) -> list[dict]:
    """Everyone, with what they owe or are owed right now."""
    return db.execute(
        """
        SELECT ledger_parties.*, coalesce(balance, 0) * CASE kind WHEN 'vendor' THEN -1 ELSE 1 END AS balance
        FROM ledger_parties LEFT JOIN (
            SELECT ledger_lines.party_id, sum(amount) AS balance
            FROM ledger_lines
            JOIN ledger_transactions ON ledger_transactions.id = transaction_id AND NOT voided
            JOIN ledger_accounts ON ledger_accounts.id = account_id AND type IN ('receivable', 'payable')
            GROUP BY ledger_lines.party_id
        ) AS owed ON owed.party_id = ledger_parties.id
        WHERE %(kind)s::text IS NULL OR kind = %(kind)s
        ORDER BY lower(name)
        """,
        {"kind": kind},
    ).fetchall()


def save(
    db: Connection,
    id: int | None,
    kind: str,
    name: str,
    email: str = "",
    phone: str = "",
    address: str = "",
    terms_days: int = 30,
    active: bool = True,
    example: bool = False,
) -> int:
    name = " ".join(name.split())
    if not name or len(name) > 100:
        raise InputError("Give a name of up to 100 characters.")
    if id:
        find(db, id, kind)
    details = (name, email.strip(), phone.strip(), address.strip(), terms_days, active)
    try:
        with db.transaction():
            if id:
                db.execute(
                    """
                    UPDATE ledger_parties
                    SET name = %s, email = %s, phone = %s, address = %s, terms_days = %s, active = %s WHERE id = %s
                    """,
                    (*details, id),
                )
                return id
            return db.execute(
                """
                INSERT INTO ledger_parties (name, email, phone, address, terms_days, active, kind, example)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id
                """,
                (*details, kind, example),
            ).fetchone()["id"]
    except UniqueViolation:
        raise InputError(f"There's already a {kind} named {name}.") from None


def delete(db: Connection, id: int) -> None:
    party = find(db, id)
    used = db.execute(
        """
        SELECT EXISTS (SELECT FROM ledger_transactions WHERE party_id = %(id)s)
            OR EXISTS (SELECT FROM ledger_lines WHERE party_id = %(id)s)
            OR EXISTS (SELECT FROM ledger_1099s WHERE party_id = %(id)s) AS used
        """,
        {"id": id},
    ).fetchone()["used"]
    if used:
        raise InputError(f"{party['name']} has transactions or 1099s, so they can't be deleted. Make them inactive instead.")
    db.execute("DELETE FROM ledger_parties WHERE id = %s", (id,))
