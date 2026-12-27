"""What the screens show, worked out from the cube."""

from decimal import Decimal

from .cube import YEAR, Account, Cube, Months, Planner, Tree

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
QUARTERS = [YEAR[start : start + 3] for start in range(0, 12, 3)]


def grid(planner: Planner, base: Planner | None, by: str, year: int, statement: str) -> dict:
    """One row per account. `base` is what a scenario is compared with."""
    if by == "quarter":
        columns = [(f"Q{number}", months) for number, months in enumerate(QUARTERS, 1)]
    else:
        columns = [(name, (month,)) for month, name in enumerate(MONTHS, 1)]
    columns.append((str(year), YEAR))
    cube, accounts = planner.cube, planner.cube.model.accounts

    def changed(account: int, months: Months) -> bool:
        return base is not None and cube.value(account, months) != base.cube.value(account, months)

    return {
        "is_empty": planner.is_empty(statement),
        "columns": [
            {"label": label, "months": months, "closed": bool(planner.closed.issuperset(months))}
            for label, months in columns
        ],
        "rows": [
            _describe(accounts, account)
            | {
                "values": [_number(cube.value(account.id, months)) for _, months in columns],
                "locked": [planner.why_locked(account.id, months) for _, months in columns],
                "changed": [changed(account.id, months) for _, months in columns],
            }
            for account in on_statement(accounts, statement)
        ],
    }


def headlines(cube: Cube, reference: Cube | None, statement: str) -> list[dict]:
    return [
        {
            "label": account.name,
            "format": account.format,
            "good": good_direction(cube.model.accounts, account),
            "value": _number(cube.value(account.id, YEAR)),
            "reference": _number(reference.value(account.id, YEAR)) if reference else None,
        }
        for account in on_statement(cube.model.accounts, statement)
        if account.headline
    ]


def comparison(sides: list[tuple[Cube, int | None]], months: Months, statement: str) -> list[dict]:
    """Two versions side by side. The number with a cube is its closed months when it holds actuals."""
    accounts = sides[0][0].model.accounts
    return [
        _describe(accounts, account)
        | {
            "good": good_direction(accounts, account),
            "values": [_number(cube.value(account.id, months)) for cube, _ in sides],
            "monthly": [_monthly(cube, closed, account.id) for cube, closed in sides],
        }
        for account in on_statement(accounts, statement)
    ]


def on_statement(accounts: Tree, statement: str) -> list[Account]:
    return [account for account in accounts.items.values() if accounts.statement[account.id] == statement]


def good_direction(accounts: Tree, account: Account) -> int:
    """1 when a higher number is good for the result, -1 when it is bad, 0 when it is neither."""
    if account.format == "percent" and not account.month_rule:
        return 0
    direction, item = 1, account
    while item.parent_id is not None:
        direction *= item.weight
        item = accounts.items[item.parent_id]
    return direction


def _monthly(cube: Cube, closed: int | None, account: int) -> list[float | None]:
    values = [_number(cube.value(account, (month,))) for month in YEAR]
    if closed is None:
        return values
    # Months without actuals yet are missing, not zero.
    known = {month for _, month in cube.cells}
    return [value if month <= closed or month in known else None for month, value in zip(YEAR, values, strict=True)]


def _describe(accounts: Tree, account: Account) -> dict:
    return {
        "id": account.id,
        "name": account.name,
        "parent": account.parent_id,
        "depth": accounts.depth[account.id],
        "is_total": bool(accounts.children.get(account.id)),
        "subtracts": account.parent_id is not None and account.weight < 0,
        "format": account.format,
    }


def _number(value: Decimal | None) -> float | None:
    return None if value is None else round(float(value), 6)
