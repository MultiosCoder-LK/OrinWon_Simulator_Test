"""Making, renaming and deleting whole plans."""

from collections.abc import Iterable
from dataclasses import dataclass

from psycopg import Connection
from psycopg.errors import UniqueViolation

from orinwon.pages import InputError

from .formulas import with_ids, with_names
from .setup import read_name
from .store import Plan
from .templates import TEMPLATES


@dataclass(frozen=True)
class NewAccount:
    """An account that isn't in the database yet, so it names others instead of using their ids."""

    name: str
    parent: str | None
    weight: int
    format: str
    month_rule: str
    total_rule: str
    headline: bool
    statement: str
    carries_from: str


def load_plans(db: Connection) -> list[dict]:
    return db.execute("SELECT id, name, template FROM plans ORDER BY id").fetchall()


def add_from_template(db: Connection, name: str, key: str) -> int:
    template = TEMPLATES.get(key)
    if not template:
        raise InputError("That template doesn't exist.")
    accounts = [
        NewAccount(
            line.name,
            parent,
            line.weight,
            line.format,
            line.month,
            line.total,
            line.headline,
            statement,
            line.carries,
        )
        for line, parent, statement in template.flat()
    ]
    return _add(db, name, key, accounts)


def copy_setup(name: str, source: Plan) -> int:
    """A new plan with the same accounts and formulas, without the numbers and scenarios."""
    items = source.load_model().accounts.items
    names = {item.id: item.name for item in items.values()}
    accounts = [
        NewAccount(
            item.name,
            names.get(item.parent_id),
            item.weight,
            item.format,
            with_names(item.month_rule, names),
            with_names(item.total_rule, names),
            item.headline,
            item.statement,
            names.get(item.carries_from, ""),
        )
        for item in items.values()
    ]
    new = _add(source.db, name, source.template.key, accounts)
    # Where the accounts in Accounting go comes along. Both plans have the same names.
    source.db.execute(
        """
        INSERT INTO plan_ledger_links (plan_id, ledger_id, account_id, out_id)
        SELECT %(new)s, ledger_id, account.id, out.id
        FROM plan_ledger_links AS link
        LEFT JOIN plan_accounts AS old_account ON old_account.id = link.account_id
        LEFT JOIN plan_accounts AS old_out ON old_out.id = link.out_id
        LEFT JOIN plan_accounts AS account ON account.plan_id = %(new)s AND account.name = old_account.name
        LEFT JOIN plan_accounts AS out ON out.plan_id = %(new)s AND out.name = old_out.name
        WHERE link.plan_id = %(old)s
        """,
        {"new": new, "old": source.id},
    )
    return new


def rename(plan: Plan, name: str) -> None:
    name = read_name(name)
    try:
        plan.db.execute("UPDATE plans SET name = %s WHERE id = %s", (name, plan.id))
    except UniqueViolation:
        raise _taken(name) from None


def delete(plan: Plan) -> None:
    if len(load_plans(plan.db)) == 1:
        raise InputError("This is the only plan. Make another one before you delete it.")
    plan.db.execute("DELETE FROM plans WHERE id = %s", (plan.id,))


def _add(db: Connection, name: str, template: str, accounts: Iterable[NewAccount]) -> int:
    name = read_name(name)
    try:
        plan = db.execute(
            "INSERT INTO plans (name, template) VALUES (%s, %s) RETURNING id", (name, template)
        ).fetchone()["id"]
    except UniqueViolation:
        raise _taken(name) from None
    db.execute(
        """
        INSERT INTO plan_versions (plan_id, name, kind)
        VALUES (%(plan)s, 'Actual', 'actual'), (%(plan)s, 'Budget', 'budget'), (%(plan)s, 'Forecast', 'forecast')
        """,
        {"plan": plan},
    )
    ids: dict[str, int] = {}
    accounts = list(accounts)
    for position, account in enumerate(accounts, 1):
        ids[account.name.lower()] = db.execute(
            """
            INSERT INTO plan_accounts (plan_id, name, parent_id, weight, format, headline, statement, position)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id
            """,
            (
                plan,
                account.name,
                ids[account.parent.lower()] if account.parent else None,
                account.weight,
                account.format,
                account.headline,
                account.statement,
                position,
            ),
        ).fetchone()["id"]
    # They can use accounts further down, so they wait until every account has an id.
    for account in accounts:
        if account.month_rule or account.total_rule or account.carries_from:
            db.execute(
                "UPDATE plan_accounts SET month_rule = %s, total_rule = %s, carries_from = %s WHERE id = %s",
                (
                    with_ids(account.month_rule, ids),
                    with_ids(account.total_rule, ids),
                    ids.get(account.carries_from.lower()),
                    ids[account.name.lower()],
                ),
            )
    return plan


def _taken(name: str) -> InputError:
    return InputError(f"There's already a plan named {name}.")
