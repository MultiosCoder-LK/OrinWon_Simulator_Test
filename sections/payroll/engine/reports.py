"""Payroll reports, by the pay day of finished runs."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from psycopg import Connection

from . import leave
from .paycheck import adds_hours, order_of

ZERO = Decimal(0)
Cell = str | Decimal | date | None
FROM = """
    FROM pay_check_lines
    JOIN pay_checks ON pay_checks.id = check_id
    JOIN pay_runs ON pay_runs.id = run_id
    JOIN pay_employees ON pay_employees.id = employee_id
    WHERE status = 'final' AND pay_day BETWEEN %(first)s AND %(last)s
"""


@dataclass
class Report:
    title: str
    columns: list[str]
    rows: list[list[Cell]] = field(default_factory=list)
    # How many columns at the start are text.
    texts: int = 1

    def with_total(self) -> "Report":
        if self.rows:
            sums = [sum((row[place] or ZERO for row in self.rows), ZERO) for place in range(self.texts, len(self.columns))]
            self.total = ["Total", *[None] * (self.texts - 1), *sums]
        return self

    total: list[Cell] | None = None


def _sum(part: str) -> str:
    return f"coalesce(sum(amount) FILTER (WHERE part = '{part}'), 0)"


def register(db: Connection, first: date, last: date) -> Report:
    """Every paycheck."""
    report = Report(
        "Payroll register",
        ["Employee", "Pay run", "Pay day", "Gross pay", "Deductions", "Taxes", "Net pay", "Employer taxes", "Contributions"],
        texts=3,
    )
    for row in db.execute(
        f"""
        SELECT pay_employees.name, pay_runs.number, pay_day, gross, net, {_sum("deduction")} AS deductions,
               {_sum("tax")} AS taxes, {_sum("employer_tax")} AS employer, {_sum("contribution")} AS added
        {FROM} GROUP BY pay_checks.id, pay_employees.id, pay_runs.id ORDER BY pay_day, pay_runs.number, pay_employees.name
        """,
        {"first": first, "last": last},
    ):
        numbers = (row[name] for name in ("gross", "deductions", "taxes", "net", "employer", "added"))
        report.rows.append([row["name"], f"PR{row['number']}", row["pay_day"], *numbers])
    return report.with_total()


def employees(db: Connection, first: date, last: date) -> Report:
    """Each person's totals, with the wages that each federal tax was on."""
    report = Report(
        "Totals by employee",
        ["Employee", "Gross pay", "Income tax wages", "Income tax", "Social Security wages", "Social Security",
         "Medicare wages", "Medicare", "Other taxes", "Deductions", "Net pay"],
    )  # fmt: skip

    def tax(code: str, what: str) -> str:
        return f"coalesce(sum({what}) FILTER (WHERE part = 'tax' AND code = '{code}'), 0)"

    for row in db.execute(
        f"""
        SELECT pay_employees.name, {_sum("pay")} AS gross,
               {tax("fit", "base")} AS fit_base, {tax("fit", "amount")} AS fit,
               {tax("ss", "base")} AS ss_base, {tax("ss", "amount")} AS ss,
               {tax("medicare", "base")} AS med_base,
               {tax("medicare", "amount")} + {tax("medicare_extra", "amount")} AS med,
               coalesce(sum(amount) FILTER (WHERE part = 'tax' AND code ~ '^(tax|state|local):'), 0) AS other,
               {_sum("deduction")} AS deductions, {_sum("tax")} AS taxes
        {FROM} GROUP BY pay_employees.id ORDER BY pay_employees.name
        """,
        {"first": first, "last": last},
    ):
        names = ("gross", "fit_base", "fit", "ss_base", "ss", "med_base", "med", "other", "deductions")
        net = row["gross"] - row["deductions"] - row["taxes"]
        report.rows.append([row["name"], *(row[name] for name in names), net])
    return report.with_total()


def labor(db: Connection, first: date, last: date) -> Report:
    """Hours and pay by labor account."""
    report = Report("Labor by account", ["Labor account", "Kind of pay", "Hours", "Amount"], texts=2)
    rows = db.execute(
        f"""
        SELECT pay_labor.code AS place, pay_labor.name, pay_check_lines.code, coalesce(sum(minutes), 0) AS minutes,
               sum(amount) AS amount
        {FROM.replace("WHERE", "JOIN pay_labor ON pay_labor.id = pay_check_lines.labor_id WHERE")} AND part = 'pay'
        GROUP BY pay_labor.id, pay_check_lines.code
        """,
        {"first": first, "last": last},
    ).fetchall()
    names = leave.pay_names(db)
    for row in sorted(rows, key=lambda row: (row["place"], order_of(row["code"]))):
        hours = (Decimal(row["minutes"]) / 60).quantize(Decimal("0.01"))
        report.rows.append([f"{row['place']} {row['name']}", names.get(row["code"], row["code"]), hours, row["amount"]])
    report.with_total()
    if report.total:
        # Added pay is for hours that another row has already.
        minutes = sum(row["minutes"] for row in rows if adds_hours(row["code"]))
        report.total[2] = (Decimal(minutes) / 60).quantize(Decimal("0.01"))
    return report


def taxes(db: Connection, first: date, last: date) -> Report:
    """Each tax, deduction and contribution, from employees and from the company."""
    report = Report("Taxes, deductions and contributions", ["Name", "Wages", "From employees", "From the company", "Total"])
    for row in db.execute(
        f"""
        SELECT max(name) AS name,
               coalesce(sum(base) FILTER (WHERE part = 'tax'), sum(base), 0) AS base,
               coalesce(sum(amount) FILTER (WHERE part IN ('tax', 'deduction')), 0) AS employee,
               coalesce(sum(amount) FILTER (WHERE part IN ('employer_tax', 'contribution')), 0) AS employer,
               min(CASE WHEN code LIKE 'plan:%%' THEN 1 ELSE 0 END) AS place
        FROM (
            SELECT part, pay_check_lines.code, pay_check_lines.name, base, amount {FROM}
        ) AS lines WHERE part <> 'pay' AND code <> 'tips' GROUP BY code ORDER BY place, name
        """,
        {"first": first, "last": last},
    ):
        both = row["employee"] + row["employer"]
        # Wages would count the same pay more than once in a total, so there is none for them.
        wages = row["base"] if row["place"] == 0 else None
        report.rows.append([row["name"], wages, row["employee"], row["employer"], both])
    report.with_total()
    if report.total:
        report.total[1] = None
    return report


def tips(db: Connection, first: date, last: date) -> Report:
    """What box 12 codes TP and TT of Form W-2 add up."""
    report = Report(
        "Tips and overtime premium",
        ["Employee", "Occupations", "Paid tips", "Cash tips", "All tips", "Overtime pay", "Qualified premium"],
        texts=2,
    )
    for row in db.execute(
        f"""
        SELECT pay_employees.name, coalesce(string_agg(DISTINCT pay_check_lines.tip_code, ', ')
                   FILTER (WHERE pay_check_lines.tip_code <> ''), '') AS codes,
               coalesce(sum(amount) FILTER (WHERE code = 'TIPS'), 0) AS paid,
               coalesce(sum(amount) FILTER (WHERE code = 'CTIPS'), 0) AS cash,
               coalesce(sum(amount) FILTER (WHERE code IN ('OT', 'DT', '+OT')), 0) AS overtime, sum(premium) AS premium
        {FROM} AND part = 'pay' GROUP BY pay_employees.id
        HAVING sum(premium) > 0 OR bool_or(code IN ('TIPS', 'CTIPS', 'OT', 'DT')) ORDER BY pay_employees.name
        """,
        {"first": first, "last": last},
    ):
        both = row["paid"] + row["cash"]
        report.rows.append([row["name"], row["codes"], row["paid"], row["cash"], both, row["overtime"], row["premium"]])
    return report.with_total()


def benefits(db: Connection, first: date, last: date) -> Report:
    """Who had which benefit or deduction, and what it came to, to compare with the bill."""
    report = Report("Benefits by employee", ["Benefit or deduction", "Employee", "From the employee", "From the company", "Total"], texts=2)
    for row in db.execute(
        f"""
        SELECT max(pay_check_lines.name) AS plan, pay_employees.name, {_sum("deduction")} AS employee, {_sum("contribution")} AS employer
        {FROM} AND code LIKE 'plan:%%' GROUP BY code, pay_employees.id ORDER BY plan, pay_employees.name
        """,
        {"first": first, "last": last},
    ):
        report.rows.append([row["plan"], row["name"], row["employee"], row["employer"], row["employee"] + row["employer"]])
    return report.with_total()


REPORTS = {
    "register": register, "employees": employees, "labor": labor, "taxes": taxes, "benefits": benefits, "tips": tips,
}  # fmt: skip
