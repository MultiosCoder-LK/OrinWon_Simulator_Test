"""Travel and expense: trips, expense reports and their approval. See docs/travel-and-expense.md."""

from sections.travel import section

from .access import AREAS, RULES
from .routes import make_routes

section.screen(
    "Travel & Expense",
    "Get trips approved, report what you spent, and approve what others ask for.",
    tags=[
        "trip", "flight", "airfare", "hotel", "quote", "expense report", "receipt", "mileage", "per mile", "reimbursement",
        "approval", "approve", "company card", "meals", "taxi", "concur",
    ],
    screen="travel",
    routes=make_routes,
    areas=AREAS,
    rules=RULES,
    own=True,
)  # fmt: skip
