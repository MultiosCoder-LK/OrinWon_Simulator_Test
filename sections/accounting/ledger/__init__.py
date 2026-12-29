"""The accounting system: a double-entry ledger with invoices, bills and statements. See docs/accounting.md."""

from sections.accounting import section

from .access import AREAS, RULES
from .routes import make_routes

section.screen(
    "Accounting system",
    "Journals, invoices, bills and payments in one ledger, with statements you can click through.",
    tags=["general ledger", "journal", "invoice", "bill", "vendor", "customer", "balance sheet", "erp"],
    screen="ledger",
    routes=make_routes,
    areas=AREAS,
    rules=RULES,
)
