"""The reporting tool: dashboards over the data of every section, with a formula language like DAX. See docs/reporting.md."""

from sections.reporting import section

from .access import AREAS, RULES
from .routes import make_routes

section.screen(
    "Reporting tool",
    "Build dashboards from the data of every section, with your own formulas.",
    tags=[
        "power bi", "dashboard", "chart", "graph", "csv", "excel", "export", "dax", "measure", "calculated column", "function", "formula",
        "table", "matrix", "slicer", "kpi", "analytics",
    ],
    screen="reports",
    routes=make_routes,
    areas=AREAS,
    rules=RULES,
)  # fmt: skip
