# Accounting system

The ledger in the Accounting tab. It works the way larger accounting systems do: every transaction posts to one general ledger, and every number on a report opens the transactions behind it.

## Transactions

Each one is a set of lines whose debits and credits are equal. A journal entry shows its difference while it is typed, including lines from a file, and can't be saved until there is none. The server and the database refuse any other.

| Transaction | Number | What it posts |
| --- | --- | --- |
| Journal entry | JE1001 | The lines you type |
| Invoice | INV1001 | Debits accounts receivable, credits the income accounts on its lines and sales tax payable |
| Customer payment | PMT1001 | Debits the bank account, credits accounts receivable |
| Bill | BILL1001 | Debits the accounts on its lines, credits accounts payable |
| Bill payment | PAY1001 | Debits accounts payable, credits the bank account or credit card |

- **Payments** are records of money that moved elsewhere. Each pays one or more invoices or bills, in full or in part, up to what is left.
- **Changing**: journal entries, invoices and bills can be edited. A payment can't, so void it and enter it again. An invoice's total can't go below what is already paid.
- **Expense reports** from Travel & Expense post a bill and a journal entry when they are approved. Undo the approval there to void them. See [travel-and-expense.md](travel-and-expense.md).
- **Voiding** takes a transaction out of every balance. It stays on record with its number. An invoice or bill with payments can be voided once its payments are.
- **History** on each transaction says who created, changed or voided it, and what was there before.
- **Opening balances** go into a journal entry. Its lines can come from an Excel or CSV file with the columns Account, Debit and Credit, or Account and Amount. Enter unpaid invoices and bills one by one instead of as one amount, so that payments can be matched to them.
- Journal entries from [timekeeping and payroll](payroll.md) can only be changed or voided there.
- A journal line on accounts receivable needs a customer, and one on accounts payable needs a vendor.

## Reports

| Report | How it is worked out |
| --- | --- |
| Income statement | Income and costs over a period, by month or quarter, or compared with the period or year before |
| Balance sheet | Everything up to a day. Net income of earlier fiscal years is part of retained earnings without a closing entry |
| Cash flow statement | Direct method: the cash that came in and went out, from the transactions that went through a bank account |
| Trial balance | Balances on a day. Income and expenses count from the start of the fiscal year |
| Unpaid invoices and bills by age | By days past due. The total equals accounts receivable or payable on the balance sheet |
| Account register | One account's lines, with the balance after each |

Every report and list can be exported as Excel or CSV.

### Cash flow statement

- **Cash** is every account of the type Bank. Moving money between two of them isn't cash flow.
- **What a payment was for** comes from the invoice or bill it pays, or from the other lines of a journal entry. A bill for equipment is an investing activity when it is paid.
- **Something that isn't cash** is left out, such as depreciation, or the part of an opening entry that didn't go through a bank account.
- **Paying with a credit card** isn't cash until the card itself is paid, and then it counts as paid to vendors.
- **Each account's line** follows from its type. An admin can choose another one for an account in the chart of accounts, such as Paid to employees for an expense account about wages.
- **The end balance** is read from the bank accounts, and the report warns if it doesn't match the start plus the change.

## Reconciling

**Reconcile** compares any account with an outside record, such as a bank statement, for a range of dates.

- **The statement** is an Excel or CSV file with the columns Date and Amount, or Date with Deposits and Withdrawals, or Date with Debit and Credit. Without a file, tick off the lines that are on the statement.
- **Matching** happens by itself for equal amounts when the statement's day is from 3 days before to 10 days after the ledger's. Anything else is matched by hand. Several ledger lines can go with one line of the statement, such as checks deposited together.
- **Fell off** lists what is only in the ledger and what is only on the statement. Something only on the statement, such as a bank fee, can be added to the ledger from there.
- **Unexplained** is what is left between the two balances after both lists. It isn't zero when the typed balance is wrong or the file misses lines.
- **Finishing** needs every line of the statement matched and no difference. What is only in the ledger, such as a check that isn't cashed, carries over to the next statement.
- **The first one** starts from the ledger's balance before its first day, so everything earlier counts as reconciled. Each later one starts where the last one ended.
- **After finishing**, its transactions can't be changed or voided. An admin can reopen an account's latest reconciliation.

## Vendor 1099s

The **1099s** tab works out who gets a Form 1099-NEC or 1099-MISC for 2020 to 2027, and prints them on the IRS's own PDF forms.

- **What counts** is what was paid in the year, by the day of the bill payment. A part payment is spread over the lines of its bill. Payments from a credit card account are left out, because the card company reports those on Form 1099-K.
- **Which box** follows the account of the bill's line when the account has one under Accounts, and otherwise what the vendor is paid for. Things that are kept or sold are left out.
- **Who gets one** follows the vendor's W-9, on the vendor's page. Corporations only get one for medical payments, legal services and settlements.
- **Limits** for services, rent and most other payments are $600 up to 2025, $2,000 for 2026 (the One Big Beautiful Bill Act) and $2,100 for 2027. Royalties stay at $10, and settlements paid to an attorney at $600. Some states have lower limits, which this doesn't check.
- **New boxes since 2026** for cash tips, the tipped occupation code and overtime are filled in by hand on the vendor's 1099.
- **Issuing** keeps the forms as they are. When a payment changes later, the vendor shows as changed. Issuing again marks the new form as corrected. Take back is for forms that nobody has yet.
- **Printing** gives Copy B with its instructions, and Copy 2 when there is state income. The vendor's number is masked, which the IRS allows. The copies for a state have the full number, and only admins can print them.
- **Filing** happens elsewhere. The IRS doesn't accept a printed Copy A from a PDF. Use its free website IRIS, with the download that has full numbers, or its red paper forms. From 10 returns a year, W-2s included, it has to be online.

Payments made by journal entry aren't counted. The vendor's 1099 says so when an entry names them, and the amount can be added by hand.

## Setup

Only admins, and [user groups](user-groups.md) with full access to those tabs, can change the chart of accounts, the company's name, the month the fiscal year starts, and which months are closed. Nothing dated in closed months can be added, changed or voided. An account with transactions can be made inactive, but not deleted.

**Account types** group accounts in lists and on the statements. Admins can add, rename, reorder and retire them.

- **Place on the statements**: each type has one, such as Operating expenses, or Current assets for cash in the bank. That also decides whether the normal balance is a debit or a credit, so the statements always balance.
- **Added types** show as a group with a total of their own inside that section. The section's name and the standard statement layout stay as they are.
- **An account** can change to another type with the same place at any time, and to any other type only while it has no transactions.
- **Retiring** a type means it can't be chosen any more. Accounts that have it keep it. An added type can be deleted once no account has it.
- **The 15 standard types** can be renamed, reordered and retired, but not deleted or moved. Accounts receivable and Accounts payable can't be retired, because the system posts to them.

**Add example numbers** shows while there are no transactions. It posts about nine months of a made-up company through the same rules as real entries. **Remove example numbers** in Setup deletes those and nothing else.

## Not included

Items and inventory counts, purchase and sales orders, credit memos, bank feeds, approvals, several companies or currencies, and emailing invoices. The budgeting tool can [import its actuals from here](budget-and-forecast.md#actuals-from-accounting).

## Code

`sections/accounting/ledger/` has the server side. `books.py` is the only place that writes to the ledger, and `reports.py` works out the statements. `cashflow.py` works out the cash flow statement. `vendor_1099s.py` works out the 1099s, `rules_1099.py` has the rules of each year, and `forms_1099.py` fills in the IRS's forms in `sections/accounting/forms/`. `reconcile.py` compares accounts with outside records. The screens are in `web/src/ledger/`, and the tables in `database/007_accounting.sql`, `008_reconciliation.sql`, `009_cash_flow_statement.sql`, `010_account_types.sql` and `022_vendor_1099s.sql`.
