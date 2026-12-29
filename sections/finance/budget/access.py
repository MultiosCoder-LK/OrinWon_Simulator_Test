"""The tabs of the budget that a user group can be given, and what each address needs."""

from orinwon.access import Level
from orinwon.pages import Area, Rule

AREAS = {"numbers": Area("Plan numbers"), "setup": Area("Plans, accounts and closed months")}
READ, FULL = Level.READ, Level.FULL
# What Accounting has, for bringing actuals in.
BOOKS = "accounting/accounting-system/reports"
PLAN = r"/plans/[^/]+"

RULES = [
    Rule("GET", "/plans", READ),
    Rule("GET", f"{PLAN}/model", READ),
    Rule("GET", f"{PLAN}/(grid|compare|export|accounting)", READ, ("numbers",)),
    Rule("POST", f"{PLAN}/(cells|fill|undo|example|import|import/read|accounting|scenarios|scenarios/.+)", FULL, ("numbers",)),
    Rule("POST", f"/plans|{PLAN}/(rename|delete|closed-months|clear|accounts|accounts/.+)", FULL, ("setup",)),
]
