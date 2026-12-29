"""Writes transactions. Everything that ends up in the ledger goes through `save`, `pay` or `void`.

A line's amount is above zero for a debit and below zero for a credit, and the
lines of a transaction add up to zero.
"""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from psycopg import Connection
from psycopg.types.json import Jsonb

from orinwon.pages import InputError, money

from . import parties
from .chart import CONTROL, Account, by_role, load_accounts

ZERO = Decimal(0)
CENT = Decimal("0.01")
LARGEST = Decimal("99999999999")
FIRST_NUMBER = 1001


@dataclass(frozen=True)
class Kind:
    name: str
    prefix: str
    party: str | None = None  # Who it is with.
    # The account the system posts the other side to, and 1 when it is debited there.
    control: str | None = None
    side: int = 1


KINDS = {
    "journal": Kind("Journal entry", "JE"),
    "invoice": Kind("Invoice", "INV", "customer", "receivable", 1),
    "payment": Kind("Customer payment", "PMT", "customer", "receivable", -1),
    "bill": Kind("Bill", "BILL", "vendor", "payable", -1),
    "bill_payment": Kind("Bill payment", "PAY", "vendor", "payable", 1),
}
PAID_BY = {"invoice": "payment", "bill": "bill_payment"}
# Entries that other tools post, and where to change them.
SOURCES = {
    "": "This entry isn't from that tool.",
    "time": "Timekeeping posted this entry. Undo the export there to change it.",
    "payroll": "Payroll posted this entry. Void the pay run there to change it.",
    "travel": "Travel & Expense posted this when the report was approved. Undo the approval there to change it.",
}
PAYS = {payment: document for document, payment in PAID_BY.items()}


@dataclass(frozen=True)
class Line:
    account: int
    amount: Decimal
    memo: str = ""
    party: int | None = None
    quantity: Decimal | None = None
    rate: Decimal | None = None
    part: str = "line"


@dataclass(frozen=True)
class Header:
    kind: str
    day: date
    party: int | None = None
    due: date | None = None
    reference: str = ""
    memo: str = ""
    tax_rate: Decimal = ZERO


def label(kind: str, number: int) -> str:
    return f"{KINDS[kind].prefix}{number}"


def cents(value: Decimal) -> Decimal:
    return value.quantize(CENT, ROUND_HALF_UP)


def read_amount(typed: str, what: str, places: int = 2) -> Decimal:
    """What someone typed, exactly. Blank is zero."""
    text = typed.replace(",", "").replace("$", "").replace("−", "-").strip()
    if text.startswith("(") and text.endswith(")"):
        text = f"-{text[1:-1]}"
    if not text:
        return ZERO
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise InputError(f"{what}: enter a number, such as 1,250.00.") from None
    if not value.is_finite() or abs(value) > LARGEST:
        raise InputError(f"{what}: that number is too large.")
    if value != round(value, places):
        raise InputError(f"{what}: use at most {places} decimals.")
    return value


def lock(db: Connection) -> None:
    """Make changes wait for each other, so that numbers count up and nothing is paid twice."""
    db.execute("LOCK TABLE ledger_transactions IN SHARE ROW EXCLUSIVE MODE")


def load_settings(db: Connection) -> dict:
    return db.execute("SELECT company, fiscal_month, closed_through FROM ledger_settings").fetchone()


def check_open(db: Connection, day: date) -> None:
    if not 2000 <= day.year <= 2100:
        raise InputError("Choose a date from 2000 to 2100.")
    closed = load_settings(db)["closed_through"]
    if closed and day <= closed:
        raise InputError(f"The books are closed through {closed:%B %-d, %Y}. Choose a later date, or reopen them in Setup.")


def find(db: Connection, id: int) -> dict:
    row = db.execute("SELECT * FROM ledger_transactions WHERE id = %s", (id,)).fetchone()
    if not row:
        raise InputError("That transaction doesn't exist any more.")
    return row


def lines_of(db: Connection, id: int) -> list[dict]:
    return db.execute("SELECT * FROM ledger_lines WHERE transaction_id = %s ORDER BY id", (id,)).fetchall()


def payments_of(db: Connection, document: int) -> list[dict]:
    """The payments that count towards an invoice or bill."""
    return db.execute(
        """
        SELECT ledger_transactions.*, amount FROM ledger_applications
        JOIN ledger_transactions ON ledger_transactions.id = payment_id
        WHERE document_id = %s AND NOT voided ORDER BY day, id
        """,
        (document,),
    ).fetchall()


def save(
    db: Connection,
    user_id: int | None,
    header: Header,
    lines: Iterable[Line],
    id: int | None = None,
    version: int | None = None,
    example: bool = False,
    source: str = "",
) -> int:
    """Post a journal entry, invoice or bill, or change one that is there.

    source says which other tool posts it. Only that tool can void it afterwards.
    """
    kind = KINDS[header.kind]
    accounts = load_accounts(db)
    before = find(db, id) if id else None
    if before:
        _check_unchanged(before, header.kind, version)
        _check_source(before, source)
        check_open(db, before["day"])
        _check_not_reconciled(db, id)
    check_open(db, header.day)
    old_lines = lines_of(db, id) if id else []
    # An account made inactive since can stay on a transaction that already has it.
    kept = {line["account_id"] for line in old_lines}

    if header.kind == "journal":
        header = replace(header, party=None, due=None, tax_rate=ZERO)
        posted = _journal_lines(db, accounts, lines, kept)
    else:
        party = parties.find(db, header.party, kind.party)
        due = header.due or header.day + timedelta(days=party["terms_days"])
        if due < header.day:
            raise InputError("The due date can't be before the date.")
        header = replace(header, due=due)
        posted = _document_lines(accounts, header, lines, kept)
    total = sum((line.amount for line in posted if line.amount > 0), ZERO)
    if header.kind != "journal":
        total = abs(posted[0].amount)

    if before:
        payments = payments_of(db, id)
        paid = sum((payment["amount"] for payment in payments), ZERO)
        if payments and header.party != before["party_id"]:
            raise InputError(f"This has payments, so its {kind.party} can't change.")
        if total < paid:
            raise InputError(f"{money(paid)} is already paid, so the total can't be less than that.")
        if payments and header.day > payments[0]["day"]:
            raise InputError(f"This was paid on {payments[0]['day']:%B %-d, %Y}, so its date can't be later than that.")
        db.execute(
            """
            UPDATE ledger_transactions
            SET day = %s, due = %s, party_id = %s, reference = %s, memo = %s, tax_rate = %s, total = %s,
                version = version + 1
            WHERE id = %s
            """,
            (header.day, header.due, header.party, header.reference, header.memo, header.tax_rate, total, id),
        )
        _unmatch(db, id)
        db.execute("DELETE FROM ledger_lines WHERE transaction_id = %s", (id,))
        _write_lines(db, id, posted)
        changes = _changes(db, accounts, before, old_lines, id)
        if changes:
            _note(db, id, user_id, "Changed", changes)
        return id
    return _add(db, user_id, header, total, posted, example, source)


def pay(
    db: Connection,
    user_id: int | None,
    header: Header,
    account: int,
    amounts: dict[int, Decimal],
    example: bool = False,
) -> int:
    """Post a payment that pays invoices or bills, in full or in part."""
    kind, document_kind = KINDS[header.kind], PAYS[header.kind]
    accounts = load_accounts(db)
    parties.find(db, header.party, kind.party)
    check_open(db, header.day)
    allowed = ("bank", "credit_card") if header.kind == "bill_payment" else ("bank",)
    if account not in accounts or accounts[account].type not in allowed or not accounts[account].active:
        raise InputError("Choose the account the money goes through.")
    amounts = {document: amount for document, amount in amounts.items() if amount}
    if not amounts:
        raise InputError(f"Choose at least one {KINDS[document_kind].name.lower()} to pay.")
    for document, amount in amounts.items():
        paid = find(db, document)
        name = label(paid["kind"], paid["number"])
        if paid["kind"] != document_kind or paid["party_id"] != header.party or paid["voided"]:
            raise InputError(f"{name} can't be paid here.")
        left = paid["total"] - sum((payment["amount"] for payment in payments_of(db, document)), ZERO)
        if not 0 < amount <= left:
            raise InputError(f"{name} has {money(left)} left to pay. Enter an amount up to that.")
        if header.day < paid["day"]:
            raise InputError(f"{name} is dated {paid['day']:%B %-d, %Y}. The payment can't be before that.")
    total = sum(amounts.values(), ZERO)
    control = by_role(accounts, kind.control)
    posted = [
        Line(account, -kind.side * total, header.memo, header.party, part="main"),
        Line(control.id, kind.side * total, "", header.party),
    ]
    id = _add(db, user_id, header, total, posted, example)
    with db.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO ledger_applications (payment_id, document_id, amount) VALUES (%s, %s, %s)",
            [(id, document, amount) for document, amount in amounts.items()],
        )
    return id


def void(db: Connection, user_id: int, id: int, version: int, source: str = "") -> None:
    """Take a transaction out of the ledger. It stays on record, marked as voided."""
    before = find(db, id)
    _check_unchanged(before, before["kind"], version)
    _check_source(before, source)
    check_open(db, before["day"])
    _check_not_reconciled(db, id)
    payments = payments_of(db, id)
    if payments:
        names = ", ".join(label(payment["kind"], payment["number"]) for payment in payments)
        raise InputError(f"This has payments. Void {names} first.")
    _unmatch(db, id)
    db.execute("UPDATE ledger_transactions SET voided = true, version = version + 1 WHERE id = %s", (id,))
    _note(db, id, user_id, "Voided", [])


def reconciled_in(db: Connection, id: int) -> dict | None:
    """The finished reconciliation that a transaction is part of, if any."""
    return db.execute(
        """
        SELECT ledger_reconciliations.id, ledger_accounts.name, last FROM ledger_cleared
        JOIN ledger_lines ON ledger_lines.id = line_id
        JOIN ledger_reconciliations ON ledger_reconciliations.id = reconciliation_id
        JOIN ledger_accounts ON ledger_accounts.id = ledger_reconciliations.account_id
        WHERE transaction_id = %s AND finished LIMIT 1
        """,
        (id,),
    ).fetchone()


def _check_not_reconciled(db: Connection, id: int) -> None:
    found = reconciled_in(db, id)
    if found:
        raise InputError(
            f"This is in the finished reconciliation of {found['name']} through {found['last']:%B %-d, %Y}. "
            "An admin can reopen that under Reconcile."
        )


def _unmatch(db: Connection, id: int) -> None:
    """Take a transaction out of a reconciliation in progress, with what was matched together with it."""
    db.execute(
        """
        DELETE FROM ledger_cleared
        WHERE line_id IN (SELECT id FROM ledger_lines WHERE transaction_id = %(id)s)
           OR statement_line_id IN (
               SELECT statement_line_id FROM ledger_cleared
               JOIN ledger_lines ON ledger_lines.id = line_id WHERE transaction_id = %(id)s
           )
        """,
        {"id": id},
    )


def _check_unchanged(before: dict, kind: str, version: int | None) -> None:
    if before["kind"] != kind:
        raise InputError("That transaction is of another kind.")
    if before["voided"]:
        raise InputError("This transaction is voided, so it can't change.")
    if before["version"] != version:
        raise InputError("Someone changed this in the meantime. Reload the page to see the latest version.")


def _check_source(before: dict, source: str) -> None:
    if before["source"] != source:
        raise InputError(SOURCES[before["source"]])


def _check_account(accounts: dict[int, Account], id: int, kept: set[int], row: int) -> Account:
    account = accounts.get(id)
    if not account:
        raise InputError(f"Line {row}: choose an account.")
    if not account.active and id not in kept:
        raise InputError(f"Line {row}: {account.name} is inactive. Choose another account.")
    return account


def _journal_lines(
    db: Connection, accounts: dict[int, Account], lines: Iterable[Line], kept: set[int]
) -> list[Line]:
    posted = []
    for row, line in enumerate(lines, 1):
        account = _check_account(accounts, line.account, kept, row)
        if not line.amount:
            raise InputError(f"Line {row}: enter a debit or a credit.")
        party = parties.find(db, line.party) if line.party else None
        needed = CONTROL.get(account.type)
        # Without a name, nobody could tell who owes the money.
        if needed and (not party or party["kind"] != needed):
            raise InputError(f"Line {row}: choose the {needed} this is for, because it goes to {account.name}.")
        posted.append(replace(line, part="line", quantity=None, rate=None))
    if len(posted) < 2:
        raise InputError("A journal entry needs at least two lines.")
    difference = sum((line.amount for line in posted), ZERO)
    if difference:
        larger = "Debits" if difference > 0 else "Credits"
        raise InputError(f"{larger} are {money(abs(difference))} too high. They have to match.")
    return posted


def _document_lines(
    accounts: dict[int, Account], header: Header, lines: Iterable[Line], kept: set[int]
) -> list[Line]:
    """The lines of an invoice or bill, with the side the system adds first."""
    kind = KINDS[header.kind]
    typed = []
    for row, line in enumerate(lines, 1):
        account = _check_account(accounts, line.account, kept, row)
        if account.role and account.role != "sales_tax":
            raise InputError(f"Line {row}: {account.name} is filled in by the system. Choose another account.")
        amount = cents(line.quantity * line.rate) if line.quantity is not None and line.rate is not None else line.amount
        if not amount:
            raise InputError(f"Line {row}: enter an amount.")
        typed.append(replace(line, amount=-kind.side * amount, part="line", party=None))
    if not typed:
        raise InputError("Add at least one line.")
    subtotal = -kind.side * sum((line.amount for line in typed), ZERO)
    tax = cents(subtotal * header.tax_rate / 100) if header.kind == "invoice" else ZERO
    total = subtotal + tax
    if total <= 0:
        raise InputError("The total has to be more than zero.")
    main = Line(by_role(accounts, kind.control).id, kind.side * total, header.memo, header.party, part="main")
    taxes = [Line(by_role(accounts, "sales_tax").id, -kind.side * tax, "Sales tax", part="tax")] if tax else []
    return [main, *typed, *taxes]


def _add(
    db: Connection, user_id: int | None, header: Header, total: Decimal, posted: list[Line], example: bool,
    source: str = "",
) -> int:  # fmt: skip
    id = db.execute(
        """
        INSERT INTO ledger_transactions
            (kind, number, day, due, party_id, reference, memo, tax_rate, total, example, source)
        VALUES (
            %(kind)s,
            (SELECT coalesce(max(number) + 1, %(first)s) FROM ledger_transactions WHERE kind = %(kind)s),
            %(day)s, %(due)s, %(party)s, %(reference)s, %(memo)s, %(tax_rate)s, %(total)s, %(example)s, %(source)s
        ) RETURNING id
        """,
        {**vars(header), "first": FIRST_NUMBER, "total": total, "example": example, "source": source},
    ).fetchone()["id"]
    _write_lines(db, id, posted)
    _note(db, id, user_id, "Created", [])
    return id


def _write_lines(db: Connection, id: int, lines: list[Line]) -> None:
    with db.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ledger_lines (transaction_id, part, account_id, party_id, amount, memo, quantity, rate)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            [
                (id, line.part, line.account, line.party, line.amount, line.memo, line.quantity, line.rate)
                for line in lines
            ],
        )


def _note(db: Connection, id: int, user_id: int | None, action: str, changes: list[list[str]]) -> None:
    db.execute(
        "INSERT INTO ledger_notes (transaction_id, user_id, action, changes) VALUES (%s, %s, %s, %s)",
        (id, user_id, action, Jsonb(changes)),
    )


FIELDS = {"day": "Date", "due": "Due", "reference": "Reference", "memo": "Memo", "tax_rate": "Sales tax %", "total": "Total"}


def _changes(
    db: Connection, accounts: dict[int, Account], before: dict, old_lines: list[dict], id: int
) -> list[list[str]]:
    after = find(db, id)
    changes = [
        [name, _shown(before[field]), _shown(after[field])]
        for field, name in FIELDS.items()
        if before[field] != after[field]
    ]
    if before["party_id"] != after["party_id"]:
        changes.insert(0, ["Name", *(parties.find(db, row["party_id"])["name"] for row in (before, after))])
    names = {row["id"]: row["name"] for row in db.execute("SELECT id, name FROM ledger_parties")}
    old, new = _summary(accounts, names, old_lines), _summary(accounts, names, lines_of(db, id))
    if old != new:
        changes.append(["Lines", old, new])
    return changes


def _shown(value: object) -> str:
    if isinstance(value, Decimal):
        return f"{value.normalize():,f}" if value != round(value, 2) else f"{value:,.2f}"
    return "" if value is None else str(value)


def _summary(accounts: dict[int, Account], names: dict[int, str], lines: list[dict]) -> str:
    def one(line: dict) -> str:
        side = "debit" if line["amount"] > 0 else "credit"
        details = ", ".join(text for text in (names.get(line["party_id"]), line["memo"]) if text)
        memo = f" ({details})" if details else ""
        return f"{accounts[line['account_id']].label}: {side} {abs(line['amount']):,.2f}{memo}"

    return "\n".join(one(line) for line in lines if line["part"] == "line")
