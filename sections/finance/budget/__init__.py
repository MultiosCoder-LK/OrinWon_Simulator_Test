"""Budgeting and forecasting. See docs/budget-and-forecast.md."""

from sections.finance import section

from .access import AREAS, RULES
from .routes import make_routes

section.screen(
    "Budget and forecast",
    "Plan income and costs by month, try what-if scenarios, and compare the plan with what happened.",
    tags=["planning", "what-if", "scenario", "actuals", "variance"],
    screen="budget",
    routes=make_routes,
    areas=AREAS,
    rules=RULES,
)
