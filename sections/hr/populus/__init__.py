"""Populus: the HR record of every employee, which timekeeping and payroll work from. See docs/populus.md."""

from sections.hr import section

from .access import AREAS, RULES
from .routes import make_routes

section.screen(
    "Populus",
    "Everyone who works here: their job, pay, benefits, time off, tax forms and history.",
    tags=[
        "hcm", "employee", "people", "hire", "manager", "organization", "address", "salary", "pay grade", "union", "sca",
        "service contract act", "w-4", "i-9", "tax forms", "documents", "location", "part time", "full time", "months worked",
    ],
    screen="people",
    routes=make_routes,
    areas=AREAS,
    rules=RULES,
    own=True,
)  # fmt: skip
