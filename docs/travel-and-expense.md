# Travel & Expense

Employees plan trips with what they will cost, and report what they spent. Their manager approves first, and then Accounts Payable. What is approved goes to the accounting system by itself.

## From a trip to being paid back

1. **Plan a trip**, and add what it will cost: the flight, the hotel, the rental car and so on. Upload the quote for each, such as a screenshot or PDF from the airline.
2. **Submit** it. The manager opens the quotes and approves, and then Accounts Payable. Either can send it back with a note.
3. **Book** it with the airline, hotel or travel agency. OrinWon doesn't book anything. If the plan changes, take the trip back, change it and submit it again.
4. **Add expenses** with a photo or PDF of each receipt, during the trip or after it. They wait on the home page until they go on a report.
5. **Submit the expense report.** It is approved the same way, and shows what the trip was expected to cost.

A report without a trip works too.

## Who can do what

| Person | What they can do |
| --- | --- |
| Employee, in a group with "Own records only" for Travel & Expense | Their own trips, expenses and reports |
| Manager | Also sees and decides about what the people who report to them submit. The manager is the one in Populus |
| Accounts Payable group | Everything: all trips and reports, the second approval, and Setup |
| Admin | Everything, and can decide in place of a manager who is away or has no login |

- A login has to be connected to its employee in Populus.
- Nobody can approve their own. Outside of admins, nobody can give both approvals.
- Receipts and quotes are stored encrypted. Whoever can open a trip or report can open its files.

## In accounting

The last approval of a report posts, on that day:

- **A bill** for what the employee paid with their own money. The employee is added as a vendor, marked so that it never goes on a 1099. Pay it like any other bill.
- **A journal entry** for what was paid with a company card, against the account chosen in Setup.

Until the bill is paid, Accounts Payable can undo the approval, which voids both.

## Rules in Setup

- **Receipts** are needed from $75, as the IRS asks. Without one, a note has to say why.
- **Quotes** are needed for each cost of a trip from $75. Without one, a note has to say why.
- **Marks for the approvers**: no receipt or quote, above the usual limit of its kind, older than 60 days, or the same day, amount and merchant as another expense.
- **Mileage** is paid at the IRS's business rate of the day. The rates from 2020 to 2027 are there. Add the next one when the IRS publishes it.
- **Other currencies**: enter the exchange rate from the card statement.

## In the code

`sections/travel/expense/`: `forms.py` has trips and reports with their approval and posting, `expenses.py` has expenses, `costs.py` has what a trip will cost, `files.py` has receipts and quotes, and `access.py` has who may call what. The tables are in `database/023_travel_and_expense.sql`.
