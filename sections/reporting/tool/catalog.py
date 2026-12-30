"""The tables and fields that reports are made of, where each comes from, and who may see it.

A fact table, such as Ledger, has one row for everything that happened. A lookup table, such as Accounts,
says more about it, and filters it through a link. Every link goes from a fact table to a lookup table.

Logins, private keys, Social Security and taxpayer numbers, bank and tax elections, birth dates, home addresses
and uploaded files aren't here, for anyone. A field here has to name the tabs whose readers may see it. New columns
and tables of the database join by themselves, for admins at first: see automatic.py.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from psycopg import Connection
from psycopg.rows import tuple_row

from orinwon.access import Access, Level
from sections.accounting.ledger.access import AREAS as BOOK_AREAS
from sections.accounting.ledger.access import KINDS, PARTIES
from sections.accounting.ledger.books import KINDS as ENTRIES
from sections.accounting.ledger.chart import BASES
from sections.accounting.ledger.queries import TRANSACTIONS
from sections.finance.budget.cube import YEAR
from sections.finance.budget.store import Plan
from sections.hr.populus.records import CREDENTIALS, SCHEDULES, WORKERS
from sections.payroll.engine import leave
from sections.payroll.engine.access import EMPLOYEES, PAY_AREAS, RECORDS, TIME_AREAS
from sections.payroll.engine.people import enrollments_of, load_employees, rate_on
from sections.payroll.engine.periods import load_settings
from sections.payroll.engine.timecards import minutes_of
from sections.travel.expense.forms import PREFIX

DATE = "Date"
FULL_YEAR = 2080

# Dollars are money without cents, which only custom fields use.
NUMBERS = ("money", "dollars", "number", "whole", "percent")


@dataclass(frozen=True)
class Column:
    name: str
    # money, number, whole, percent, text, date or yes. It also says how the field is shown.
    kind: str
    about: str = ""
    # Reading any one of these tabs is enough. Without any, those of the table count.
    places: tuple[str, ...] = ()
    # The column that puts this one in order, as month numbers do for the names of months.
    order: str = ""
    # Only for links between tables.
    hidden: bool = False
    # For a field that was found in the database: its table and column there, and the user groups that see it beside admins.
    source: tuple[str, str] | None = None
    opened: frozenset[int] = frozenset()


@dataclass(frozen=True)
class Table:
    name: str
    section: str
    about: str
    columns: tuple[Column, ...]
    load: Callable[[Connection], Iterable[tuple]]
    places: tuple[str, ...] = ()
    # The lookup tables that filter this one, by the column that has their _key.
    links: dict[str, str] = field(default_factory=dict)
    # Links that only count where a formula asks for them with USERELATIONSHIP.
    spare_links: dict[str, str] = field(default_factory=dict)
    # Which rows someone may see: a column, and what may be in it for whoever is asking.
    rows: tuple[str, Callable[[Access], frozenset]] | None = None
    # The tables of the database that its rows come from, each with the column that has their key. New columns there join this table.
    sources: dict[str, str] = field(default_factory=dict)
    # Whether it was found in the database, and isn't one of those below.
    automatic: bool = False

    @property
    def is_lookup(self) -> bool:
        return any(column.name == "_key" for column in self.columns)


def may(access: Access, places: tuple[str, ...]) -> bool:
    return not places or any(access.level(place) >= Level.READ for place in places)


def sees(access: Access, table: Table, column: Column) -> bool:
    if column.source and not access.is_admin and not column.opened & access.ids:
        return False
    return may(access, column.places or table.places)


def key(name: str) -> Column:
    return Column(name, "whole", hidden=True)


def _rows(db: Connection, query: str, values: dict | None = None) -> list[tuple]:
    with db.cursor(row_factory=tuple_row) as cursor:
        return cursor.execute(query, values).fetchall()


# Accounting

BOOKS = "accounting/accounting-system/"
ANY_BOOKS = tuple(BOOKS + area for area in BOOK_AREAS)
STATEMENTS = BOOKS + "reports"


def _entry_kinds(access: Access) -> frozenset:
    """Reports show every entry. Without them, someone sees the kinds whose tab they can open."""
    everything = may(access, (STATEMENTS,))
    return frozenset(ENTRIES[kind].name for kind, area in KINDS.items() if everything or may(access, (BOOKS + area,)))


def _party_kinds(access: Access) -> frozenset:
    needs = {"customer": ("invoices", "payments"), "vendor": ("bills", "bill-payments")}
    return frozenset(
        kind.capitalize()
        for kind, area in PARTIES.items()
        if may(access, tuple(BOOKS + one for one in (area, "journals", "reports", *needs[kind])))
    )


def load_accounts(db: Connection) -> Iterable[tuple]:
    rows = _rows(
        db,
        """
        SELECT ledger_accounts.id, number, ledger_accounts.name, ledger_types.name, type, position, ledger_accounts.active
        FROM ledger_accounts JOIN ledger_types ON ledger_types.id = type_id ORDER BY number
        """,
    )
    order = list(dict.fromkeys(base.section for base in BASES.values()))
    for id, number, name, type, base, position, active in rows:
        found = BASES[base]
        statement = "Income statement" if found.statement == "income" else "Balance sheet"
        yield id, number, name, f"{number} {name}", type, position, found.section, order.index(found.section), statement, active


def load_parties(db: Connection) -> list[tuple]:
    return _rows(db, "SELECT id, name, initcap(kind), terms_days, active FROM ledger_parties ORDER BY name")


def _label(kind: str, number: int) -> str:
    return f"{ENTRIES[kind].prefix}{number}"


SOURCES = {"": "Entered here", "time": "Timekeeping", "payroll": "Payroll", "travel": "Travel & Expense"}


def load_ledger(db: Connection) -> Iterable[tuple]:
    rows = _rows(
        db,
        """
        SELECT day, account_id, coalesce(ledger_lines.party_id, entry.party_id), kind, entry.number, source, reference,
               coalesce(nullif(ledger_lines.memo, ''), entry.memo), amount, type, ledger_lines.id, entry.id
        FROM ledger_lines JOIN ledger_transactions AS entry ON entry.id = transaction_id
        JOIN ledger_accounts ON ledger_accounts.id = account_id
        WHERE NOT voided ORDER BY day, entry.id, ledger_lines.id
        """,
    )
    for day, account, party, kind, number, source, reference, memo, amount, type, line, entry in rows:
        base = BASES[type]
        yield (
            day, account, party, ENTRIES[kind].name, _label(kind, number), SOURCES[source], reference, memo,
            max(amount, 0), max(-amount, 0), amount * base.sign, -amount if base.statement == "income" else None, line, entry,
        )  # fmt: skip


STATUS = {"voided": "Voided", "paid": "Paid", "overdue": "Overdue", "partial": "Partly paid", "open": "Open"}


def _documents(kind: str) -> Callable[[Connection], Iterable[tuple]]:
    def load(db: Connection) -> Iterable[tuple]:
        today = date.today()
        rows = _rows(
            db,
            f"""
            SELECT id, day, party_id, number, due, reference, memo, status, total, total - open, open
            FROM ({TRANSACTIONS}) AS found WHERE kind = %(kind)s AND NOT voided ORDER BY day, id
            """,
            {"today": today, "kind": kind},
        )
        for id, day, party, number, due, reference, memo, status, total, paid, still in rows:
            late = (today - due).days if status == "overdue" or (still and due < today) else None
            yield day, due, party, _label(kind, number), reference, memo, STATUS[status], total, paid, still, late, id

    return load


def _document_columns(who: str, what: str) -> tuple[Column, ...]:
    return (
        Column("Date", "date"),
        Column("Due date", "date"),
        key("_party"),
        Column("Number", "text"),
        Column("Reference", "text"),
        Column("Memo", "text"),
        Column("Status", "text", "Open, Partly paid, Overdue or Paid, as of today"),
        Column("Total", "money", f"The whole {what}, with sales tax"),
        Column("Paid", "money"),
        Column("Open balance", "money", f"What {who} still has to pay" if who != "you" else "What you still have to pay"),
        Column("Days overdue", "whole", "Empty when it isn't late"),
        key("_entry"),
    )


# People, time and pay

PEOPLE = "hr/populus"
TIMECARDS = "payroll/timekeeping/timecards"
PAY = ("payroll/payroll/runs", "payroll/payroll/reports")
TRAVEL = "travel/travel-expense/"
SPENT, TRIPS = (TRAVEL + "expenses", TRAVEL + "payable"), (TRAVEL + "trips", TRAVEL + "payable")
PERSONNEL = (*EMPLOYEES, RECORDS)
# Whoever reads hours, pay or trips has to know whose they are.
NAMES = (*PERSONNEL, TIMECARDS, "payroll/timekeeping/leave", *PAY, *SPENT, *TRIPS)


def load_people(db: Connection) -> Iterable[tuple]:
    today = date.today()
    hr = {
        row[0]: row[1:]
        for row in _rows(
            db,
            """
            SELECT employee_id, job_title, hr_locations.name, hr_grades.code, unions.name, sca.name, schedule, worker_type, weekly_hours,
                   manager.name
            FROM hr_people
            LEFT JOIN hr_locations ON hr_locations.id = location_id
            LEFT JOIN hr_grades ON hr_grades.id = grade_id
            LEFT JOIN hr_agreements AS unions ON unions.id = union_id
            LEFT JOIN hr_agreements AS sca ON sca.id = sca_id
            LEFT JOIN pay_employees AS manager ON manager.id = manager_id
            """,
        )
    }
    labor = {row[0]: row[1] for row in _rows(db, "SELECT id, name FROM pay_labor")}
    for id, person in load_employees(db).items():
        title, place, grade, union, sca, schedule, worker, weekly, manager = hr.get(id, (None,) * 9)
        hired, ended = person["hired"], person["ended"]
        status = "Not started" if hired > today else "Left" if ended and ended < today else "Working"
        rate = rate_on(person, min(today, ended or today))
        year = rate and (rate.rate if rate.kind == "salary" else rate.rate * FULL_YEAR)
        months = max(leave.months_worked(hired, min(today, ended or today)), 0)
        yield (
            id, person["name"], str(person["number"]), labor.get(person["labor_id"]), title or None, manager, place, person["state"] or None,
            status, hired, ended, Decimal(months) / 12, SCHEDULES.get(schedule), WORKERS.get(worker), weekly, grade, union, sca,
            rate and ("Salary" if rate.kind == "salary" else "Hourly"), rate and rate.rate, year,
        )  # fmt: skip


def load_labor(db: Connection) -> list[tuple]:
    return _rows(db, "SELECT id, code, name, CASE WHEN direct THEN 'Direct' ELSE 'Indirect' END, active FROM pay_labor ORDER BY code")


def load_hours(db: Connection) -> Iterable[tuple]:
    settings, kinds = load_settings(db), leave.load_types(db)
    for id, employee, account, starts, stops in _rows(
        db, "SELECT id, employee_id, labor_id, starts, stops FROM pay_shifts WHERE stops IS NOT NULL ORDER BY starts, id"
    ):
        minutes = minutes_of({"starts": starts, "stops": stops}, settings)
        yield starts.date(), employee, account, "Worked", "Worked", Decimal(minutes) / 60, id, None
    for id, employee, account, day, code, minutes in _rows(
        db,
        """
        SELECT pay_time_off.id, employee_id, labor_id, day, code, minutes FROM pay_time_off
        JOIN pay_employees ON pay_employees.id = employee_id ORDER BY day, pay_time_off.id
        """,
    ):
        yield day, employee, account, "Time off", kinds[code]["name"] if code in kinds else code, Decimal(minutes) / 60, None, id


PARTS = {"pay": "Pay", "deduction": "Deduction", "tax": "Employee tax", "employer_tax": "Employer tax", "contribution": "Employer contribution"}
FINISHED = "JOIN pay_runs ON pay_runs.id = run_id AND pay_runs.status = 'final'"


def load_paychecks(db: Connection) -> list[tuple]:
    def part(*names: str) -> str:
        return f"coalesce(sum(amount) FILTER (WHERE part IN ({', '.join(f"'{name}'" for name in names)})), 0)"

    return _rows(
        db,
        f"""
        SELECT pay_day, employee_id, 'PR' || number, CASE kind WHEN 'regular' THEN 'Regular' ELSE 'Extra' END, first, last,
               gross, {part("tax")}, {part("deduction")}, net, {part("employer_tax")}, {part("contribution")},
               gross + {part("employer_tax", "contribution")}, pay_checks.id, pay_runs.id
        FROM pay_checks {FINISHED} LEFT JOIN pay_check_lines ON check_id = pay_checks.id
        GROUP BY pay_checks.id, pay_runs.id ORDER BY pay_day, pay_checks.id
        """,
    )


def load_pay_lines(db: Connection) -> Iterable[tuple]:
    rows = _rows(
        db,
        f"""
        SELECT pay_day, employee_id, coalesce(pay_check_lines.labor_id, pay_employees.labor_id), 'PR' || pay_runs.number, part,
               pay_check_lines.name, minutes / 60.0, amount, pay_check_lines.id
        FROM pay_check_lines JOIN pay_checks ON pay_checks.id = check_id {FINISHED}
        JOIN pay_employees ON pay_employees.id = employee_id ORDER BY pay_day, pay_check_lines.id
        """,
    )
    for day, employee, labor, run, part, name, hours, amount, id in rows:
        cost = amount if part in ("pay", "employer_tax", "contribution") else None
        yield day, employee, labor, run, PARTS[part], name, hours, amount, cost, id


BENEFITS = {
    "401k": "401(k)", "roth": "Roth 401(k)", "health": "Health", "fsa": "Flexible spending", "dcfsa": "Dependent care", "hsa": "Health savings",
    "after_tax": "After tax",
}  # fmt: skip


def load_benefits(db: Connection) -> Iterable[tuple]:
    today = date.today()
    levels = {row[0]: row[1] for row in _rows(db, "SELECT id, name FROM pay_plan_levels")}
    for row in enrollments_of(db, today):
        status = "Ended" if row["ends"] and row["ends"] < today else "Starts later" if row["starts"] > today else "Enrolled"
        yield row["employee_id"], row["plan"], BENEFITS.get(row["kind"], row["kind"]), levels.get(row["level_id"]), status, row["starts"], row["ends"], row["id"]


def load_leave(db: Connection) -> Iterable[tuple]:
    today = date.today()
    people = [person for person in load_employees(db).values() if person["hired"] <= today and (not person["ended"] or person["ended"] >= today)]
    for employee, rows in leave.summaries(db, load_settings(db), people, date(today.year, 1, 1), today, today).items():
        for row in rows:
            yield employee, row["name"], *(row[name] for name in ("before", "earned", "taken", "adjusted", "balance", "planned"))


def load_credentials(db: Connection) -> Iterable[tuple]:
    today = date.today()
    for id, employee, kind, name, issuer, earned, expires in _rows(
        db, "SELECT id, employee_id, kind, name, issuer, earned, expires FROM hr_credentials ORDER BY expires NULLS LAST, id"
    ):
        yield employee, CREDENTIALS[kind], name, issuer or None, earned, expires, (expires - today).days if expires else None, id


# Budgeting

VERSIONS = {"actual": "Actual", "budget": "Budget", "forecast": "Forecast", "scenario": "Scenario"}


def load_budget(db: Connection) -> Iterable[tuple]:
    """Every line without lines below it. Totals would count the same money twice, so they are columns to group by."""
    for (plan_id,) in _rows(db, "SELECT id FROM plans ORDER BY id"):
        plan = Plan(db, plan_id)
        model, versions = plan.load_model(), plan.load_versions()
        tree = model.accounts
        opening = {id for id, item in tree.items.items() if item.carries_from is not None}
        # What cash starts and ends with is a balance, and adding up twelve of them says nothing.
        balances = opening | {tree.items[id].carries_from for id in opening}
        lines = []
        for order, (id, item) in enumerate(tree.items.items()):
            if tree.children.get(id):
                continue
            sign, top, above = 1, item, []
            while top.parent_id is not None:
                sign *= top.weight
                top = tree.items[top.parent_id]
                above.append(top.name)
            # The one below the very top, such as Operating expenses, and the total right above.
            group = above[-2] if len(above) > 1 else above[-1] if above else item.name
            statement = "Cash flow" if tree.statement[id] == "cash" else "Income statement"
            lines.append((id, item, sign, order, group, above[0] if above else item.name, statement))
        years = _rows(
            db,
            """
            SELECT DISTINCT year FROM plan_cells JOIN plan_versions ON plan_versions.id = version_id WHERE plan_id = %(plan)s ORDER BY year
            """,
            {"plan": plan_id},
        )
        for version in versions.values():
            for (year,) in years:
                cube = plan.load_planner(model, version, year).cube
                if not cube.cells:
                    continue
                for id, item, sign, order, group, part, statement in lines:
                    for month in YEAR:
                        value = cube.value(id, (month,))
                        if not value:
                            continue
                        money = item.format == "money" and id not in balances
                        yield (
                            date(year, month, 1), plan.name, version.name, VERSIONS[version.kind], statement, group, part, item.name, order,
                            value if money else None, value * sign if money else None,
                            value if item.format == "number" else None, value if item.format == "percent" else None,
                            value if id in balances else None, id,
                        )  # fmt: skip


# Travel

STAGES = {"draft": "Draft", "returned": "Sent back", "manager": "Waiting for the manager", "payable": "Waiting for Accounts Payable", "approved": "Approved"}


def load_expenses(db: Connection) -> Iterable[tuple]:
    rows = _rows(
        db,
        """
        SELECT day, travel_expenses.employee_id, travel_categories.name, merchant, city, note, number, title, status, paid_by, miles, amount,
               travel_expenses.id, form_id
        FROM travel_expenses JOIN travel_categories ON travel_categories.id = category_id
        LEFT JOIN travel_forms ON travel_forms.id = form_id ORDER BY day, travel_expenses.id
        """,
    )
    for day, employee, category, merchant, city, note, number, title, status, paid_by, miles, amount, id, form in rows:
        yield (
            day, employee, category, merchant or None, city or None, note or None, number and f"{PREFIX['report']}{number}", title,
            STAGES.get(status, "Not on a report"), "Employee" if paid_by == "employee" else "Company card", miles, amount, id, form,
        )  # fmt: skip


def load_trips(db: Connection) -> Iterable[tuple]:
    rows = _rows(
        db,
        """
        SELECT starts, ends, employee_id, number, title, purpose, status,
               (SELECT coalesce(sum(amount), 0) FROM travel_costs WHERE form_id = trip.id),
               (SELECT coalesce(sum(amount), 0) FROM travel_expenses JOIN travel_forms AS report ON report.id = form_id WHERE report.trip_id = trip.id), id
        FROM travel_forms AS trip WHERE kind = 'trip' ORDER BY starts, id
        """,
    )
    for starts, ends, employee, number, title, purpose, status, expected, spent, id in rows:
        days = (ends - starts).days + 1 if starts and ends else None
        yield starts, ends, employee, f"{PREFIX['trip']}{number}", title, purpose or None, STAGES[status], days, expected, spent, id


# Days


def make_dates(days: Iterable[date], fiscal_month: int, today: date) -> Iterable[tuple]:
    """Whole years around everything that happened, so that a year before can always be found."""
    # A typing mistake, such as the year 2062, shouldn't add decades of empty days.
    years = [day.year for day in days if abs(day.year - today.year) <= 30] or [today.year]
    day, last = date(min(years) - 1, 1, 1), date(max(*years, today.year) + 1, 12, 31)
    while day <= last:
        quarter = (day.month + 2) // 3
        later = day.month >= fiscal_month and fiscal_month > 1
        fiscal_year, fiscal_quarter = day.year + later, (day.month - fiscal_month) % 12 // 3 + 1
        yield (
            day, day, day.year, f"Q{quarter}", f"{day.year} Q{quarter}", day.month, f"{day:%B}", date(day.year, day.month, 1),
            f"{day:%b %Y}", day - timedelta(days=day.weekday()), day.isoweekday(), f"{day:%A}", fiscal_year, f"FQ{fiscal_quarter}",
        )  # fmt: skip
        day += timedelta(days=1)


DATES = Table(
    DATE,
    "Everywhere",
    "Every day, with its month, quarter and year. It filters all the tables that have dates",
    (
        Column("_key", "date", hidden=True),
        Column("Date", "date"),
        Column("Year", "whole"),
        Column("Quarter", "text", "Q1 to Q4"),
        Column("Year and quarter", "text", "2026 Q1"),
        Column("Month number", "whole", "1 to 12"),
        Column("Month", "text", "January to December", order="Month number"),
        Column("Month start", "date", "The first day of the month"),
        Column("Year and month", "text", "Jan 2026", order="Month start"),
        Column("Week start", "date", "The Monday of the week"),
        Column("Weekday number", "whole", "1 is Monday"),
        Column("Weekday", "text", "Monday to Sunday", order="Weekday number"),
        Column("Fiscal year", "whole", "The year that the fiscal year ends in, as Accounting is set up"),
        Column("Fiscal quarter", "text", "FQ1 to FQ4"),
    ),
    lambda db: (),
)

TABLES = {
    table.name: table
    for table in (
        DATES,
        Table(
            "Accounts",
            "Accounting",
            "The chart of accounts",
            (
                key("_key"),
                Column("Number", "text"),
                Column("Name", "text"),
                Column("Account", "text", "The number and the name"),
                Column("Type", "text", "The account's type, as in Accounting", order="_type"),
                key("_type"),
                Column("Group", "text", "Income, Cost of sales, Operating expenses, Current assets and so on", order="_group"),
                key("_group"),
                Column("Statement", "text", "Income statement or Balance sheet"),
                Column("Active", "yes"),
            ),
            load_accounts,
            ANY_BOOKS,
            sources={"ledger_accounts": "_key"},
        ),
        Table(
            "Customers and Vendors",
            "Accounting",
            "Whom you sell to and buy from",
            (
                key("_key"),
                Column("Name", "text"),
                Column("Kind", "text", "Customer or Vendor"),
                Column("Payment terms", "whole", "Days until an invoice or bill is due"),
                Column("Active", "yes"),
            ),
            load_parties,
            ANY_BOOKS,
            rows=("Kind", _party_kinds),
            sources={"ledger_parties": "_key"},
        ),
        Table(
            "Ledger",
            "Accounting",
            "Every line of every entry in the ledger, without voided ones",
            (
                Column("Date", "date"),
                key("_account"),
                key("_party"),
                Column("Entry kind", "text", "Journal entry, Invoice, Bill and so on"),
                Column("Number", "text", "Such as INV1001"),
                Column("Source", "text", "The tool that made the entry"),
                Column("Reference", "text"),
                Column("Memo", "text"),
                Column("Debit", "money"),
                Column("Credit", "money"),
                Column("Amount", "money", "Above zero when it makes the account's balance grow, so sales and costs are both positive"),
                Column("Profit effect", "money", "Income above zero and costs below. Its sum is the net income. Empty for the balance sheet"),
                key("_line"),
                key("_entry"),
            ),
            load_ledger,
            tuple(BOOKS + area for area in (*KINDS.values(), "reports")),
            links={DATE: "Date", "Accounts": "_account", "Customers and Vendors": "_party"},
            rows=("Entry kind", _entry_kinds),
            sources={"ledger_lines": "_line", "ledger_transactions": "_entry"},
        ),
        Table(
            "Invoices",
            "Accounting",
            "What customers were billed, and what they still owe",
            _document_columns("the customer", "invoice"),
            _documents("invoice"),
            (BOOKS + "invoices", STATEMENTS),
            sources={"ledger_transactions": "_entry"},
            links={DATE: "Date", "Customers and Vendors": "_party"},
            spare_links={DATE: "Due date"},
        ),
        Table(
            "Bills",
            "Accounting",
            "What vendors billed you, and what you still owe",
            _document_columns("you", "bill"),
            _documents("bill"),
            (BOOKS + "bills", STATEMENTS),
            sources={"ledger_transactions": "_entry"},
            links={DATE: "Date", "Customers and Vendors": "_party"},
            spare_links={DATE: "Due date"},
        ),
        Table(
            "Employees",
            "HR",
            "Everyone in Populus, as of today",
            (
                key("_key"),
                Column("Name", "text"),
                Column("Number", "text"),
                Column("Home labor account", "text", "Their usual one. Use Labor Accounts for where hours were charged"),
                Column("Job title", "text"),
                Column("Manager", "text"),
                Column("Work location", "text", places=PERSONNEL),
                Column("Work state", "text", places=PERSONNEL),
                Column("Status", "text", "Working, Left or Not started"),
                Column("Hire date", "date", places=PERSONNEL),
                Column("Last day", "date", places=PERSONNEL),
                Column("Years here", "number", places=PERSONNEL),
                Column("Schedule", "text", "Full time or Part time", places=PERSONNEL),
                Column("Worker type", "text", places=PERSONNEL),
                Column("Weekly hours", "number", places=PERSONNEL),
                Column("Pay grade", "text", places=PERSONNEL),
                Column("Union", "text", places=PERSONNEL),
                Column("SCA contract", "text", places=PERSONNEL),
                Column("Paid by", "text", "Salary or Hourly", places=PERSONNEL),
                Column("Pay rate", "money", "For an hour or a year, as in Paid by", places=PERSONNEL),
                Column("Yearly pay", "money", f"The salary, or {FULL_YEAR:,} hours at the hourly rate", places=PERSONNEL),
            ),
            load_people,
            NAMES,
            sources={"pay_employees": "_key", "hr_people": "_key"},
        ),
        Table(
            "Labor Accounts",
            "Payroll",
            "What time is charged to",
            (key("_key"), Column("Code", "text"), Column("Name", "text"), Column("Kind", "text", "Direct or Indirect"), Column("Active", "yes")),
            load_labor,
            tuple(f"payroll/timekeeping/{area}" for area in TIME_AREAS) + tuple(f"payroll/payroll/{area}" for area in PAY_AREAS) + (RECORDS,),
            sources={"pay_labor": "_key"},
        ),
        Table(
            "Hours",
            "Payroll",
            "Time worked and time off, from the timecards",
            (
                Column("Date", "date"),
                key("_employee"),
                key("_labor"),
                Column("Kind", "text", "Worked or Time off"),
                Column("Type", "text", "Worked, PTO, Sick and so on"),
                Column("Hours", "number"),
                key("_shift"),
                key("_time_off"),
            ),
            load_hours,
            (TIMECARDS,),
            sources={"pay_shifts": "_shift", "pay_time_off": "_time_off"},
            links={DATE: "Date", "Employees": "_employee", "Labor Accounts": "_labor"},
        ),
        Table(
            "Paychecks",
            "Payroll",
            "Every paycheck of finished pay runs, by pay day",
            (
                Column("Pay day", "date"),
                key("_employee"),
                Column("Pay run", "text"),
                Column("Run kind", "text", "Regular or Extra"),
                Column("Period start", "date"),
                Column("Period end", "date"),
                Column("Gross pay", "money"),
                Column("Employee taxes", "money"),
                Column("Deductions", "money"),
                Column("Net pay", "money"),
                Column("Employer taxes", "money"),
                Column("Employer contributions", "money"),
                Column("Total cost", "money", "Gross pay with the employer's taxes and contributions"),
                key("_check"),
                key("_run"),
            ),
            load_paychecks,
            PAY,
            sources={"pay_checks": "_check", "pay_runs": "_run"},
            links={DATE: "Pay day", "Employees": "_employee"},
        ),
        Table(
            "Paycheck Lines",
            "Payroll",
            "What each paycheck is made of: pay, deductions, taxes and what the employer adds",
            (
                Column("Pay day", "date"),
                key("_employee"),
                key("_labor"),
                Column("Pay run", "text"),
                Column("Part", "text", "Pay, Deduction, Employee tax, Employer tax or Employer contribution"),
                Column("Item", "text", "Such as Overtime or Federal income tax"),
                Column("Hours", "number"),
                Column("Amount", "money", "Filter by Part, because it has pay as well as what is taken off"),
                Column("Company cost", "money", "Pay, employer taxes and employer contributions. Empty for the rest"),
                key("_line"),
            ),
            load_pay_lines,
            PAY,
            sources={"pay_check_lines": "_line"},
            links={DATE: "Pay day", "Employees": "_employee", "Labor Accounts": "_labor"},
        ),
        Table(
            "Benefit Enrollments",
            "Payroll",
            "Who has which benefit",
            (
                key("_employee"),
                Column("Plan", "text"),
                Column("Kind", "text"),
                Column("Coverage", "text"),
                Column("Status", "text", "Enrolled, Ended or Starts later"),
                Column("Starts", "date"),
                Column("Ends", "date"),
                key("_enrollment"),
            ),
            load_benefits,
            PERSONNEL,
            sources={"pay_enrollments": "_enrollment"},
            links={"Employees": "_employee"},
        ),
        Table(
            "Leave Balances",
            "Payroll",
            "Time off this year and what is left, as of today",
            (
                key("_employee"),
                Column("Leave", "text"),
                Column("At the start of the year", "number"),
                Column("Earned", "number"),
                Column("Taken", "number"),
                Column("Adjusted", "number"),
                Column("Balance", "number", "Hours left today"),
                Column("Entered for later", "number"),
            ),
            load_leave,
            ("payroll/timekeeping/leave", RECORDS),
            links={"Employees": "_employee"},
        ),
        Table(
            "Credentials",
            "HR",
            "Licenses, certifications, education and training",
            (
                key("_employee"),
                Column("Kind", "text"),
                Column("Name", "text"),
                Column("Issuer", "text"),
                Column("Earned", "date"),
                Column("Expires", "date"),
                Column("Days left", "whole", "Below zero when it has expired"),
                key("_credential"),
            ),
            load_credentials,
            (RECORDS,),
            sources={"hr_credentials": "_credential"},
            links={"Employees": "_employee"},
        ),
        Table(
            "Budget",
            "Finance",
            "Every line of every plan by month: actuals, budget, forecast and scenarios. Filter by Version",
            (
                Column("Month", "date"),
                Column("Plan", "text"),
                Column("Version", "text", "Actual, Budget, Forecast or a scenario"),
                Column("Version kind", "text"),
                Column("Statement", "text", "Income statement or Cash flow"),
                Column("Group", "text", "The large total that a line is part of"),
                Column("Part of", "text", "The total right above a line"),
                Column("Line", "text", order="_order"),
                key("_order"),
                Column("Amount", "money", "As it is on the plan"),
                Column("Effect on result", "money", "Above zero when it adds to the statement's result, and below when it takes away"),
                Column("Quantity", "number", "Lines that count something, such as people"),
                Column("Rate", "percent", "Lines that are a percentage. Use AVERAGE"),
                Column("Balance", "money", "Cash at the start and end of a month. Don't add up months"),
                key("_line"),
            ),
            load_budget,
            ("finance/budget-and-forecast/numbers",),
            sources={"plan_accounts": "_line"},
            links={DATE: "Month"},
        ),
        Table(
            "Expenses",
            "Travel & Expense",
            "What people spent",
            (
                Column("Date", "date"),
                key("_employee"),
                Column("Category", "text"),
                Column("Merchant", "text"),
                Column("City", "text"),
                Column("Note", "text"),
                Column("Report", "text", "Such as EXP-12"),
                Column("Report title", "text"),
                Column("Status", "text", "Where the report is in its approval"),
                Column("Paid by", "text", "Employee or Company card"),
                Column("Miles", "number"),
                Column("Amount", "money"),
                key("_expense"),
                key("_form"),
            ),
            load_expenses,
            SPENT,
            sources={"travel_expenses": "_expense", "travel_forms": "_form"},
            links={DATE: "Date", "Employees": "_employee"},
        ),
        Table(
            "Trips",
            "Travel & Expense",
            "Trips that people asked for, by their first day",
            (
                Column("Starts", "date"),
                Column("Ends", "date"),
                key("_employee"),
                Column("Number", "text", "Such as TRIP-4"),
                Column("Title", "text"),
                Column("Purpose", "text"),
                Column("Status", "text", "Where it is in its approval"),
                Column("Days", "whole"),
                Column("Expected cost", "money"),
                Column("Spent", "money", "On the expense reports about it"),
                key("_form"),
            ),
            load_trips,
            TRIPS,
            sources={"travel_forms": "_form"},
            links={DATE: "Starts", "Employees": "_employee"},
        ),
    )
}
