"""The tabs of the accounting system that a user group can be given, and what each address needs."""

from orinwon.access import Level, PageAccess
from orinwon.pages import Area, Rule

AREAS = {
    "home": Area("Overview"),
    "journals": Area("Journal entries", "Transactions"),
    "invoices": Area("Invoices", "Transactions"),
    "payments": Area("Customer payments", "Transactions"),
    "bills": Area("Bills", "Transactions"),
    "bill-payments": Area("Bill payments", "Transactions"),
    "customers": Area("Customers", "Lists"),
    "vendors": Area("Vendors", "Lists"),
    "accounts": Area("Chart of accounts", "Lists"),
    "types": Area("Account types", "Lists"),
    "1099s": Area("Vendor 1099s"),
    "reconcile": Area("Reconcile"),
    "reports": Area("Reports"),
    "setup": Area("Setup"),
}
# Which tab each kind of transaction and party is in.
KINDS = {"journal": "journals", "invoice": "invoices", "payment": "payments", "bill": "bills", "bill_payment": "bill-payments"}
PARTIES = {"customer": "customers", "vendor": "vendors"}

READ, FULL = Level.READ, Level.FULL
BOOKS = tuple(KINDS.values())

RULES = [
    Rule("GET", "/basics", READ),
    Rule("GET", "/home", READ, ("home",)),
    # These find only what is in the tabs that someone can open.
    Rule("GET", "/search", READ),
    Rule("GET", "/transactions(-export)?", READ, BOOKS),
    Rule("GET", "/transactions/[^/]+", READ, BOOKS),
    Rule("POST", "/transactions/[^/]+/void", FULL, BOOKS),
    Rule("GET", "/unpaid", READ, BOOKS),
    *(Rule("POST", f"/(entries|payments)/{kind}", FULL, (area,)) for kind, area in KINDS.items()),
    Rule("POST", "/journal/read", FULL, ("journals",)),
    Rule("POST", "/parties(/.+)?", FULL, tuple(PARTIES.values())),
    Rule("GET", "/parties/[^/]+/tax", READ, ("vendors", "1099s")),
    Rule("GET", "/1099.*", READ, ("1099s",)),
    Rule("POST", "/1099.*", FULL, ("1099s",)),
    Rule("GET", "/register(/export)?", READ, ("reports", "accounts")),
    Rule("GET", "/(reports/.+|cash)", READ, ("reports",)),
    # Reopening undoes what was checked, as reopening closed months does.
    Rule("POST", "/reconciliations/[^/]+/reopen", FULL, ("setup",)),
    Rule("GET", "/reconcil.+", READ, ("reconcile",)),
    Rule("POST", "/reconcil.+", FULL, ("reconcile",)),
    Rule("POST", "/accounts(/.+)?", FULL, ("accounts",)),
    Rule("POST", "/types(/.+)?", FULL, ("types",)),
    Rule("POST", "/settings", FULL, ("setup",)),
    # The example has every kind of transaction, customers and vendors.
    Rule("POST", "/example(/remove)?", FULL, ("journals",)),
]


def kinds(access: PageAccess) -> list[str]:
    """The kinds of transaction that they can see."""
    return [kind for kind, area in KINDS.items() if access.may(READ, area)]


def party_kinds(access: PageAccess) -> list[str]:
    """Whose names they need: a bill can't be read or written without its vendor."""
    needs = {"customer": ("customers", "invoices", "payments", "journals"), "vendor": ("vendors", "bills", "bill-payments", "journals")}
    return [kind for kind, areas in needs.items() if access.may(READ, *areas)]
