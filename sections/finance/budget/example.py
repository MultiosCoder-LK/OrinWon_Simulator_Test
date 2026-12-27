"""Invented numbers to try the tool with, made from what a template says about each line."""

from decimal import Decimal

from .cube import YEAR, Cells, Cube, Model
from .templates import Line, Template

CLOSED = 9
WOBBLE = [0.99, 1.01, 0.98, 1.02, 1.00, 1.03, 0.97, 1.01, 0.99, 1.02, 1.00, 0.98]


def example(model: Model, template: Template, closed: int = CLOSED) -> dict[str, Cells]:
    """Cells per kind of version, with actuals for the closed months.

    Accounts that were renamed or removed since the plan was made are left out.
    """
    accounts = {
        item.name: item
        for item in model.accounts.items.values()
        if not model.accounts.children.get(item.id) and not item.month_rule
    }
    budget: Cells = {}
    forecast: Cells = {}
    happened: Cells = {}
    for position, (line, _, _) in enumerate(template.flat(), 1):
        account = accounts.get(line.name)
        if not account or not line.amount:
            continue
        for month in YEAR[:1] if line.carries else YEAR:
            leaf = (account.id, month)
            planned = line.amount * (template.season[month - 1] if line.seasonal else 1)
            expected = planned * line.result
            budget[leaf] = _rounded(line, planned)
            forecast[leaf] = _rounded(line, expected)
            wobble = 1 if line.steady or line.total else WOBBLE[(month + position) % 12]
            happened[leaf] = _rounded(line, expected * wobble, exact=True)

    # Actuals have no monthly formulas, so what those give is filled in as if it was typed.
    # Rates are left out, because in actuals they are worked out.
    cube = Cube(model, happened)
    actual: Cells = {}
    for item in model.accounts.items.values():
        if model.accounts.children.get(item.id) or item.total_rule:
            continue
        for month in YEAR[:closed]:
            value = cube.value(item.id, (month,))
            if value and not (item.carries_from is not None and month > 1):
                actual[item.id, month] = value
    return {"actual": actual, "budget": budget, "forecast": forecast}


def _rounded(line: Line, amount: float, exact: bool = False) -> Decimal:
    if line.total:
        return Decimal(str(round(amount, 4)))
    # Plans are made in round numbers.
    return Decimal(round(amount, -2 if abs(line.amount) >= 3_000 and line.format == "money" and not exact else 0))
