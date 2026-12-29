# Budget and forecast

The planning tool in the Finance tab. Its calculations are modeled on IBM's TM1: every number has a place in a cube, and only typed numbers are stored.

## Plans and templates

There can be several plans, chosen at the top of the page. Each has its own accounts, formulas, versions, scenarios, closed months, numbers and undo. Changing the setup of one leaves the others as they are.

**New plan** starts from a template, or copies the accounts and formulas of a plan you already have, without its numbers. To reuse a setup of your own, copy the plan that has it.

| Template | What is special about it |
| --- | --- |
| General company | Product and service sales, with payroll taxes that follow salaries |
| Online store | Orders times the average order, with product costs, refunds and payment fees as rates |
| Professional services | Billable hours times the hourly rate, and the share of hours billed |
| Software subscriptions | Customers times the monthly price, with hosting per customer |
| Household | Income, spending and what is left over |
| Start from scratch | Only income, costs and the result |

The templates are in `sections/finance/budget/templates.py`, with their example numbers. To add one, write another `Template` there and add it to `TEMPLATES`.

## The cube

In a plan, a number belongs to a **version**, an **account**, a **year** and a **month**.

| Version | What it holds |
| --- | --- |
| Actual | What happened. Import it from Accounting or a file, type it, or paste it from Excel |
| Budget | The plan for the year |
| Forecast | The latest expectation. Closed months show the actuals and can't be typed in |
| A scenario | A what-if on the budget or forecast. It stores only what differs, so other changes to its base still come through |

## How numbers are worked out

- **Totals** add up from the lines and months below them. An account can also subtract from its total, as costs do from income.
- **Formulas** work out one account from others, such as `[Salaries] * [Payroll tax rate]`. A formula for each month is added up into totals. Ratios such as a margin are worked out again for each total, because percentages can't be added up.
- **Actuals** skip the monthly formulas. Real payroll taxes are typed, and the rate is worked out from them.

## The two statements

Each plan has an **income statement** and a **cash flow**. The cash flow starts from the income statement's result, then adds and subtracts what changes cash without changing income: unpaid invoices and bills, stock, taxes, equipment, loans and owners' money. Those lines are typed in.

**Cash at the start** is typed for January only. Every later month starts with **Cash at the end** of the month before. Filling in a year from the year before starts it with that year's last amount.

An account is on the statement of the account at the top of its group.

## Importing and exporting

**Export** gives an Excel file with both statements, or the statement on screen as CSV.

**Import** reads an Excel (.xlsx) or CSV file. The top row has months, quarters or years, such as `Jan`, `Mar 2026`, `Q1` or `2026`, and the first column has the account names. Up to 19 lines may come before the header. Before anything is saved, the screen shows what will happen.

- A name that the plan has goes into that account, also as "Total …". For other lines you choose: add an account, put the line into an account that is there, or skip it. A first choice is suggested from the indents or headings in the file. Only admins can add accounts.
- Totals and formulas in the file aren't stored. They are compared with what the plan works out, and differences are listed. A total without any of its lines is shared out over them.
- Amounts for a quarter or year are shared out over the months. They're ignored where the file also has the months.
- If every cost in the file is negative, the costs are turned into positive numbers.
- Blank cells and closed months of a forecast stay as they are.
- An import is one change for **Undo**. Accounts it added stay.

### Actuals from Accounting

**Import**, then **Accounting**, fills the actuals of the months you choose from the ledger. Nothing is saved until you press Import, and the screen first shows how many amounts change.

- **Where accounts go**: every ledger account that isn't a bank account goes to a line of the plan. A line is suggested by the account's name and type. Admins can choose another line, add a new one, or leave the account out. The choices are saved for each plan, so the next import only needs a click.
- **New accounts** in Accounting show at the top the next time, if no line is suggested for them.
- **Cash flow**: what customers owe, unpaid bills, loans, equipment and owners' money come from the changes in those accounts. Loans, equipment and owners' money have one line for money in and one for money out. January's **Cash at the start** is what the bank accounts had at the end of December.
- **Interest and income taxes** go to the cash flow, because plans end with operating income.
- **Replacing**: importing again replaces those months with what the ledger has now, also after a transaction was changed or voided. Lines that no account goes to stay as they are.
- **Check**: operating income and the cash at the end are shown next to Accounting's. They match when no account is left out.
- **Closing**: an admin can close the months in the same step, so that the forecast uses the actuals.
- An import is one change for **Undo**. Lines it added, saved choices and closed months stay.

It doesn't happen by itself: after new transactions, import again.

## Typing on a total

The number is shared out over the cells below, in proportion to what they hold, or equally when they are all empty. Closed months stay as they are, and the open ones make up the difference. If a formula is part of the total, such as payroll taxes, the lines are set so that the total still comes out right.

- A rate, such as the payroll tax rate, is set to the same number everywhere below.
- A total that both adds and subtracts, such as operating income, can't be typed in.
- `+10%` or `-5%` raises or lowers the number. `1.5k`, `2m` and `(500)` work too.
- **Fill in** copies another version or year, averages the actuals, adds example numbers, or clears. An empty version also offers example numbers above the plan.
- Delete sets a cell to zero. In a scenario it brings back the base's number.

## Who can do what

People whose [user group](user-groups.md) has full access to Plan numbers can change numbers and scenarios. Admins, and groups with full access to Plans, accounts and closed months, can add, rename and delete plans, and change accounts and closed months, under **Set up**. **Undo** takes back your own latest change, except cells that someone has changed since.

## Where the code is

| File | What it does |
| --- | --- |
| `sections/finance/budget/cube.py` | Totals, formulas and sharing out |
| `sections/finance/budget/formulas.py` | Reads the formulas |
| `sections/finance/budget/store.py` | The database: `plans` and the `plan_…` tables, from `database/003` to `006` and `017` |
| `sections/finance/budget/files.py` | Reads and writes Excel and CSV files |
| `sections/finance/budget/imports.py` | Matches a file's lines to accounts and stores them |
| `sections/finance/budget/ledger.py` | Brings actuals in from Accounting |
| `sections/finance/budget/plans.py` | Adds, copies, renames and deletes plans |
| `sections/finance/budget/setup.py` | Changes accounts and scenarios |
| `sections/finance/budget/templates.py` | The templates and their example numbers |
| `sections/finance/budget/routes.py` | The addresses the screen calls |
| `web/src/budget/` | The screen |
