"""The chart of accounts: what kinds of accounts there are, and which side they grow on."""

from dataclasses import dataclass

from psycopg import Connection
from psycopg.errors import UniqueViolation

from orinwon.pages import InputError


@dataclass(frozen=True)
class Base:
    """How a type of account behaves. Admins name and add types, and each has one of these."""

    # 1 when a debit makes the account grow, -1 when a credit does.
    sign: int
    statement: str  # "balance" or "income"
    section: str  # Where it is on that statement.
    # What tells it apart from others in the same section.
    about: str = ""

    @property
    def place(self) -> str:
        return f"{self.section}, {self.about}" if self.about else self.section


BASES = {
    "bank": Base(1, "balance", "Current assets", "cash in the bank"),
    "receivable": Base(1, "balance", "Current assets", "owed by customers"),
    "current_asset": Base(1, "balance", "Current assets"),
    "fixed_asset": Base(1, "balance", "Fixed assets"),
    "other_asset": Base(1, "balance", "Other assets"),
    "payable": Base(-1, "balance", "Current liabilities", "owed to vendors"),
    "credit_card": Base(-1, "balance", "Current liabilities", "credit cards"),
    "current_liability": Base(-1, "balance", "Current liabilities"),
    "long_term_liability": Base(-1, "balance", "Long-term liabilities"),
    "equity": Base(-1, "balance", "Equity"),
    "income": Base(-1, "income", "Income"),
    "cost_of_sales": Base(1, "income", "Cost of sales"),
    "expense": Base(1, "income", "Operating expenses"),
    "other_income": Base(-1, "income", "Other income"),
    "other_expense": Base(1, "income", "Other expenses"),
}
# There is one of each of these, and the system posts to it by itself.
CONTROL = {"receivable": "customer", "payable": "vendor"}


@dataclass(frozen=True)
class Account:
    id: int
    number: str
    name: str
    type: str  # The base of its type.
    role: str | None
    active: bool
    # What its payments are on the cash flow statement, when its type doesn't say.
    cash_flow: str | None = None
    type_id: int = 0
    type_name: str = ""
    type_position: int = 0
    # Types that admins added are groups of their own on the statements.
    type_standard: bool = True

    @property
    def label(self) -> str:
        return f"{self.number} {self.name}"

    @property
    def sign(self) -> int:
        return BASES[self.type].sign

    @property
    def is_income(self) -> bool:
        return BASES[self.type].statement == "income"


def load_accounts(db: Connection) -> dict[int, Account]:
    rows = db.execute(
        """
        SELECT ledger_accounts.id, number, ledger_accounts.name, type, role, ledger_accounts.active, cash_flow, type_id,
               ledger_types.name AS type_name, position AS type_position, standard AS type_standard
        FROM ledger_accounts JOIN ledger_types ON ledger_types.id = type_id
        ORDER BY number, ledger_accounts.id
        """
    )
    return {row["id"]: Account(**row) for row in rows}


def by_role(accounts: dict[int, Account], role: str) -> Account:
    return next(account for account in accounts.values() if account.role == role)


def save_account(
    db: Connection, id: int | None, number: str, name: str, type_id: int, active: bool, cash_flow: str | None = None
) -> int:
    number, name = number.strip(), " ".join(name.split())
    if not number.isalnum() or len(number) > 12:
        raise InputError("Give the account a number of up to 12 digits or letters, such as 6250.")
    if not name or len(name) > 60:
        raise InputError("Give the account a name of up to 60 characters.")
    before = load_accounts(db).get(id) if id else None
    if id and not before:
        raise InputError("That account doesn't exist any more. Reload the page.")
    type = _find_type(db, type_id)
    base = type["base"]
    if not type["active"] and not (before and before.type_id == type_id):
        raise InputError(f"The type {type['name']} is retired. Choose another one.")
    if base in CONTROL and not (before and before.type == base):
        raise InputError(f"There can only be one {type['name']} account.")
    if before and before.role and (base != before.type or not active):
        raise InputError(
            f"The system posts to {before.name}, so it stays active and in the same place on the statements."
        )
    if before and base != before.type and _is_used(db, before.id):
        raise InputError(
            f"{before.name} has transactions, so it can only change to a type in the same place on the statements. "
            "Add another account instead."
        )
    values = (number, name, base, type_id, active, cash_flow)
    try:
        # In a transaction of its own, so that a clash leaves the connection usable.
        with db.transaction():
            if before:
                db.execute(
                    """
                    UPDATE ledger_accounts
                    SET number = %s, name = %s, type = %s, type_id = %s, active = %s, cash_flow = %s WHERE id = %s
                    """,
                    (*values, before.id),
                )
                return before.id
            return db.execute(
                """
                INSERT INTO ledger_accounts (number, name, type, type_id, active, cash_flow)
                VALUES (%s, %s, %s, %s, %s, %s) RETURNING id
                """,
                values,
            ).fetchone()["id"]
    except UniqueViolation:
        raise InputError("Another account already has that number or name.") from None


def delete_account(db: Connection, id: int) -> None:
    account = load_accounts(db).get(id)
    if not account:
        raise InputError("That account doesn't exist any more. Reload the page.")
    if account.role:
        raise InputError(f"The system posts to {account.name}, so it can't be deleted.")
    if _is_used(db, id):
        raise InputError(f"{account.name} has transactions, so it can't be deleted. Make it inactive instead.")
    db.execute("DELETE FROM ledger_accounts WHERE id = %s", (id,))


def _is_used(db: Connection, id: int) -> bool:
    return db.execute("SELECT 1 FROM ledger_lines WHERE account_id = %s LIMIT 1", (id,)).fetchone() is not None


# Types


def load_types(db: Connection) -> list[dict]:
    return db.execute(
        """
        SELECT ledger_types.*, count(ledger_accounts.id) AS accounts
        FROM ledger_types LEFT JOIN ledger_accounts ON type_id = ledger_types.id
        GROUP BY ledger_types.id ORDER BY position, ledger_types.id
        """
    ).fetchall()


def _find_type(db: Connection, id: int) -> dict:
    row = db.execute("SELECT * FROM ledger_types WHERE id = %s", (id,)).fetchone()
    if not row:
        raise InputError("That account type doesn't exist any more. Reload the page.")
    return row


def save_type(db: Connection, id: int | None, name: str, base: str, active: bool) -> int:
    name = " ".join(name.split())
    if not name or len(name) > 60:
        raise InputError("Give the type a name of up to 60 characters.")
    before = _find_type(db, id) if id else None
    if before and base != before["base"]:
        if before["standard"]:
            raise InputError(f"{before['name']} is a standard type, so its place on the statements can't change.")
        if db.execute(
            "SELECT 1 FROM ledger_lines JOIN ledger_accounts ON ledger_accounts.id = account_id WHERE type_id = %s LIMIT 1",
            (id,),
        ).fetchone():
            raise InputError(f"{before['name']} has accounts with transactions, so its place can't change.")
    if base in CONTROL:
        if not before or not before["standard"]:
            raise InputError("There is only one type for what customers owe, and one for what vendors are owed.")
        if not active:
            raise InputError(f"The system posts to {before['name']}, so it can't be retired.")
    try:
        with db.transaction():
            if before:
                db.execute(
                    "UPDATE ledger_types SET name = %s, base = %s, active = %s WHERE id = %s", (name, base, active, id)
                )
                return id
            # Next to the types it shares a place with.
            position = db.execute("SELECT max(position) AS last FROM ledger_types WHERE base = %s", (base,)).fetchone()["last"]
            db.execute("UPDATE ledger_types SET position = position + 1 WHERE position > %s", (position,))
            return db.execute(
                "INSERT INTO ledger_types (name, base, position, active) VALUES (%s, %s, %s, %s) RETURNING id",
                (name, base, position + 1, active),
            ).fetchone()["id"]
    except UniqueViolation:
        raise InputError(f"There's already a type named {name}.") from None


def order_types(db: Connection, ids: list[int]) -> None:
    known = {row["id"] for row in db.execute("SELECT id FROM ledger_types")}
    if len(ids) != len(known) or set(ids) != known:
        raise InputError("The types have changed since you opened this page. Reload it and try again.")
    with db.cursor() as cursor:
        cursor.executemany("UPDATE ledger_types SET position = %s WHERE id = %s", list(enumerate(ids, 1)))


def delete_type(db: Connection, id: int) -> None:
    type = _find_type(db, id)
    if type["standard"]:
        raise InputError(f"{type['name']} is a standard type, so it can't be deleted. Retire it instead.")
    if db.execute("SELECT 1 FROM ledger_accounts WHERE type_id = %s LIMIT 1", (id,)).fetchone():
        raise InputError(f"{type['name']} has accounts. Give them another type first, or retire it.")
    db.execute("DELETE FROM ledger_types WHERE id = %s", (id,))
