# User groups

Admins make groups on the Admin page, under User groups. A group says what its people can do in each section, in each application, and in each tab of an application. Admins are never limited by one, and people in no group can't open anything.

| Level | What it allows |
| --- | --- |
| Full access | See and change everything there |
| Read only | See and download, but not change. Buttons that change something are hidden |
| Own records only | For Payroll, HR and Travel & Expense: your own timecard, pay, leave, record, trips and expense reports. In Travel & Expense, managers also decide about those of their people |
| Unavailable | It isn't in the menus, in search or at its address |

Access to Reporting doesn't open any data by itself. Each table there also needs access to the tab that it comes from. See [Reporting tool](reporting.md#who-sees-what).

- **What a group doesn't say** about a tab follows its application, and then its section. So "Accounting: read only" with "Bills: full access" is a whole group.
- **In more than one group**, a person gets the most that any of them allows.
- **People** are added by their login, or as an employee. An employee without a login can be added ahead of time, and the group counts once their login is connected in Populus.
- **New logins** are listed at the top of User groups until they are in one.

## Accounts Payable

This group is there from the start. It can't open Finance, Payroll or HR, can read all of Accounting, and has full access to journal entries, bills, bill payments, vendors, and Travel & Expense. That lets it look at vendor 1099s, and an admin can give it full access to the 1099s tab so it can issue them. Its people don't see their own timecard and pay, because Payroll is unavailable to them. To change that, put them in a second group with Own records only for Payroll.

## In the database

`user_groups` has each group and its access, by address: `{"accounting": "read", "accounting/accounting-system/bills": "full"}`. `user_group_members` has who is in each one. Every call to an application is checked on the server against the rules in that application's `access.py`.
