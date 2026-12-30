"""Measures, functions and reports that come with the tool. Nobody can change them, and anyone can copy them."""

from typing import Any

from .formulas import CustomField


def _measure(id: str, table: str, name: str, about: str, formula: str, format: str = "") -> CustomField:
    return CustomField(f"#{id}", "measure", name, formula, table, format, about, ready=True)


def _function(id: str, name: str, about: str, formula: str, *inputs: tuple[str, str], format: str = "") -> CustomField:
    return CustomField(f"#{id}", "function", name, formula, "", format, about, inputs, ready=True)


def _group(name: str) -> str:
    return f'CALCULATE(SUM(Ledger[Amount]), KEEPFILTERS(Accounts[Group] = "{name}"))'


FIELDS = [
    # Accounting
    _measure("revenue", "Ledger", "Revenue", "What was sold: all income accounts", _group("Income")),
    _measure("cost-of-sales", "Ledger", "Cost of sales", "What the things and hours that were sold cost", _group("Cost of sales")),
    _measure("operating-expenses", "Ledger", "Operating expenses", "What running the company costs", _group("Operating expenses")),
    _measure("gross-profit", "Ledger", "Gross profit", "Revenue without the cost of sales", "[Revenue] - [Cost of sales]"),
    _measure("gross-margin", "Ledger", "Gross margin", "How much of the revenue is gross profit", "DIVIDE([Gross profit], [Revenue])", "percent"),
    _measure("net-income", "Ledger", "Net income", "All income without all costs, as on the income statement", "SUM(Ledger[Profit effect])"),
    _measure("net-margin", "Ledger", "Net margin", "How much of the revenue is left in the end", "DIVIDE([Net income], [Revenue])", "percent"),
    _measure("revenue-ytd", "Ledger", "Revenue, year to date", "Since January 1", "TOTALYTD([Revenue], 'Date'[Date])"),
    _measure("revenue-last-year", "Ledger", "Revenue a year earlier", "The same days, one year before", "LastYear([Revenue])"),
    _measure("revenue-growth", "Ledger", "Revenue growth", "Against the same days a year earlier", "Growth([Revenue], [Revenue a year earlier])", "percent"),
    _measure(
        "cash", "Ledger", "Cash", "What the bank accounts have at the end of the period",
        """VAR last = MIN(MAX('Date'[Date]), TODAY())
RETURN
IF(
    MIN('Date'[Date]) <= TODAY(),
    CALCULATE(
        SUM(Ledger[Amount]),
        KEEPFILTERS(Accounts[Type] = "Bank"),
        FILTER(ALL('Date'), 'Date'[Date] <= last)
    )
)""",
    ),
    _measure("owed-by-customers", "Invoices", "Customers owe", "What is open on invoices today", "SUM(Invoices[Open balance])"),
    _measure(
        "overdue", "Invoices", "Overdue from customers", "What is open on invoices past their due date",
        'CALCULATE(SUM(Invoices[Open balance]), KEEPFILTERS(Invoices[Status] = "Overdue"))',
    ),
    _measure("owed-to-vendors", "Bills", "You owe vendors", "What is open on bills today", "SUM(Bills[Open balance])"),
    # Time and pay
    _measure("hours-worked", "Hours", "Hours worked", "Without time off", 'CALCULATE(SUM(Hours[Hours]), KEEPFILTERS(Hours[Kind] = "Worked"))'),
    _measure("time-off", "Hours", "Hours of time off", "PTO, sick leave, holidays and so on", 'CALCULATE(SUM(Hours[Hours]), KEEPFILTERS(Hours[Kind] = "Time off"))'),
    _measure(
        "direct-share", "Hours", "Direct share of hours", "How much of the hours worked went to direct labor accounts",
        "DIVIDE(CALCULATE([Hours worked], KEEPFILTERS('Labor Accounts'[Kind] = \"Direct\")), [Hours worked])", "percent",
    ),
    _measure("labor-cost", "Paycheck Lines", "Labor cost", "Pay with the employer's taxes and contributions, by pay day", "SUM('Paycheck Lines'[Company cost])"),
    _measure("labor-cost-per-hour", "Paycheck Lines", "Labor cost per hour", "For people whose hours are on timecards",
             "DIVIDE(SUMX(FILTER(Employees, [Hours worked] > 0), [Labor cost]), [Hours worked])", "money"),
    _measure(
        "headcount", "Employees", "Headcount", "People who work here at the end of the period",
        """VAR last = MIN(MAX('Date'[Date]), TODAY())
RETURN
IF(
    MIN('Date'[Date]) <= TODAY(),
    COUNTROWS(FILTER(
        Employees,
        Employees[Hire date] <= last && (ISBLANK(Employees[Last day]) || Employees[Last day] >= last)
    ))
)""",
    ),
    # Budget
    _measure("actual", "Budget", "Actual", "What really happened, as in Budgeting", 'CALCULATE(SUM(Budget[Amount]), KEEPFILTERS(Budget[Version kind] = "Actual"))'),
    _measure("budgeted", "Budget", "Budgeted", "What the budget has", 'CALCULATE(SUM(Budget[Amount]), KEEPFILTERS(Budget[Version kind] = "Budget"))'),
    _measure("forecast", "Budget", "Forecast", "What the forecast has", 'CALCULATE(SUM(Budget[Amount]), KEEPFILTERS(Budget[Version kind] = "Forecast"))'),
    _measure(
        "budgeted-to-date", "Budget", "Budgeted to date", "The budget for the months that have actuals",
        """CALCULATE(
    [Budgeted],
    KEEPFILTERS(FILTER(
        ALL('Date'[Month start]),
        CALCULATE(
            COUNTROWS(Budget),
            REMOVEFILTERS(Budget[Line], Budget[Part of], Budget[Group], Budget[Version]),
            Budget[Version kind] = "Actual"
        ) > 0
    ))
)""",
    ),
    _measure("over-budget", "Budget", "Above budget", "Actual without what was budgeted for the same months", "[Actual] - [Budgeted to date]"),
    _measure("over-budget-share", "Budget", "Above budget, percent", "As a share of the budget", "Growth([Actual], [Budgeted to date])", "percent"),
    # Travel
    _measure("travel-spend", "Expenses", "Travel spend", "All expenses that people entered", "SUM(Expenses[Amount])"),
    # Functions
    _function("f-growth", "Growth", "How much larger one number is than another, as a share", "DIVIDE(now - before, ABS(before))",
              ("now", "value"), ("before", "value"), format="percent"),
    _function("f-last-year", "LastYear", "Something for the same days a year earlier", "CALCULATE(what, SAMEPERIODLASTYEAR('Date'[Date]))", ("what", "expression")),
    _function("f-share", "ShareOf", "Something as a share of what it is for all values of a column. ShareOf([Revenue], Accounts[Name])",
              "DIVIDE(what, CALCULATE(what, ALLSELECTED(among)))", ("what", "expression"), ("among", "expression"), format="percent"),
    _function("f-rolling", "RollingMonths", "Something for the last months up to the end of the period. RollingMonths([Revenue], 12)",
              "CALCULATE(what, DATESINPERIOD('Date'[Date], MAX('Date'[Date]), -months, MONTH))", ("what", "expression"), ("months", "value")),
]  # fmt: skip


def _visual(id: str, kind: str, title: str, box: tuple[int, int, int, int], *values: str | dict, **more: Any) -> dict[str, Any]:
    x, y, w, h = box
    return {
        "id": id, "kind": kind, "title": title, "x": x, "y": y, "w": w, "h": h,
        "values": [value if isinstance(value, dict) else {"field": value} for value in values], **more,
    }  # fmt: skip


def _in(field: str, *values: object) -> dict[str, Any]:
    return {"field": field, "op": "in", "values": list(values)}


def _period(text: str, field: str = "Date[Date]") -> dict[str, Any]:
    return {"field": field, "op": "period", "text": text}


MONTH, CUSTOMER = "Date[Month start]", "Customers and Vendors[Name]"
BY_VALUE = {"by": "value", "index": 0, "down": True}

REPORTS: dict[str, dict[str, Any]] = {
    "overview": {
        "name": "Business overview",
        "summary": "Revenue, costs, profit and cash this year, and who buys the most.",
        "tables": ("Ledger", "Accounts"),
        "definition": {
            "filters": [_period("this year")],
            "pages": [{"id": "p1", "name": "Overview", "filters": [], "visuals": [
                _visual("a", "card", "", (0, 0, 6, 3), "#revenue"),
                _visual("b", "card", "", (6, 0, 6, 3), "#gross-margin"),
                _visual("c", "card", "", (12, 0, 6, 3), "#net-income"),
                _visual("d", "card", "", (18, 0, 6, 3), "#cash"),
                _visual("e", "column", "Revenue and costs by month", (0, 3, 16, 8), "#revenue", "#cost-of-sales", "#operating-expenses", groups=[MONTH]),
                _visual("f", "bar", "Revenue by customer", (16, 3, 8, 8), "#revenue", groups=[CUSTOMER], sort=BY_VALUE, limit=8,
                        filters=[{"field": "Customers and Vendors[Kind]", "op": "in", "values": ["Customer"]}]),
                _visual("g", "line", "Cash at the end of the month", (0, 11, 12, 8), "#cash", groups=[MONTH]),
                _visual("h", "bar", "Largest operating expenses", (12, 11, 12, 8), "#operating-expenses", groups=["Accounts[Name]"], sort=BY_VALUE, limit=8),
            ]}],
        },
    },
    "profit": {
        "name": "Profit and loss by month",
        "summary": "Every income and cost account by month, with totals.",
        "tables": ("Ledger", "Accounts"),
        "definition": {
            "filters": [],
            "pages": [{"id": "p1", "name": "Profit and loss", "filters": [_in("Accounts[Statement]", "Income statement")], "visuals": [
                _visual("a", "slicer", "Year", (0, 0, 6, 2), groups=["Date[Year]"], options={"style": "buttons"}),
                _visual("b", "matrix", "Effect on profit", (0, 2, 24, 14), "Ledger[Profit effect]",
                        groups=["Accounts[Group]", "Accounts[Name]"], series="Date[Year and month]", options={"totals": True}),
            ]}],
        },
    },
    "customers": {
        "name": "Customers and invoices",
        "summary": "What customers owe, what is late, and whom to call.",
        "tables": ("Invoices", "Customers and Vendors"),
        "definition": {
            "filters": [],
            "pages": [{"id": "p1", "name": "Invoices", "filters": [], "visuals": [
                _visual("a", "card", "", (0, 0, 8, 3), "#owed-by-customers"),
                _visual("b", "card", "", (8, 0, 8, 3), "#overdue"),
                _visual("c", "card", "Billed this year", (16, 0, 8, 3), "Invoices[Total]", filters=[_period("this year")]),
                _visual("d", "stacked-column", "Billed by month", (0, 3, 14, 8), "Invoices[Total]", groups=[MONTH], series="Invoices[Status]"),
                _visual("e", "bar", "Open balance by customer", (14, 3, 10, 8), "Invoices[Open balance]", groups=[CUSTOMER], sort=BY_VALUE, limit=10,
                        filters=[{"field": "Invoices[Open balance]", "op": "compare", "sign": ">", "low": 0}]),
                _visual("f", "table", "Open invoices", (0, 11, 24, 9), "Invoices[Total]", "Invoices[Open balance]", {"field": "Invoices[Days overdue]", "agg": "max", "name": "Days overdue"},
                        groups=["Invoices[Number]", CUSTOMER, "Invoices[Due date]", "Invoices[Status]"],
                        filters=[_in("Invoices[Status]", "Open", "Partly paid", "Overdue")], sort={"by": "group", "index": 2, "down": False}, options={"totals": True}),
            ]}],
        },
    },
    "labor": {
        "name": "Labor cost and hours",
        "summary": "What people cost by month, where their hours go, and time off.",
        "tables": ("Paycheck Lines", "Hours", "Employees", "Labor Accounts"),
        "definition": {
            "filters": [_period("this year")],
            "pages": [
                {"id": "p1", "name": "Cost", "filters": [], "visuals": [
                    _visual("a", "card", "", (0, 0, 6, 3), "#labor-cost"),
                    _visual("b", "card", "", (6, 0, 6, 3), "#hours-worked"),
                    _visual("c", "card", "", (12, 0, 6, 3), "#labor-cost-per-hour"),
                    _visual("d", "card", "", (18, 0, 6, 3), "#direct-share"),
                    _visual("e", "stacked-column", "Labor cost by month", (0, 3, 14, 8), "#labor-cost", groups=[MONTH], series="Paycheck Lines[Part]"),
                    _visual("f", "bar", "Labor cost by account", (14, 3, 10, 8), "#labor-cost", groups=["Labor Accounts[Name]"], sort=BY_VALUE),
                    _visual("g", "table", "By person", (0, 11, 24, 9), "#hours-worked", "#time-off", "#labor-cost", "#labor-cost-per-hour",
                            groups=["Employees[Name]", "Employees[Job title]"], sort={"by": "value", "index": 2, "down": True}, options={"totals": True}),
                ]},
                {"id": "p2", "name": "Hours", "filters": [], "visuals": [
                    _visual("a", "slicer", "Labor account", (0, 0, 24, 2), groups=["Labor Accounts[Name]"], options={"style": "buttons"}),
                    _visual("b", "stacked-column", "Hours by month", (0, 2, 14, 9), "Hours[Hours]", groups=[MONTH], series="Hours[Kind]"),
                    _visual("c", "bar", "Time off by type", (14, 2, 10, 9), "#time-off", groups=["Hours[Type]"], sort=BY_VALUE),
                    _visual("d", "matrix", "Hours by person and type", (0, 11, 24, 9), "Hours[Hours]", groups=["Employees[Name]"], series="Hours[Type]", options={"totals": True}),
                ]},
            ],
        },
    },
    "budget": {
        "name": "Budget against actuals",
        "summary": "Where costs and revenue are above or below the budget.",
        "tables": ("Budget",),
        "definition": {
            "filters": [_in("Budget[Statement]", "Income statement"), _period("this year")],
            "pages": [{"id": "p1", "name": "Budget", "filters": [], "visuals": [
                _visual("s", "slicer", "Part", (0, 0, 24, 2), groups=["Budget[Part of]"], filters=[{"field": "Budget[Amount]", "op": "not blank"}], options={"style": "buttons"}),
                _visual("a", "column", "Operating costs by month", (0, 2, 24, 8), "#actual", "#budgeted", groups=[MONTH],
                        filters=[_in("Budget[Part of]", "Operating expenses", "People", "Cost of sales")]),
                _visual("b", "matrix", "Every line, for the months that have actuals", (0, 10, 24, 12), "#actual", "#budgeted-to-date", "#over-budget", "#over-budget-share",
                        groups=["Budget[Part of]", "Budget[Line]"], options={"totals": False}),
            ]}],
        },
    },
    "travel": {
        "name": "Travel spend",
        "summary": "Travel costs by person, category and month.",
        "tables": ("Expenses", "Employees"),
        "definition": {
            "filters": [],
            "pages": [{"id": "p1", "name": "Travel", "filters": [], "visuals": [
                _visual("a", "card", "", (0, 0, 8, 3), "#travel-spend"),
                _visual("b", "card", "Expenses", (8, 0, 8, 3), {"field": "Expenses[Amount]", "agg": "count"}),
                _visual("c", "card", "Miles driven", (16, 0, 8, 3), "Expenses[Miles]"),
                _visual("d", "bar", "By person", (0, 3, 12, 8), "#travel-spend", groups=["Employees[Name]"], sort=BY_VALUE, limit=10),
                _visual("e", "bar", "By category", (12, 3, 12, 8), "#travel-spend", groups=["Expenses[Category]"], sort=BY_VALUE),
                _visual("f", "table", "Every expense", (0, 11, 24, 9), "Expenses[Amount]", groups=["Expenses[Date]", "Employees[Name]", "Expenses[Category]",
                        "Expenses[Merchant]", "Expenses[Report]", "Expenses[Status]"], sort={"by": "group", "index": 0, "down": True}, options={"totals": True}),
            ]}],
        },
    },
    "people": {
        "name": "People",
        "summary": "Headcount, where people work, pay by job, and credentials that run out.",
        "tables": ("Employees", "Credentials"),
        "definition": {
            "filters": [],
            "pages": [{"id": "p1", "name": "People", "filters": [], "visuals": [
                _visual("a", "line", "Headcount by month", (0, 0, 14, 8), "#headcount", groups=[MONTH], filters=[_period("last 12 months")]),
                _visual("b", "bar", "People by work location", (14, 0, 10, 8), {"field": "Employees[Name]", "agg": "count", "name": "People"},
                        groups=["Employees[Work location]"], filters=[_in("Employees[Status]", "Working")], sort=BY_VALUE),
                _visual("c", "table", "Who works here", (0, 8, 14, 9), "Employees[Yearly pay]", groups=["Employees[Name]", "Employees[Job title]", "Employees[Hire date]"],
                        filters=[_in("Employees[Status]", "Working")], options={"totals": True}),
                _visual("d", "table", "Credentials that expire", (14, 8, 10, 9), {"field": "Credentials[Days left]", "agg": "min", "name": "Days left"}, groups=["Employees[Name]", "Credentials[Name]", "Credentials[Expires]"],
                        filters=[{"field": "Credentials[Expires]", "op": "not blank"}], sort={"by": "group", "index": 2, "down": False}),
            ]}],
        },
    },
}  # fmt: skip
