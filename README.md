# OrinWon demo

A demo of OrinWon, a website for the parts of a business: Finance, Accounting, Payroll, Travel & Expense, Reporting and HR. It has a made-up company in it to play with: budgets, a year of bookkeeping, timecards, pay runs, leave, benefits, trips, expense reports and HR records.

**Try it:** https://multioscoder-lk.github.io/OrinWon_Simulator_Test/

There is no server. OrinWon's own Python code and its PostgreSQL database run inside the visitor's browser, so the demo can live on GitHub Pages, and everyone gets a copy of their own.

## What visitors should know

- **Everything is made up:** the company, the people and the numbers. Don't enter real ones.
- **Changes stay in the browser** for 7 days, or until the demo is updated. **Start over** at the top brings back a new example. A second tab gets a separate copy that lasts until it is closed.
- **No email is sent.** **Emails** at the top shows what people would have received.
- **The tax figures** cover 2020 to 2027. Nobody has certified them, so don't pay anyone by them. From 2028 the made-up company stops at the end of 2027, until the figures are updated.

It needs a recent version of Chrome, Edge, Firefox or Safari.

## Run it on your computer

You need [Node.js](https://nodejs.org/) 24 or newer.

```
cd web
npm ci
npm run dev
```

The first start downloads Python for the browser and its packages, about 7 MB. Each file is checked against a known checksum.

| Command, in `web/` | What it does |
| --- | --- |
| `npm run dev` | Starts the demo with live reload for changes to `web/src`. Start it again after changing Python code |
| `npm test` | Runs OrinWon's tests on the same Python and PostgreSQL that the demo uses |
| `npm run build` | Makes the website in `web/dist` |

## Put it on GitHub Pages

In the repository's **Settings**, under **Pages**, set the source to **GitHub Actions**. Every push to `main` then runs the tests and publishes the website, as described in `.github/workflows/pages.yml`.

## Shared tax data file

`web/public/tax-data.json` has the published federal, state and local payroll tax figures of 2020 to 2027, each with a link to its source. Update Tax Data in OrinWon downloads it from <https://multioscoder-lk.github.io/OrinWon_Simulator_Test/tax-data.json> and compares it with its own figures. It has nothing about any company. It is not tax advice.

Any AI agent that can open web links can read it, or look up new figures for it. [The guide](web/public/tax-data-guide.md) explains the format and has a prompt to paste.

## Folders

| Folder | What it is |
| --- | --- |
| `sections/`, `orinwon/`, `database/` | OrinWon's pages, login and tables, the same as in the real website |
| `web/` | The look of the website (TypeScript, React) |
| `web/src/demo/` | The start page, the strip at the top, and what runs the server in the browser |
| `sample/` | The made-up company, the same as in the real website |
| `demo/` | The demo's two logins, its inbox, its sample trips, and a stand-in for the database driver |
| `tests/` | OrinWon's tests |

What the tools do is in [docs/budget-and-forecast.md](docs/budget-and-forecast.md), [docs/accounting.md](docs/accounting.md), [docs/payroll.md](docs/payroll.md), [docs/travel-and-expense.md](docs/travel-and-expense.md), [docs/reporting.md](docs/reporting.md) and [docs/populus.md](docs/populus.md). Who can open what is in [docs/user-groups.md](docs/user-groups.md). The made-up company is in [docs/sample-data.md](docs/sample-data.md). Adding a page is in [docs/adding-a-page.md](docs/adding-a-page.md).

## How it works

1. `web/src/demo/worker.ts` starts [PGlite](https://pglite.dev/) (PostgreSQL) and [Pyodide](https://pyodide.org/) (Python) beside the page.
2. `demo/server.py` starts OrinWon and, the first time, adds the made-up company in `sample/`.
3. The page's requests go to that worker instead of over the network. `demo/driver/` passes the SQL to PGlite, because the usual driver, psycopg, can't run in a browser.
