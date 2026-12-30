# Adding a page

A page is a Python function in a section's folder. You describe its fields, and return what to show. The website draws the form and the result, and runs the function again when a field changes.

Save this as `sections/finance/savings.py`, then run `npm run dev` in `web/` again:

```python
from orinwon.pages import Figures, Number, money

from . import section


@section.page(
    "Savings goal",
    "How much to put aside each month.",
    tags=["budget"],  # extra words for search
    goal=Number(label="Goal", start="6,000", prefix="$"),
    months=Number(label="Months", start="12", smallest=1, largest=600, whole=True),
)
def savings_goal(goal, months):
    return [Figures({"Save each month": money(goal / months)})]
```

`sections/finance/loan_payment.py` is a complete example.

## What you can use

| Field | Your function receives |
| --- | --- |
| `Field(label=…)` | Text |
| `Number(label=…)` | A `Decimal`, or an `int` with `whole=True`. Also takes `smallest`, `largest`, `prefix` and `suffix` |
| `Choice(label=…, options=[…])` | The chosen option |
| `Day(label=…)` | A `date` |

Every field also takes `start`, its first value, and `hint`, a line shown below it.

| Result | What it shows |
| --- | --- |
| `Figures({"Label": "value"})` | Key numbers, the first one largest |
| `Table(title, columns, rows)` | A table |
| `Text("…")` | A paragraph |

To tell the person that something they typed can't work, raise `InputError("…")`.

A page can use Python packages that work in a browser. Those that [come with Pyodide](https://pyodide.org/en/stable/usage/packages-in-pyodide.html), such as pandas, go in the first list of `demo/packages.json` with the packages they need. Others that are written only in Python go in the second list, with the address and checksum of their file on PyPI.

## Listing a page before it is built

In the section's `__init__.py`:

```python
section.planned("Savings goal", "How much to put aside each month.")
```

## When a form and a result aren't enough

`section.screen(…)` lists a page that has its own screen, written in TypeScript, and its own addresses on the server. Its `areas` are the tabs that a [user group](user-groups.md) can be given, and its `rules` say which of them each address needs. An address without a rule is for admins only. `sections/finance/budget/` is an example. Its screen is in `web/src/budget/`, and `web/src/ToolPage.tsx` connects the two.

## Adding a tab

1. Copy a folder in `sections/`, such as `hr`, to a new name such as `technical`. Change the names in its `__init__.py`.
2. Add `"technical"` to `TABS` in `sections/__init__.py`.
3. Choose its icon in `web/src/icons.tsx`, then run `npm run build` in `web/`. Until you do, it shows a folder.

## Changing the database

Add a numbered file such as `database/002_invoices.sql`. It runs the next time someone opens the demo, which then starts with a new example. Don't edit files that have already run.

## New tables and reports

Tables and columns that a migration adds show up in the reporting tool by themselves, for admins first. Mark private ones with `COMMENT ON COLUMN … IS 'Private'`. See [Reporting tool](reporting.md#new-tables-and-fields).
