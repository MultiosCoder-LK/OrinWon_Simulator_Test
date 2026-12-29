"""The tabs that a user group can be given, and what each address needs."""

from orinwon.access import Level
from orinwon.pages import Area, Rule

AREAS = {
    "expenses": Area("Expense reports"),
    "trips": Area("Trips"),
    "payable": Area("Accounts Payable approval"),
    "setup": Area("Setup"),
}

RULES = [
    Rule("GET", "/setup", Level.READ, ("setup",)),
    Rule("POST", "/setup(/.+)?", Level.FULL, ("setup",)),
    # Everyone who can open it has their own trips and reports, and a manager those of their people.
    # forms.Viewer decides which ones, for each call.
    Rule("*", "/(basics|home|forms|expenses|expenses-move|costs|files|approvals)(/.+)?", Level.OWN),
]
