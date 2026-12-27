"""Changes to a plan's accounts and scenarios."""

from psycopg.errors import UniqueViolation

from orinwon.pages import InputError

from .formulas import accounts_in, with_ids
from .store import Plan, Version


def read_name(typed: str) -> str:
    name = " ".join(typed.split())
    if not name or len(name) > 60 or any(sign in name for sign in "[]{}"):
        raise InputError("Enter a name of up to 60 characters, without brackets.")
    return name


def save_account(
    plan: Plan,
    account_id: int | None,
    *,
    name: str,
    parent_id: int | None,
    weight: int,
    format: str,
    month_rule: str,
    total_rule: str,
    headline: bool,
    statement: str = "income",
    carries_from: int | None = None,
) -> int:
    model = plan.load_model()
    name = read_name(name)
    ids = {item.name.lower(): item.id for item in model.accounts.items.values()}
    values = {
        "name": name,
        "parent_id": parent_id,
        "weight": weight,
        "format": format,
        "month_rule": with_ids(month_rule, ids),
        "total_rule": with_ids(total_rule, ids),
        "headline": headline,
        "statement": model.accounts.statement.get(parent_id, statement),
        "carries_from": carries_from,
    }
    if format == "percent":
        if parent_id is not None:
            raise InputError("A percentage can't be part of a total. Choose “Nothing” under Part of.")
        if not values["total_rule"]:
            raise InputError("Percentages can't be added up, so this needs a formula for totals.")
    if carries_from is not None:
        if carries_from not in model.accounts.items or carries_from == account_id:
            raise InputError("Choose another account that this one carries over from.")
        if parent_id is not None or values["month_rule"] or values["total_rule"]:
            raise InputError("An amount that carries over can't be part of a total or have a formula.")
    account_id = _store(plan, account_id, values)
    _check(plan, account_id)
    return account_id


def _store(plan: Plan, account_id: int | None, values: dict) -> int:
    parent = values["parent_id"]
    if parent is not None and parent not in plan.load_model().accounts.items:
        raise InputError("What this is part of doesn't exist any more.")
    try:
        if account_id is not None:
            updated = plan.db.execute(
                """
                UPDATE plan_accounts
                SET name = %(name)s, parent_id = %(parent_id)s, weight = %(weight)s, format = %(format)s,
                    month_rule = %(month_rule)s, total_rule = %(total_rule)s, headline = %(headline)s,
                    statement = %(statement)s, carries_from = %(carries_from)s
                WHERE id = %(id)s AND plan_id = %(plan)s
                RETURNING id
                """,
                values | {"id": account_id, "plan": plan.id},
            )
            if not updated.fetchone():
                raise InputError("That doesn't exist any more.")
            return account_id
        new_id = plan.db.execute(
            """
            INSERT INTO plan_accounts
                (plan_id, name, parent_id, weight, format, month_rule, total_rule, headline, statement,
                 carries_from, position)
            SELECT %(plan)s, %(name)s, %(parent_id)s, %(weight)s, %(format)s, %(month_rule)s, %(total_rule)s,
                   %(headline)s, %(statement)s, %(carries_from)s, coalesce(max(position), 0) + 1
            FROM plan_accounts WHERE plan_id = %(plan)s
            RETURNING id
            """,
            values | {"plan": plan.id},
        ).fetchone()["id"]
    except UniqueViolation:
        raise InputError(f"There's already one named {values['name']}.") from None
    # The first line below an account makes it a total, so its numbers move to that line.
    lines = plan.db.execute("SELECT count(*) AS n FROM plan_accounts WHERE parent_id = %s", (parent,)).fetchone()["n"]
    if lines == 1:
        plan.db.execute("UPDATE plan_cells SET account_id = %s WHERE account_id = %s", (new_id, parent))
    return new_id


def _check(plan: Plan, changed: int) -> None:
    """Look at the result as a whole. An error here takes the change back."""
    model = plan.load_model()
    tree = model.accounts
    if changed not in tree.items:
        raise InputError("Something can't be part of itself.")
    totals = [account for account in tree.items if tree.children.get(account)]
    held = plan.db.execute("SELECT account_id FROM plan_cells WHERE account_id = ANY(%s) LIMIT 1", (totals,)).fetchone()
    if held:
        name = tree.items[held["account_id"]].name
        raise InputError(f"{name} has numbers of its own. Add a new line below it first, and they move there.")
    for total in totals:
        item = tree.items[total]
        if item.month_rule or item.total_rule or item.carries_from is not None:
            raise InputError(f"{item.name} is worked out by a formula or carries over, so nothing can be part of it.")
        if any(tree.items[child].format != item.format for child in tree.children[total]):
            raise InputError(f"Everything in {item.name} has to have the same format.")
    model.check_rules()


def delete_account(plan: Plan, account_id: int) -> None:
    accounts = plan.load_model().accounts
    item = accounts.items.get(account_id)
    if not item:
        raise InputError("That doesn't exist any more.")
    if accounts.children.get(account_id):
        raise InputError(f"{item.name} has lines below it. Move or delete those first.")
    for other in accounts.items.values():
        if other.id != account_id and account_id in accounts_in(other.month_rule) | accounts_in(other.total_rule):
            raise InputError(f"The formula of {other.name} uses {item.name}. Change that first.")
        if other.carries_from == account_id:
            raise InputError(f"{other.name} carries over from {item.name}. Change that first.")
    plan.db.execute("DELETE FROM plan_accounts WHERE id = %s", (account_id,))


def add_scenario(plan: Plan, name: str, base_id: int) -> int:
    base = plan.load_versions().get(base_id)
    if not base or base.kind not in ("budget", "forecast"):
        raise InputError("Start a scenario from the budget or the forecast.")
    try:
        return plan.db.execute(
            "INSERT INTO plan_versions (plan_id, name, kind, base_id) VALUES (%s, %s, 'scenario', %s) RETURNING id",
            (plan.id, read_name(name), base_id),
        ).fetchone()["id"]
    except UniqueViolation:
        raise InputError("There's already a version with that name.") from None


def delete_scenario(plan: Plan, version: Version) -> None:
    if version.kind != "scenario":
        raise InputError("Only scenarios can be deleted.")
    plan.db.execute("DELETE FROM plan_versions WHERE id = %s", (version.id,))
