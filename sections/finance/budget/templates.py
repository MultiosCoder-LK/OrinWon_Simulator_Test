"""Ready-made setups to start a plan from, each with example numbers for something made up.

To add one, write another Template and put it in TEMPLATES.
"""

from collections.abc import Iterator
from dataclasses import dataclass


@dataclass(frozen=True)
class Line:
    """An account. `month` and `total` are its formulas, with other accounts' names in brackets."""

    name: str
    amount: float = 0  # The example budget for an average month.
    below: tuple["Line", ...] = ()
    weight: int = 1
    format: str = "money"
    month: str = ""
    total: str = ""
    headline: bool = False
    seasonal: bool = False  # Whether the example follows the template's season.
    result: float = 1  # How the example's actuals turned out against its budget.
    carries: str = ""  # For a balance: the account it takes over from a month earlier.
    steady: bool = False  # The same in every month of the example's actuals.


# How each month compares with an average one.
SEASON = (0.88, 0.90, 0.97, 0.96, 1.00, 1.03, 0.95, 0.94, 1.04, 1.08, 1.12, 1.13)
HOLIDAYS = (0.82, 0.80, 0.86, 0.87, 0.92, 0.90, 0.88, 0.92, 0.97, 1.04, 1.48, 1.54)
GROWTH = (0.80, 0.83, 0.87, 0.90, 0.94, 0.98, 1.01, 1.05, 1.09, 1.13, 1.18, 1.22)


@dataclass(frozen=True)
class Template:
    key: str
    name: str
    summary: str
    lines: tuple[Line, ...]
    cash: tuple[Line, ...]  # The cash flow statement.
    season: tuple[float, ...] = SEASON

    def flat(self) -> Iterator[tuple[Line, str | None, str]]:
        """Every line with the name of the line it is part of and its statement, from top to bottom."""

        def walk(lines: tuple[Line, ...], parent: str | None, statement: str) -> Iterator[tuple[Line, str | None, str]]:
            for line in lines:
                yield line, parent, statement
                yield from walk(line.below, line.name, statement)

        yield from walk(self.lines, None, "income")
        yield from walk(self.cash, None, "cash")


def ratio(name: str, rule: str, headline: bool = False) -> Line:
    """Worked out everywhere, such as a margin."""
    return Line(name, format="percent", month=rule, total=rule, headline=headline)


def rate(name: str, amount: float, total: str, format: str = "percent", **more) -> Line:
    """Typed in, but worked out for totals and actuals."""
    return Line(name, amount, total=total, format=format, **more)


def operating_income(
    revenue: tuple[Line, ...], costs: Line, expenses: tuple[Line, ...], show_gross: bool = False
) -> Line:
    gross = (Line("Revenue", below=revenue, headline=True), costs)
    return Line(
        "Operating income",
        headline=True,
        below=(
            Line("Gross profit", below=gross, headline=show_gross),
            Line("Operating expenses", below=expenses, weight=-1, headline=True),
        ),
    )


def everywhere(name: str, rule: str, headline: bool = False) -> Line:
    """An amount that is worked out in actuals too."""
    return Line(name, month=rule, total=rule, headline=headline)


def balances(opening: float) -> tuple[Line, ...]:
    return (
        Line("Cash at the start", opening, carries="Cash at the end", steady=True),
        everywhere("Cash at the end", "[Cash at the start] + [Change in cash]", headline=True),
    )


def business_cash(scale: float, opening: float) -> tuple[Line, ...]:
    """What makes cash differ from operating income. `scale` sets the size of the example."""

    def line(name: str, amount: float, weight: int = 1, **more) -> Line:
        return Line(name, round(amount * scale), weight=weight, **more)

    operations = (
        everywhere("Cash from operating income", "[Operating income]"),
        line("Increase in unpaid customer invoices", 4_000, -1, seasonal=True, result=1.2),
        line("Increase in stock", 2_500, -1, seasonal=True),
        line("Increase in unpaid bills", 3_000, seasonal=True, result=0.9),
        line("Interest paid", 900, -1, steady=True),
        line("Income taxes paid", 4_200, -1, steady=True),
    )
    investing = (line("Equipment sold", 0), line("Equipment bought", 5_000, -1, result=1.1))
    financing = (
        line("Loans received", 0),
        line("Loans paid back", 2_500, -1, steady=True),
        line("Paid in by owners", 0),
        line("Paid out to owners", 3_000, -1, steady=True),
    )
    parts = (
        Line("Cash from operations", below=operations, headline=True),
        Line("Cash from investing", below=investing),
        Line("Cash from financing", below=financing),
    )
    return (Line("Change in cash", below=parts, headline=True), *balances(opening))


GROSS_MARGIN = ratio("Gross margin", "[Gross profit] / [Revenue]")
OPERATING_MARGIN = ratio("Operating margin", "[Operating income] / [Revenue]", headline=True)

# The first plan was set up by database/003 and 006, with these same accounts.
COMPANY = Template(
    "company",
    "General company",
    "Sells products and services. Payroll taxes follow salaries.",
    (
        operating_income(
            (
                Line("Product sales", 310_000, seasonal=True, result=1.04),
                Line("Service revenue", 96_000, seasonal=True, result=0.95),
                Line("Other revenue", 6_000),
            ),
            Line(
                "Cost of sales",
                weight=-1,
                below=(
                    Line("Materials", 88_000, seasonal=True, result=1.07),
                    Line("Delivery and hosting", 35_000, seasonal=True),
                ),
            ),
            (
                Line(
                    "People",
                    below=(
                        Line("Salaries", 167_000, steady=True),
                        Line("Payroll taxes", month="[Salaries] * [Payroll tax rate]"),
                        Line("Benefits", 24_900, steady=True),
                    ),
                ),
                Line("Advertising", 24_000, seasonal=True, result=1.11),
                Line("Software", 13_800),
                Line("Rent and utilities", 15_500),
                Line("Travel", 4_800, result=0.82),
                Line("Professional fees", 5_000),
            ),
            show_gross=True,
        ),
        GROSS_MARGIN,
        OPERATING_MARGIN,
        rate("Payroll tax rate", 0.0765, "[Payroll taxes] / [Salaries]"),
    ),
    business_cash(1, 180_000),
)

STORE = Template(
    "store",
    "Online store",
    "Sales come from orders times the average order. Product costs, refunds and payment fees follow sales.",
    (
        operating_income(
            (
                Line("Online sales", month="[Orders] * [Average order]"),
                Line("Shipping charged", 3_600, seasonal=True),
                Line("Refunds", month="[Online sales] * [Refund rate]", weight=-1),
            ),
            Line(
                "Cost of sales",
                weight=-1,
                below=(
                    Line("Product costs", month="[Online sales] * [Product cost rate]"),
                    Line("Shipping and packaging", 9_800, seasonal=True, result=1.06),
                    Line("Payment fees", month="[Online sales] * [Payment fee rate]"),
                ),
            ),
            (
                Line("Advertising", 14_500, seasonal=True, result=1.09),
                Line("Pay", 18_000, steady=True),
                Line("Store software", 1_250, steady=True),
                Line("Storage", 2_400, steady=True),
                Line("Other expenses", 1_100),
            ),
        ),
        GROSS_MARGIN,
        OPERATING_MARGIN,
        Line("Orders", 1_850, format="number", headline=True, seasonal=True, result=1.05),
        rate("Average order", 64, "[Online sales] / [Orders]", "money", result=0.98),
        rate("Product cost rate", 0.42, "[Product costs] / [Online sales]"),
        rate("Payment fee rate", 0.029, "[Payment fees] / [Online sales]"),
        rate("Refund rate", 0.04, "[Refunds] / [Online sales]", result=1.1),
    ),
    business_cash(0.7, 60_000),
    HOLIDAYS,
)

SERVICES = Template(
    "services",
    "Professional services",
    "For a firm that bills its time. Fees come from billable hours times the hourly rate.",
    (
        operating_income(
            (
                Line("Hourly fees", month="[Billable hours] * [Hourly rate]"),
                Line("Fixed-price projects", 22_000, result=1.08),
            ),
            Line(
                "Cost of services",
                weight=-1,
                below=(
                    Line("Consultant pay", 62_000, steady=True),
                    Line("Subcontractors", 9_000, result=1.12),
                    Line("Project expenses", 2_600),
                ),
            ),
            (
                Line("Office pay", 14_500, steady=True),
                Line("Rent and utilities", 5_200),
                Line("Software", 2_300),
                Line("Marketing", 3_000, result=0.9),
                Line("Insurance and legal", 1_900, steady=True),
            ),
        ),
        GROSS_MARGIN,
        OPERATING_MARGIN,
        Line("Billable hours", 760, format="number", seasonal=True, result=0.96),
        Line("Available hours", 1_050, format="number", steady=True),
        ratio("Share of hours billed", "[Billable hours] / [Available hours]", headline=True),
        rate("Hourly rate", 145, "[Hourly fees] / [Billable hours]", "money"),
    ),
    business_cash(0.8, 95_000),
)

SUBSCRIPTIONS = Template(
    "subscriptions",
    "Software subscriptions",
    "Revenue comes from customers times the monthly price. Hosting and payment fees follow along.",
    (
        operating_income(
            (
                Line("Subscriptions", month="[Customer months] * [Monthly price]"),
                Line("Setup and training", 6_500, result=0.92),
            ),
            Line(
                "Cost of service",
                weight=-1,
                below=(
                    Line("Hosting", month="[Customer months] * [Hosting per customer]"),
                    Line("Customer support", 13_000, steady=True),
                    Line("Payment fees", month="[Subscriptions] * [Payment fee rate]"),
                ),
            ),
            (
                Line("Product and engineering", 58_000, steady=True),
                Line("Sales and marketing", 31_000, result=1.07),
                Line("Administration", 16_500),
            ),
        ),
        GROSS_MARGIN,
        OPERATING_MARGIN,
        # A year adds up its months, so this isn't called just "Customers".
        Line("Customer months", 3_200, format="number", headline=True, seasonal=True, result=1.03),
        rate("Monthly price", 49, "[Subscriptions] / [Customer months]", "money"),
        rate("Hosting per customer", 5, "[Hosting] / [Customer months]", "money", result=1.04),
        rate("Payment fee rate", 0.029, "[Payment fees] / [Subscriptions]"),
    ),
    business_cash(0.8, 140_000),
    GROWTH,
)

HOUSEHOLD = Template(
    "household",
    "Household",
    "Income, spending and what is left over each month.",
    (
        Line(
            "Money left over",
            headline=True,
            below=(
                Line(
                    "Income",
                    headline=True,
                    below=(Line("Take-home pay", 6_800, steady=True), Line("Other income", 250, result=1.1)),
                ),
                Line(
                    "Spending",
                    weight=-1,
                    headline=True,
                    below=(
                        Line(
                            "Home",
                            below=(
                                Line("Rent or mortgage", 2_100, steady=True),
                                Line("Utilities", 260, result=1.05),
                                Line("Phone and internet", 140, steady=True),
                                Line("Home insurance", 95, steady=True),
                            ),
                        ),
                        Line(
                            "Everyday",
                            below=(
                                Line("Groceries", 780, result=1.06),
                                Line("Transport", 420),
                                Line("Health", 230, result=0.9),
                                Line("Eating out", 310, result=1.18),
                                Line("Shopping and fun", 360),
                            ),
                        ),
                        Line("Travel", 300, seasonal=True),
                        Line("Loan payments", 450, steady=True),
                    ),
                ),
            ),
        ),
        ratio("Share of income left", "[Money left over] / [Income]", headline=True),
    ),
    (
        Line(
            "Change in cash",
            headline=True,
            below=(
                everywhere("Cash from money left over", "[Money left over]"),
                Line("Taken out of savings"),
                Line("Moved to savings", 900, weight=-1, steady=True),
                Line("Money borrowed"),
            ),
        ),
        *balances(4_200),
    ),
    (0.3, 0.4, 0.8, 0.9, 0.8, 1.7, 2.3, 1.6, 0.5, 0.5, 0.8, 1.4),
)

BLANK = Template(
    "blank",
    "Start from scratch",
    "Only income, costs and the result. Add your own accounts and formulas.",
    (
        Line(
            "Result",
            headline=True,
            below=(
                Line("Income", 10_000, seasonal=True, headline=True),
                Line("Costs", 7_000, weight=-1, headline=True),
            ),
        ),
    ),
    (
        Line(
            "Change in cash",
            headline=True,
            below=(
                everywhere("Cash from the result", "[Result]"),
                Line("Other cash in"),
                Line("Other cash out", 500, weight=-1),
            ),
        ),
        *balances(20_000),
    ),
)

TEMPLATES = {t.key: t for t in (COMPANY, STORE, SERVICES, SUBSCRIPTIONS, HOUSEHOLD, BLANK)}
