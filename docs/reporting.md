# Reporting tool

Reports with charts, tables and slicers over the data of every section, built in the browser. It works much like Power BI: a list of fields, a canvas to drop them on, and formulas for numbers that aren't in the database.

## Open a report

**Reporting tool** lists your reports, the ones shared with you, and seven ready-made ones: Business overview, Profit and loss by month, Customers and invoices, Labor cost and hours, Budget against actuals, Travel spend, and People. A ready-made report only shows for someone who can see all the data in it.

- Click a bar, a row or a name in a legend, and everything else on the page is filtered by it. Click it again, or **Clear picks**, to undo.
- Double-click a bar to look inside it, when its maker put several fields there. The arrow at the top goes back up.
- The three dots on a visual show its numbers as a table, or save them as Excel or CSV. A file has up to 20,000 rows.
- **PDF** prints the page. Pick "Save as PDF" in the print window. A long table prints what is in sight, so use Excel for all of it.

The numbers are always the ones of this moment. A page that is open asks again with **Refresh**.

## Build a report

**New report**, or **Copy** on any report. Then click a field under **Data**, drag one onto the page, or add a visual first.

| Part | What it does |
| --- | --- |
| Page | Drag a visual by its title, and its corner to make it larger. With the keyboard, the arrow keys move it, Shift with an arrow key changes its size, and Delete removes it |
| Setup | The fields of the visual, its title, order and look. Click a number for its total, average or count, another name, or its share of the total |
| Filters | For one visual, the page, or all pages |
| Slicer | A visual that filters the page, as a list, buttons, a drop-down, dates or a range |

A chart shows at most eight colors. What is left goes together as "Other".

**Save** keeps it for you alone. **Name and sharing** shares it with everyone who can open Reports. Only its maker and admins can change a shared report.

## Data

| Section | Tables |
| --- | --- |
| Everywhere | Date |
| Accounting | Accounts, Customers and Vendors, Ledger, Invoices, Bills |
| HR | Employees, Credentials |
| Payroll | Labor Accounts, Hours, Paychecks, Paycheck Lines, Benefit Enrollments, Leave Balances |
| Finance | Budget |
| Travel & Expense | Expenses, Trips |

The tables are linked, so a date, an account, a person or a customer filters everything that belongs to it.

### New tables and fields

A table or column that is added to the database shows up under **Data** by itself, the next time that Reports is opened or refreshed. A new column joins the table that it belongs to, such as a region of customers in Customers and Vendors. A new table gets its own place, linked to the calendar, and to employees, customers and vendors, accounts or labor accounts where it points to them.

Only admins see a new field at first, with a lock beside it. **New fields**, a tab that only admins have, lists them with a check box for every user group. A group that is checked sees the field for every row, also when its people only see their own records elsewhere.

Private data stays out for everyone. The tool tells it by the names of tables and columns (such as `ssn`, `bank_account`, `password` or `birth_date`), and by Social Security and employer numbers in the text itself. The tab lists what was left out and why. A name can't always tell, so look at a new field before you check a group.

## Measures, columns and functions

Formulas are written as in [DAX](https://learn.microsoft.com/dax/), the language of Power BI. About 120 of its functions are there, and the editor explains each one, suggests names while you type, marks mistakes and shows the result.

| Kind | What it is | Example |
| --- | --- | --- |
| Measure | One number for whatever is on the visual | `DIVIDE([Net income], [Revenue])` |
| Calculated column | A value for every row, to group and filter by | `IF(Invoices[Total] >= 20000, "Large", "Small")` |
| Function | A formula with inputs, to use in other formulas | `ShareOf(part, whole)` |

A few more:

```
Last year's revenue     CALCULATE([Revenue], SAMEPERIODLASTYEAR('Date'[Date]))
Revenue so far          TOTALYTD([Revenue], 'Date'[Date])
Share of all customers  DIVIDE([Revenue], CALCULATE([Revenue], ALL('Customers and Vendors')))
Customers above 100,000 COUNTROWS(FILTER('Customers and Vendors', [Revenue] > 100000))
```

Everyone who builds reports can use them. A new name is put in the formulas that use it, and one that is used elsewhere can't be deleted. A formula stops when it takes more than 12 seconds.

What differs from Power BI: tables and links can't be changed in the browser, since they come from the database, two new tables aren't linked to each other, and there is no `EVALUATE`, no calculation groups and no visuals from others.

## Who sees what

A user group gets **Reporting** in two parts: Reports, and Custom fields and functions. "Read only" opens reports, and "Full access" builds them. See [User groups](user-groups.md).

That doesn't give anyone data. Every table and field asks for the same tab that shows it in its own section: paychecks need Payroll, bills need Bills in Accounting. Someone who only sees their own pay, time or trips doesn't get those tables. This is so for shared reports too: people without the access see a message in place of the number, and a filter on such a field doesn't tell what it was set to.

Logins, private keys, Social Security and taxpayer numbers, bank and tax details, birth dates, home addresses and uploaded files aren't fields, for admins either.

## For developers

`sections/reporting/tool/catalog.py` has every table and field. New ones in the database are found by `automatic.py`. To give one a better name, a description or the access of a tab, add a `Column` or `Table` to `catalog.py`, and its columns to `known.py`, which lists what isn't new.

In a migration, `COMMENT ON COLUMN … IS 'Private'` keeps a column out of reports, and any other comment explains it to readers. Write one for private data whose name doesn't say it. `ready.py` has the ready-made measures and reports, `functions.py` the functions for formulas.
