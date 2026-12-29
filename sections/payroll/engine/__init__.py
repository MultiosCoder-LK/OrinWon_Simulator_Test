"""Timekeeping and payroll, which post to the accounting system. See docs/payroll.md."""

from sections.payroll import section

from .access import PAY_AREAS, RULES, TIME_AREAS
from .routes import make_routes

section.screen(
    "Timekeeping",
    "Punch in and out, approve timecards, and export labor to the ledger.",
    tags=["time clock", "timecard", "timesheet", "hours", "overtime", "labor account", "attendance"],
    screen="time",
    routes=make_routes,
    areas=TIME_AREAS,
    rules=RULES,
    own=True,
)
section.screen(
    "Payroll",
    "Pay runs with taxes, deductions and contributions, posted to the ledger.",
    tags=["paycheck", "pay run", "salary", "wages", "withholding", "401k", "benefits", "pay statement"],
    screen="payroll",
    routes=make_routes,
    areas=PAY_AREAS,
    rules=RULES,
    own=True,
)
