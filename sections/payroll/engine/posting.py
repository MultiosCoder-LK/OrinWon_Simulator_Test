"""Journal entries in the ledger, and the accounts they need.

Each posting has a key that says what it is for, such as wages:REG:3 or taxpay:ss.
pay_accounts remembers which ledger account a key goes to. The first time a key is
used, its account is created, so the chart of accounts only has what is needed.
"""

from datetime import date
from decimal import Decimal

from psycopg import Connection

from orinwon.pages import InputError
from sections.accounting.ledger import books
from sections.accounting.ledger.books import Header, Line, label
from sections.accounting.ledger.chart import Account, load_accounts, load_types, save_account

from . import leave
from .paycheck import TAX_NAMES, kind_of
from .periods import load_settings
from .places import tax_name

ZERO = Decimal(0)
ACCRUED = "accrued"
NET = "net"
REIMBURSED = "reimbursed"
TIPS = "tips"
# Whose balance is money that the company still has to pay to someone.
OWED = ("taxpay", "deduct", "contrib")


def wages_key(code: str, labor: dict) -> str:
    return f"wages:{code}:{labor['id']}{':direct' if labor['direct'] else ''}"


def span(first: date, last: date) -> str:
    if first == last:
        return f"{first:%b %-d, %Y}"
    start = f"{first:%b %-d}" if first.year == last.year else f"{first:%b %-d, %Y}"
    return f"{start} to {last:%b %-d, %Y}"


def _describe(db: Connection, key: str) -> tuple[str, str, int]:
    """The type, name and preferred number of the account to create for a key."""
    kind, _, rest = key.partition(":")
    if kind == "wages":
        code, labor_id, *direct = rest.split(":")
        labor = db.execute("SELECT * FROM pay_labor WHERE id = %s", (labor_id,)).fetchone()
        # Six digits sort right after the salaries account 6000, or cost of goods sold for direct labor.
        number = int(f"{'50' if direct else '60'}{kind_of(code).digit}{labor['code']}")
        what = leave.pay_names(db).get(code, "Leave")
        name = what if code in ("SAL", "BONUS", "COMM") or code[0] in "+*" else f"{what} wages"
        return "cost_of_sales" if direct else "expense", f"{name}, {labor['name']}", number
    if key == ACCRUED:
        return "current_liability", "Accrued wages", 2310
    if key == TIPS:
        # Sales put the tips that customers pay by card here, until a paycheck pays them out.
        return "current_liability", "Tips held for employees", 2315
    if key == REIMBURSED:
        return "expense", "Employee expenses paid back", 6960
    if rest.startswith("tax:"):
        name = db.execute("SELECT name FROM pay_taxes WHERE id = %s", (rest[4:],)).fetchone()["name"]
    elif rest.startswith(("state:", "local:")):
        name = tax_name(rest)
    elif kind in ("taxpay", "taxexp"):
        name = TAX_NAMES[rest]
    else:
        name = db.execute("SELECT name FROM pay_plans WHERE id = %s", (rest,)).fetchone()["name"]
    return {
        "taxpay": ("current_liability", f"{name} payable", 2320),
        "deduct": ("current_liability", f"{name} withheld from pay", 2350),
        "contrib": ("current_liability", f"{name} contributions payable", 2375),
        "taxexp": ("expense", f"{name}, employer", 6051),
        "contribexp": ("expense", f"{name} contributions", 6101),
    }[kind]


def _bank(db: Connection, accounts: dict[int, Account]) -> Account:
    chosen = accounts.get(load_settings(db).bank_account_id)
    if chosen and chosen.active:
        return chosen
    bank = next((account for account in accounts.values() if account.type == "bank" and account.active), None)
    if not bank:
        raise InputError("The chart of accounts has no active bank account to pay from.")
    return bank


def _known(db: Connection) -> dict[str, int]:
    return {row["key"]: row["account_id"] for row in db.execute("SELECT * FROM pay_accounts")}


def plan_accounts(db: Connection, keys: list[str]) -> dict[str, dict]:
    """The account of each key. One that doesn't exist yet has no id, and what it will be called."""
    accounts, known = load_accounts(db), _known(db)
    numbers = {account.number for account in accounts.values()}
    names = {account.name.lower() for account in accounts.values()}
    found = {}
    for key in keys:
        id = _bank(db, accounts).id if key == NET else known.get(key)
        if id:
            account = accounts[id]
            found[key] = {"id": id, "number": account.number, "name": account.name, "type": account.type}
            continue
        type, wanted, number = _describe(db, key)
        while str(number) in numbers:
            number += 1
        name, count = wanted, 2
        while name.lower() in names:
            name, count = f"{wanted} {count}", count + 1
        numbers.add(str(number))
        names.add(name.lower())
        found[key] = {"id": None, "number": str(number), "name": name, "type": type}
    return found


def _create(db: Connection, account: dict) -> int:
    types = [type for type in load_types(db) if type["base"] == account["type"] and type["active"]]
    if not types:
        raise InputError(f"{account['name']} needs an account type that is retired. Bring it back under Account types.")
    type = next((type for type in types if type["standard"]), types[0])
    return save_account(db, None, account["number"], account["name"], type["id"], True, "employees")


def preview(db: Connection, amounts: dict[str, Decimal]) -> list[dict]:
    """The lines an entry would have. Debits are above zero."""
    amounts = {key: amount for key, amount in amounts.items() if amount}
    planned = plan_accounts(db, list(amounts))
    lines = [planned[key] | {"key": key, "amount": amount, "is_new": not planned[key]["id"]} for key, amount in amounts.items()]
    return sorted(lines, key=lambda line: (line["amount"] < 0, line["number"]))


def post(
    db: Connection, user_id: int | None, source: str, day: date, memo: str, amounts: dict[str, Decimal], made: list[str],
    reference: str = "",
) -> int:  # fmt: skip
    """Post a journal entry, and create the accounts that are missing. Adds their names to `made`."""
    lines = []
    for line in preview(db, amounts):
        id = line["id"]
        if not id:
            id = _create(db, line)
            db.execute("INSERT INTO pay_accounts (key, account_id) VALUES (%s, %s)", (line["key"], id))
            made.append(f"{line['number']} {line['name']}")
        lines.append(Line(id, line["amount"], memo))
    return books.save(db, user_id, Header("journal", day, reference=reference, memo=memo), lines, source=source)


def undo(db: Connection, user_id: int, transaction_id: int | None, source: str) -> None:
    if transaction_id:
        books.void(db, user_id, transaction_id, books.find(db, transaction_id)["version"], source)


def entry_of(db: Connection, transaction_id: int | None) -> dict | None:
    if not transaction_id:
        return None
    row = books.find(db, transaction_id)
    return {"id": row["id"], "label": label(row["kind"], row["number"]), "voided": row["voided"], "day": row["day"]}


def posted_lines(db: Connection, transaction_id: int) -> list[dict]:
    accounts = load_accounts(db)
    return [
        {
            "id": line["account_id"], "number": accounts[line["account_id"]].number,
            "name": accounts[line["account_id"]].name, "amount": line["amount"], "is_new": False,
        }
        for line in books.lines_of(db, transaction_id)
    ]  # fmt: skip


# The list of accounts, which admins can point somewhere else


def mapped(db: Connection) -> list[dict]:
    accounts = load_accounts(db)
    rows = []
    for key, id in _known(db).items():
        type, name, _ = _describe(db, key)
        rows.append({"key": key, "for": name, "type": type, "account_id": id, "number": accounts[id].number})
    return sorted(rows, key=lambda row: row["number"])


def remap(db: Connection, key: str, account_id: int) -> None:
    if key not in _known(db):
        raise InputError("Payroll doesn't post that any more. Reload the page.")
    account = load_accounts(db).get(account_id)
    type, name, _ = _describe(db, key)
    expenses = ("expense", "cost_of_sales", "other_expense")
    fits = account and account.active and (account.type in expenses if type in expenses else account.type == type)
    if not fits or account.role:
        kind = "an expense or cost of sales account" if type in expenses else "a current liability account"
        raise InputError(f"Choose {kind} for {name}.")
    db.execute("UPDATE pay_accounts SET account_id = %s WHERE key = %s", (account_id, key))


# What is still to be paid to the government, insurers and plans


def owed(db: Connection) -> list[dict]:
    """The balance of each account that payroll holds money in for someone."""
    accounts = load_accounts(db)
    ids = {id for key, id in _known(db).items() if key.partition(":")[0] in OWED}
    rows = db.execute(
        """
        SELECT account_id, -sum(amount) AS balance FROM ledger_lines
        JOIN ledger_transactions ON ledger_transactions.id = transaction_id
        WHERE NOT voided AND account_id = ANY(%s) GROUP BY account_id
        """,
        (list(ids),),
    )
    balances = {row["account_id"]: row["balance"] for row in rows}
    return [
        {"id": id, "number": accounts[id].number, "name": accounts[id].name, "balance": balances.get(id, ZERO)}
        for id in sorted(ids, key=lambda id: accounts[id].number)
    ]


def pay_owed(db: Connection, user_id: int, day: date, amounts: dict[int, Decimal], reference: str) -> int:
    """Record that some of it was paid. It is an ordinary journal entry, which Accounting can change."""
    balances = {row["id"]: row for row in owed(db)}
    lines = []
    for id, amount in amounts.items():
        if id not in balances:
            raise InputError("Choose what was paid from the list.")
        if not 0 < amount <= balances[id]["balance"]:
            raise InputError(f"{balances[id]['name']} has {balances[id]['balance']:,.2f} to pay. Enter an amount up to that.")
        lines.append(Line(id, amount))
    if not lines:
        raise InputError("Choose at least one amount to pay.")
    total = sum((line.amount for line in lines), ZERO)
    lines.append(Line(_bank(db, load_accounts(db)).id, -total))
    header = Header("journal", day, reference=reference, memo="Payroll taxes and deductions paid")
    return books.save(db, user_id, header, lines)
