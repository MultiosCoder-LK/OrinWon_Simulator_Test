"""The paycheck and tax calculator, which works a paycheck out as Payroll does. See docs/payroll.md."""

from sections.payroll import section

from .routes import make_routes

section.screen(
    "Paycheck and tax calculator",
    "See your take-home pay for a salary or hourly pay, with each tax listed.",
    tags=["salary", "hourly", "income", "withholding", "take-home", "net pay", "what if", "w-4", "bonus"],
    screen="calculator",
    routes=make_routes,
)
