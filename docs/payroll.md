# Timekeeping and payroll

Three tools in the Payroll tab that work from the people in [Populus](populus.md), the HR record. Timekeeping collects hours by labor account. Payroll turns them into paychecks. The [calculator](#paycheck-and-tax-calculator) shows what a paycheck would be. The first two post to the [accounting system](accounting.md) and create the ledger accounts they need.

**Check the results before you pay anyone.** Nobody has certified these calculations, and the tool doesn't send money or file returns.

## From hours to the ledger

1. People punch in and out, or an admin fills in timecards. Each shift has a labor account.
2. An admin approves the timecards of a pay period and exports them. This posts wages as an expense for each labor account and kind of pay, and owes them in Accrued wages.
3. A pay run takes the exported hours and salaries. It works out taxes, deductions and contributions, and shows them as a draft that is worked out again each time it is opened.
   Hours are paid by the run of their own period. Someone left out of a finished run gets those hours in the next one.
4. Finishing the run stores the paychecks and posts them. What is owed to tax agencies and plans stays under To pay until it is recorded as paid.

| Entry | Debits | Credits |
| --- | --- | --- |
| Time export, on the period's last day | Wages by labor account and kind of pay | 2310 Accrued wages |
| Time correction, on the day it is posted | The difference in wages, or a credit | The difference in 2310, or a debit |
| Pay run, on the pay day | Accrued wages, salaries, employer taxes (6051 on), contributions (6101 on) | Taxes payable (2320 on), deductions (2350 on), contributions payable (2375 on), the bank account |

- **Accounts** are made the first time something needs one. An admin can point any of them to another account under Ledger accounts.
- **Undoing**: void a run or an export where it was made. Runs of a year are voided newest first, because later ones count on the totals before them.
- **Privacy**: admins see everyone, and so do [user groups](user-groups.md) with access to Payroll. People whose group has Own records only see their own timecard and pay statements once an admin connects their login.

## Pay periods

Admins make pay period codes under **Pay periods**, in Timekeeping or Payroll: how often people are paid, the first day of a period, and how many days after it the pay day is. Weekly, every two weeks, twice a month and monthly can be used side by side.

- **People** have one code at a time. Another one counts from the start of one of its periods that isn't paid yet, so no day is paid twice or left out. People who are hired get the code chosen on the hire form.
- **A single pay day** can be moved, for example because of a holiday. The pay run that is started next uses it.
- **Timecards, exports and pay runs** are for one code. A code that was used can't be deleted; make it inactive instead.

## Retro pay

When a pay change in [Populus](populus.md) starts on a day that is paid already, payroll works out the difference for every paid period since then, with overtime and added pay for people paid by the hour. Before saving, the form shows the amount of each period and asks how to pay it:

- **With the next paycheck**, as a line of its own for each period, or
- **On a separate check**, as a draft pay run for that person only.

Until it is paid, it can be switched under Pay runs, Retro pay to be paid. It is taxed like a bonus, at the flat federal rate, on the day it is paid. If the change lowers the pay, the next paycheck takes the difference off. Undoing the pay change takes back retro pay that isn't paid.

## Correcting time that was exported or paid

1. Open the timecard under Timekeeping and choose Correct next to the day. It asks for a reason.
2. Approve the timecard again, and choose Post corrections for that pay period. Only the difference is posted, as a journal entry of its own.
3. If the period was paid already, the next regular run pays the difference or takes it off, as lines that name the period. If not, it goes with that period's own run.

- **Nothing is overwritten.** The export, its entry and finished paychecks stay as they were. Corrections lists every change with the hours before and after, who made it, when and why, its entry and the run that paid it. The timecard shows exported, corrected and paid hours side by side.
- **A change of hours can change overtime**, also of other days of that workweek. If the workweek goes on in the next period and that one is exported, its timecard is checked again too. Hours are worked out with the overtime rules that Setup has now.
- **More taken off than the pay covers**: the run says so and can't be finished for that person. Add pay or leave them out, and a later run takes it off.
- **Overpaid in an earlier year**: the run warns. Taxes and the W-2 of that year need a correction that isn't made here. Taking an overpayment of an earlier quarter of the same year off later pay lowers the later quarter's wages. Ask an accountant whether to use Form 941-X instead.
- Undo last correction takes back the newest one as long as it isn't paid. The changes to the timecard stay.

## Pay types

Admins decide the extra pay that a union contract or an SCA wage determination asks for, under Pay types in Timekeeping or Payroll. It is for people who are paid by the hour.

| For | Usual example | On the paycheck |
| --- | --- | --- |
| Shift differential | $2.50 more an hour from 6 PM to 6 AM | Added pay |
| Hazard pay | 8% more when an admin chooses it for a shift | Added pay |
| Weekend or holiday | 1.5 times the usual rate on Saturdays | Takes the place of overtime |
| Double time | Twice the usual rate when an admin chooses it for a shift | Takes the place of overtime |

- **Which hours**: found by weekday and time, or chosen on the timecard. A night belongs to the day it begins on. It can count for the hours in that time, or for all of a day's work when most of it is in that time.
- **Who**: people under the agreements it names, from Populus, or everyone when it names none. The agreement that someone was under on that day counts.
- **Added pay** comes on top of the usual rate, and its hours are on another line too. It raises the overtime rate: the week's added pay is averaged over the hours worked, and overtime gets half of that more, on the line "Overtime on added pay". Weekend pay and double time below time and a half, or in dollars, are added pay too.
- **Time and a half or more** for a weekend, holiday or double time counts as overtime pay already. For each hour the higher of the two rates is paid, not both. An hour that is overtime at the same rate anyway stays on the Overtime line. Those hours of weekend, holiday or double time don't push later ones over 40. If a differential in the same week makes 1.5 times the full rate higher, "Overtime on added pay" has the difference. A contract that stacks both rates has to be paid as added pay.
- **Changes** start on a day after the last exported one, so that paid time stays as it was. A type that was used can't be deleted; give it a last day.
- **Overtime premium**, for box 12 code TT, is half of the full rate, with added pay, for the hours over 40.

Sources: 29 CFR [778.115](https://www.law.cornell.edu/cfr/text/29/778.115), [778.202](https://www.law.cornell.edu/cfr/text/29/778.202), [778.203](https://www.law.cornell.edu/cfr/text/29/778.203) and [778.207](https://www.law.cornell.edu/cfr/text/29/778.207), and [IRS FS-2026-13](https://www.irs.gov/pub/taxpros/fs-2026-13.pdf). No rate is built in, because each contract and wage determination has its own.

## Leave

Admins decide the kinds of leave under Timekeeping, Leave: PTO, sick leave, jury duty, unpaid leave or any other. Each is paid or unpaid, and has rules for how it is earned.

| Earned | When it is added |
| --- | --- |
| For hours worked, such as 1 hour for every 30 | On the last day of each pay period, from its timecards |
| The same each pay period | On the last day of each pay period |
| All at once, each year | On January 1 or the day someone was hired |
| Only what an admin adds | With an adjustment |

Rules can also give more after so many months of work, stop at a highest balance, limit what carries over into the next year, and set a number of days before new employees can take it. A type without rules has no balance, which suits holidays.

- **Months count from the hire date** in Populus. A month is complete on the same day of the next month, or on that month's last day. After a pay period, someone earns what their months on its last day give. A leave page shows the months, the rate now and the day it goes up.
- **Where balances show**: on each timecard, next to where leave is entered, on an employee's own page and on the pay statement, which keeps the balances from when its run was finished.
- **A balance is never typed over.** It is worked out from the rules, the timecards and the adjustments each time. Correcting a timecard corrects the balance too, also after it was paid. Each change to leave stays in the person's history, with who made it, when and the balance before and after.
- **Leave that isn't there** can't be entered, unless the type's rules let a balance go below zero. Leave on later days counts.
- **New rules start on a day.** What was earned before that day stays. To correct rules that were wrong, save them with the day they started on.
- **Starting out**: set each person's balance from the old system with Adjust balance.
- **Someone with a salary** counts as working 8 hours on each weekday, less their leave. Paid leave doesn't change their pay. Unpaid leave takes 8 hours for one workday off the salary. For people who are exempt from overtime, federal rules allow that only [in some cases](https://www.law.cornell.edu/cfr/text/29/541.602), mostly for full days.

Many states and cities say how much sick leave has to be earned, carried over and shown. [California](https://www.dir.ca.gov/dlse/Paid_Sick_Leave.htm), for example, requires at least 1 hour for every 30 worked. The site doesn't check the rules against the law.

## Benefits

Under Payroll, Benefits, an admin sets up each plan: medical, dental, 401(k), FSA, HSA, life insurance, or another deduction. People are enrolled on their employee page.

- **Coverage levels**, such as Employee only or Family, have a cost for the employee and the employer, per month or per paycheck. A monthly cost is multiplied by 12 and divided by the year's paychecks. New costs apply from a pay day, so next year's can be entered ahead.
- **Enrollments have a first and a last pay day.** Enrolling someone again in a plan ends the earlier enrollment the day before, which stays on record.
- **Limits of the law** for 401(k)s, FSAs and HSAs stop the deduction by themselves. An HSA uses the family limit. For self-only coverage or people old enough to put in more, enter their own limit.
- **Form W-2**: the cost of health coverage goes in box 12 with [code DD](https://www.irs.gov/affordable-care-act/form-w-2-reporting-of-employer-sponsored-health-coverage) for plans marked so, and dependent care in box 10. Only what went through pay runs counts.
- **Benefits by employee**, under Reports, adds up both sides for any pay days.

Sources of the limits: IRS [Revenue Procedure 2025-32](https://www.irs.gov/pub/irs-drop/rp-25-32.pdf) and [2026-35](https://www.irs.gov/pub/irs-drop/rp-26-35.pdf) for health FSAs, [2026-24](https://www.irs.gov/pub/irs-drop/rp-26-24.pdf) for HSAs, and [Publication 15-B](https://www.irs.gov/pub/irs-pdf/p15b.pdf) for dependent care. The HSA limits of 2020 weren't checked against an official page.

## Taxes

Every figure is stored by place and year, with a link to its source. **Taxes** in Payroll shows them. When new figures are published, **Update Tax Data** looks them up, or an admin enters them with **Enter 2027** or **Correct**. Neither needs a change to the code.

| What | Years | How a paycheck uses it |
| --- | --- | --- |
| Federal income tax, Social Security, Medicare, unemployment | 2020 to 2027 | Percentage method of IRS Publication 15-T |
| Income tax brackets, deductions and exemptions of the federal government, 50 states and DC, by filing status | 2020 to 2027 | To look up, and for withholding before 2026 |
| Withholding formulas of the 42 states with an income tax | 2026, and 2027 for 31 of them | State income tax |
| State unemployment: wage base, lowest and highest rate, rate for new employers | 2020 to 2027 | The wage base, at your own rate |
| Disability, family leave and similar programs in 17 states and DC | 2020 to 2027, from the year each began | Employee and employer shares |
| 156 cities, counties and transit districts | 2020 to 2027 | For employees who have the place on their page |

### Update Tax Data

1. On the Taxes page, choose **Update Tax Data**. The site downloads the shared tax data file and compares it with its own figures, for every place and year. This takes a few seconds.
2. What is new or different waits under To decide, next to the figures of now, with a link to its source.
3. Accept or decline it. Nothing counts for payroll before that. What was declined shows again the next time.

- **The file** has published federal, state and local figures with their sources, and nothing about any company. Every copy of OrinWon reads the same one. Its address is `TAX_DATA_URL` in `.env`, and without one the file next to the demo website.
- **What is sent**: nothing. The site only downloads it.
- **What is refused**: figures without a source, and ones that don't have the form that payroll calculates with. Amounts that moved by more than half, and sources that don't look like a government site, are marked.
- **What an admin entered** stays while the file doesn't have it. Where the two differ, the admin decides.
- **Accepted figures** show who accepted them and the source. Undo changes goes back to the built-in ones.
- **It is only as new as the file.** When a state changes a rate, the button finds it once the file has it.

**To update the file**, look the figures up on the official pages, add them to `sections/payroll/taxes/published.json`, and set its day. Then run `.venv/bin/python -m sections.payroll.engine.taxfile tax-data.json`, which checks every figure, and publish the result.

A new federal year needs both its brackets and its other figures before a pay day can be in it. The tax forms of a new year, W-2 and 941, still have to be added to the code.

### What isn't published yet

A year without figures says so. It is never filled in with those of the year before. On a pay day in that year, payroll uses the latest earlier figures and the pay run says which.

As of December 26, 2026, these are missing for 2027:

- Withholding formulas of Arkansas, Delaware, Georgia, Hawaii, Louisiana, Maryland, Massachusetts, Mississippi, New Mexico, North Dakota and Rhode Island, and the withholding table of New York City
- The unemployment wage base of Hawaii, Louisiana and New Mexico, and the range of unemployment rates of every state
- Some yearly brackets or deductions: Arkansas, California, DC, Idaho, Louisiana, Maine, Maryland, Massachusetts, Nebraska, North Dakota, Ohio, Oregon, South Carolina, Vermont and Wisconsin

Older gaps: Vermont's standard deduction of 2020, and 2020 rates of the Indiana counties, Yonkers, Wilmington, Louisville, Lexington, TriMet and Lane transit.

### State unemployment

Each state gives every employer a rate of its own. Enter it under Taxes. Until then the tax is left out, and the pay run says so. Federal unemployment is 0.6%. Employers in states with unpaid federal loans owe more with Form 940. The Taxes page lists those states, but paychecks don't include it.

### Local taxes that are built in

| State | Places |
| --- | --- |
| Indiana | All 92 counties |
| Maryland | All 23 counties and Baltimore City |
| Michigan | 24 cities |
| New York | New York City, Yonkers |
| Pennsylvania | Philadelphia |
| Delaware | Wilmington |
| Missouri | Kansas City, St. Louis |
| Kentucky | Louisville, Lexington |
| Colorado | Denver, Glendale, Greenwood Village, Sheridan |
| Oregon | TriMet, Lane transit, Metro supportive housing, Multnomah preschool |

**Not built in:** cities and school districts in Ohio, every other place in Pennsylvania and Kentucky, cities in Alabama, school district surtaxes in Iowa, the New York commuter tax (MCTMT), Seattle's payroll taxes, and other smaller ones. Add one with a single rate under Taxes, Other taxes.

### Choices in the calculation

- The state where someone **works** decides their taxes. Agreements between neighboring states, and tax for a home state, aren't handled.
- 401(k) contributions lower every state's taxable wages except Pennsylvania's. Health plans and FSAs don't lower New Jersey's, and health savings accounts don't lower California's or New Jersey's.
- Philadelphia, Wilmington, Kansas City and St. Louis tax wages before 401(k) contributions. Louisville and Lexington tax all wages. Other places use the state's taxable wages.
- A bonus is taxed by the state as what it adds to a year's tax. Some states also allow a flat rate, which isn't used.
- Someone married who files separately is withheld as single, as on the federal Form W-4.
- State forms with several kinds of allowances have one field for all of them.
- Programs that depend on the size of the employer count active employees.
- Before 2026, state income tax follows the brackets of the yearly tax instead of the state's withholding formula, and the run says so.

### Every year

1. In December, and again in January, run Update Tax Data for the new year.
2. Check what is new against the sources and accept it. Enter what the file doesn't have.
3. Enter your own unemployment rates from the states' notices.

The site refuses a pay day in a year without federal figures.

Figures were gathered with the help of the parameters of [PolicyEngine US](https://github.com/PolicyEngine/policyengine-us), an open tax model, the Labor Department's yearly [tax tables of state unemployment](https://oui.doleta.gov/unemploy/statelaws.asp), and the states' own withholding guides, which count where they differ. The tests repeat examples that the IRS, California, Illinois, Montana, New York, Oregon and Oklahoma print in theirs.

## Paycheck and tax calculator

Works out one paycheck and a full year of them, for a salary or hourly pay, on any pay day from 2020 to 2027. It saves nothing, so trying a raise or another state changes neither Populus nor Payroll.

| Start from | Who can |
| --- | --- |
| Any employee's pay, tax forms and benefits | Admins |
| Their own | Employees whose login an admin connected in Populus |
| Typed numbers | Everyone |

- **The same calculation as a pay run**: both call `work_out_check` in `engine/runs.py`, with the same figures, the admin's corrections of them, other taxes and your unemployment rates.
- **An employee's record** is taken as of the next pay day. Hourly pay starts with the hours per week in Populus, not with a timecard. Hours past the weekly limit in Setup start as overtime.
- **Limits of the year** count on from what an employee was paid before the pay day. Typed numbers start from nothing.
- **Full year** adds up a year of paychecks like this one from January on, so that Social Security and other taxes stop where they should. Extra pay counts once. It is what is withheld, not what a tax return comes to.
- **Left out**: Forms W-4 from before 2020, nonresident aliens, people exempt from Social Security or Medicare, leave, and cash tips.

## Social Security numbers

An employee's page takes the full number, or only its last four digits.

- **Storage:** the full number is encrypted with a key made from `ORINWON_SECRET` in `.env`. The database and its backups have only the encrypted number and the last four digits. Whoever has both `.env` and the database can read the numbers, so keep `.env` apart from backups. Without `.env` nobody can.
- **Masked by default:** every screen and file shows XXX-XX-1234. Admins can choose to show the full number on an employee, a W-2 and a state's return, and pick a download with full numbers. The site doesn't keep track of who looked.
- **Employees' W-2s** are masked, unless Employer details says to show the full number. The IRS allows masking on employees' copies, but [not on Copy A](https://www.irs.gov/instructions/iw2w3) or on anything filed electronically with the Social Security Administration. States decide for themselves what they accept.
- **Downloaded files aren't encrypted.** Delete them once they are filed.
- Typing only four digits takes the place of a full number, which removes it. If a W-2 was filed with a wrong number, correct it with Form W-2c.

Before the site is reached from other computers, it needs HTTPS. Until then only use it on this one.

## Tips and overtime premium

Every paycheck records what the deductions for tips and overtime (2025 to 2028, One Big Beautiful Bill Act) need. The amounts are still taxed on the paycheck; the employee takes the deduction on their own return.

- **Tips paid with the paycheck** were collected by the company, such as card tips. They are paid out from 2315 Tips held for employees.
- **Cash tips already received** are taxed but not paid again. If the pay can't cover the tax on them, income tax is cut first, then Social Security and Medicare. What is missing is taken from later paychecks of the year, and the rest is shown in box 12 with codes A and B.
- **Occupation**: each tip has a Treasury Tipped Occupation Code, or 000 when the occupation isn't on the list. The employee's page has the usual one.
- **Overtime premium** is half the rate, with [added pay](#pay-types), for the hours over 40 in the workweek, the part that the Fair Labor Standards Act requires. Overtime that only a state requires, such as after 8 hours in a day, doesn't count. People marked as exempt have none.

## Quarterly returns

Under Quarterly taxes, each quarter has Form 941 and one report for each state that someone was paid in. Everything counts by pay day and comes from finished runs. **The site sends nothing.** The IRS takes electronic returns only through [software and providers it approved](https://www.irs.gov/businesses/e-file-employment-tax-forms), and states through their own sites.

- **Form 941**: the figures by line, and the IRS's own form of 2026 filled in as a PDF to check, sign and mail, with Schedule B for semiweekly depositors. The signature, the designee and the bank details for a refund stay empty. Lines 8 and 11 aren't tracked.
- **Deposits**, line 13, are the payments recorded under To pay for the federal taxes on the form. They count against the oldest quarter first.
- **Deposit schedule**: worked out from the taxes of the lookback period, or chosen by an admin if payroll ran somewhere else then.
- **States**: hours, wages, wages over the limit and withheld tax by employee, the unemployment tax at your rate, other state and city taxes, and how many people were paid for the 12th of each month. These are figures to enter, with a list to download. No state's upload format is built in.
- **Checks**: from the gross pay of the runs to the wages on the form, and each tax of the runs next to what their entries posted.
- **Mark as filed** keeps a copy of the figures. If a run of the quarter changes later, the return says so.

States need full Social Security numbers. Choose the download that has them.

The reports, dates and filing sites of 18 states were checked on official pages on December 26, 2026 (`taxes/filings.json` has the links): California, Florida, Georgia, Illinois, Massachusetts, Michigan, Minnesota, Missouri, New Jersey, New York, North Carolina, Oregon, Pennsylvania, South Dakota, Texas, Utah, Virginia and Washington. Other states show the usual date, the last day of the next month, and say that it isn't confirmed. Each state decides how often withheld income tax is due.

Every year, add the new Form 941 to `sections/payroll/forms/`, check its lines and field names against `irs_forms.py`, and look at the states' pages. Sources: [Form 941](https://www.irs.gov/pub/irs-pdf/f941.pdf), its [instructions](https://www.irs.gov/instructions/i941) and [Schedule B](https://www.irs.gov/pub/irs-pdf/f941sb.pdf).

## Forms W-2

1. Under W-2s, fill in Employer details. Each employee needs an address and a Social Security number.
2. The forms add up the paychecks of finished runs by pay day. Add what isn't on a paycheck by hand.
3. Issue them. Each person with a login can then open and print their own under My pay: copies B and C, copy 2 for a state or city, and the notices. Nobody but an admin can open someone else's.
4. An issued form stays as it was. If something changes, issue it again; it then says CORRECTED, or REISSUED STATEMENT when only the address changed.

A person gets paper unless they agree on their page to get the W-2 only online.

| Year | Tips | Overtime premium | Occupation |
| --- | --- | --- | --- |
| 2026 on | Box 12 code TP | Box 12 code TT | Box 14b |
| 2025 | Box 14, for information | Box 14, for information | Not shown |
| Up to 2024 | Not shown apart | Not shown apart | Not shown |

Sources: the [instructions for Forms W-2 and W-3](https://www.irs.gov/instructions/iw2w3), [Publication 1141](https://www.irs.gov/pub/irs-pdf/p1141.pdf) for substitute forms, [Notice 2025-69](https://www.irs.gov/pub/irs-drop/n-25-69.pdf) for 2025, and the [list of tipped occupations](https://www.irs.gov/TippedOccupations). The forms for 2027 follow a draft. Check it when the IRS publishes the final one.

The site files nothing. The employer files Copy A and Form W-3 with the Social Security Administration, with the full Social Security numbers, by the end of January. The Download button and the totals for Form W-3 help with that.

## What isn't included

- Direct deposit, checks and tax payments
- Sending returns, Forms 940, 941-X and 944, and files in the format of a state's upload
- Filing Forms W-2 and W-3, Form W-2c, and the boxes for statutory employees and third-party sick pay
- Bank details, which the site doesn't store
- Tips that employees enter themselves, wages below the minimum with a tip credit, and allocated tips worked out by the site
- Schedules, requests for leave by employees, paying out leave when someone leaves, and the value of unused leave in the ledger
- Choosing benefits by employees themselves, dependents, eligibility rules, the Affordable Care Act's Forms 1095-C, and sending enrollments to insurers
- Totals from another payroll system earlier in the year
- Pay types for salaried people, on hours of leave and in the calculator, a holiday calendar, and SCA health and welfare payments
- Limits on garnishments, and overtime pay raised by bonuses

## Where things are

`sections/payroll/engine/` has the server side. `timecards.py` works out hours and overtime, and `paytypes.py` the extra pay. `paycheck.py` works out one paycheck, with `federal.py` and `places.py` for taxes. `runs.py` handles pay runs, `posting.py` writes the entries, `calendars.py` has the pay period codes, `corrections.py` finds the difference of corrected time, `retro.py` the one of a pay change, `taxfile.py` is Update Tax Data, `leave.py` works out leave balances, `quarters.py` and `irs_forms.py` make the quarterly returns, `w2.py` makes the W-2s, and `numbers.py` is the only file that reads full Social Security numbers. The tax figures are in `sections/payroll/taxes/`, one line per place. The calculator is in `sections/payroll/calculator/` and `web/src/calculator/`. The other screens are in `web/src/payroll/`, and the tables in `database/011_payroll.sql` to `015_leave_and_benefits.sql`, `018_pay_types.sql`, `020_pay_periods_and_retro_pay.sql` and `021_tax_updates.sql`.
