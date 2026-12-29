"""A made-up company to try the system with: about nine months of ordinary business, up to today.

Everything is posted through books.py, so the example follows the same rules as real entries.
"""

from datetime import date, timedelta
from decimal import Decimal

from psycopg import Connection

from orinwon.pages import InputError

from . import books, parties
from .books import Header, Line, label
from .chart import load_accounts
from .reports import add_months

MONTHS = 9
CUSTOMERS = {
    # Name: terms, monthly invoice, account, what for, days until they pay
    "Maple Street Bakery": (30, 4200, "4100", "Monthly service plan", 24),
    "Harbor & Finch Design": (30, 6800, "4100", "Design support", 33),
    "Northwind Outfitters": (45, 11500, "4000", "Wholesale order", 41),
    "Juniper Dental Group": (30, 3900, "4100", "Monthly service plan", 18),
    "Bluebird Logistics": (30, 9400, "4000", "Equipment order", 52),
    "Cedar Lane Books": (15, 2100, "4000", "Retail order", 12),
}
VENDORS = {
    # Name: terms, monthly bill, account, what for, days until we pay
    "Eastgate Properties": (10, 4800, "6200", "Office rent", 6),
    "Summit Wholesale Supply": (30, 10400, "5000", "Goods for resale", 27),
    "Cloudline Hosting": (15, 1350, "5100", "Hosting", 11),
    "Brightside Advertising": (30, 2600, "6400", "Online campaign", 29),
    "Fielding & Rowe CPAs": (30, 950, "6600", "Bookkeeping review", 25),
    "Desk & Paper Co.": (30, 420, "6700", "Office supplies", 20),
}
WOBBLE = [100, 104, 97, 109, 102, 113, 98, 107, 116, 105, 111, 95]


def add(db: Connection, user_id: int) -> None:
    if db.execute("SELECT 1 FROM ledger_transactions LIMIT 1").fetchone():
        raise InputError("There are transactions already, so the example wasn't added.")
    if books.load_settings(db)["closed_through"]:
        raise InputError("Reopen the books in Setup first. The example goes back about nine months.")
    ids = {account.number: account.id for account in load_accounts(db).values() if account.active}
    needed = {"1000", "1500", "1550", "2700", "3000", "6000", "6050", "6100", "6300", "6800", "6950", "2300", "8000"}
    needed |= {details[2] for details in (*CUSTOMERS.values(), *VENDORS.values())}
    if missing := sorted(needed - ids.keys()):
        raise InputError(f"The example needs the accounts it was made for. Missing or inactive: {', '.join(missing)}.")
    today = date.today()
    start = add_months(today.replace(day=1), -MONTHS + 1)
    people = {name: _party(db, "customer", name, details[0]) for name, details in CUSTOMERS.items()}
    people |= {name: _party(db, "vendor", name, details[0]) for name, details in VENDORS.items()}
    # Collected first and posted by date, so that the numbers run in the order things happened.
    events: list[tuple[date, int, tuple]] = []

    def plan(day: date, *event: object) -> None:
        if day <= today:
            events.append((day, len(events), event))

    def journal(day: date, memo: str, *lines: tuple[str, int]) -> None:
        plan(day, "journal", memo, lines)

    journal(start, "Owner's investment", ("1000", 85_000), ("3000", -85_000))
    journal(start, "Bank loan", ("1000", 40_000), ("2700", -40_000))
    journal(start + timedelta(days=4), "Computers and furniture", ("1500", 27_000), ("1000", -27_000))
    for month in range(MONTHS):
        first = add_months(start, month)
        for place, (name, (_, amount, account, memo, days)) in enumerate(CUSTOMERS.items()):
            total = Decimal(amount * WOBBLE[(month + place * 5) % 12]) / 100
            # Rates differ by place in real life. One customer pays sales tax here.
            tax = Decimal("8.25") if name == "Cedar Lane Books" else Decimal(0)
            plan(first + timedelta(days=2 + place * 4), "invoice", name, account, memo, total, tax, days)
        for place, (name, (_, amount, account, memo, days)) in enumerate(VENDORS.items()):
            steady = account in ("6200", "5100")
            total = Decimal(amount * (100 if steady else WOBBLE[(month + place * 7) % 12])) / 100
            plan(first + timedelta(days=place * 4), "bill", name, account, memo, total, Decimal(0), days)
        end = add_months(first, 1) - timedelta(days=1)
        journal(
            end - timedelta(days=2), f"Payroll, {first:%B %Y}",
            ("6000", 11_500), ("6050", 880), ("6100", 1_150), ("1000", -10_650), ("2300", -2_880),
        )  # fmt: skip
        journal(first + timedelta(days=9), "Software subscriptions", ("6300", 640), ("1000", -640))
        journal(first + timedelta(days=11), "Business insurance", ("6800", 390), ("1000", -390))
        journal(end, "Depreciation", ("6950", 450), ("1550", -450))
        journal(end, "Loan payment", ("2700", 620), ("8000", 230), ("1000", -850))
        if month:
            journal(first + timedelta(days=14), "Payroll taxes paid", ("2300", 2_880), ("1000", -2_880))

    while events:
        events.sort()
        day, _, (kind, *event) = events.pop(0)
        if kind == "journal":
            memo, lines = event
            entry = [Line(ids[number], Decimal(amount)) for number, amount in lines]
            books.save(db, user_id, Header("journal", day, memo=memo), entry, example=True)
        elif kind in books.PAID_BY:
            name, account, memo, total, tax, days = event
            header = Header(kind, day, people[name], memo=memo, tax_rate=tax)
            sold = {"quantity": Decimal(1), "rate": total} if kind == "invoice" else {}
            id = books.save(db, user_id, header, [Line(ids[account], total, memo, **sold)], example=True)
            due = books.find(db, id)
            # Everyone pays, some late, and one customer has paid only part of the latest invoices.
            part = Decimal(1) if name != "Bluebird Logistics" or day < add_months(today, -3) else Decimal("0.4")
            plan(day + timedelta(days=days), "paid", kind, name, id, books.cents(due["total"] * part))
        else:
            document, name, id, amount = event
            memo = f"For {label(document, books.find(db, id)['number'])}"
            header = Header(books.PAID_BY[document], day, people[name], memo=memo)
            books.pay(db, user_id, header, ids["1000"], {id: amount}, example=True)


def remove(db: Connection) -> None:
    """Delete the example, and nothing else."""
    mixed = db.execute(
        """
        SELECT payment.kind, payment.number FROM ledger_applications
        JOIN ledger_transactions AS payment ON payment.id = payment_id
        JOIN ledger_transactions AS document ON document.id = document_id
        WHERE document.example AND NOT payment.example LIMIT 1
        """
    ).fetchone()
    if mixed:
        raise InputError(f"{label(mixed['kind'], mixed['number'])} pays an example, so the example can't be removed.")
    closed = books.load_settings(db)["closed_through"]
    if closed and db.execute("SELECT 1 FROM ledger_transactions WHERE example AND day <= %s", (closed,)).fetchone():
        raise InputError("Part of the example is in closed months. Reopen the books in Setup first.")
    # Trying out a reconciliation on the example is part of the example.
    tried = """
        SELECT ledger_reconciliations.account_id FROM ledger_cleared
        JOIN ledger_reconciliations ON ledger_reconciliations.id = reconciliation_id
        JOIN ledger_lines ON ledger_lines.id = line_id
        JOIN ledger_transactions ON ledger_transactions.id = transaction_id
    """
    if db.execute(f"{tried} WHERE example INTERSECT {tried} WHERE NOT example").fetchone():
        raise InputError("An account is reconciled with both example and real transactions, so the example has to stay.")
    db.execute(f"DELETE FROM ledger_reconciliations WHERE account_id IN ({tried} WHERE example)")
    db.execute(
        "DELETE FROM ledger_applications WHERE payment_id IN (SELECT id FROM ledger_transactions WHERE example)"
    )
    db.execute("DELETE FROM ledger_transactions WHERE example")
    # Trying out 1099s on them is part of the example too.
    db.execute("DELETE FROM ledger_1099s WHERE party_id IN (SELECT id FROM ledger_parties WHERE example)")
    db.execute(
        """
        DELETE FROM ledger_parties WHERE example
        AND NOT EXISTS (SELECT FROM ledger_transactions WHERE party_id = ledger_parties.id)
        AND NOT EXISTS (SELECT FROM ledger_lines WHERE party_id = ledger_parties.id)
        """
    )


def _party(db: Connection, kind: str, name: str, terms: int) -> int:
    # Someone may have added a customer or vendor with this name.
    row = db.execute(
        "SELECT id FROM ledger_parties WHERE kind = %s AND lower(name) = lower(%s)", (kind, name)
    ).fetchone()
    if row:
        return row["id"]
    address = f"{100 + len(name) * 7} Example Street\nSpringfield"
    email = f"accounts@{''.join(letter for letter in name.lower() if letter.isalpha())}.example"
    return parties.save(db, None, kind, name, email, "555-0100", address, terms, example=True)
