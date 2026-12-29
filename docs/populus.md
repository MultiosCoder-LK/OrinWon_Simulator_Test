# Populus

The HR record of every employee, in the HR tab. Timekeeping and Payroll use the same people, so nothing is entered twice.

## What is on a record

| Part | What it has |
| --- | --- |
| Summary | Pay, months worked, gross pay this year, leave left, manager and direct reports |
| Job and pay | Job title, manager, work location, labor account, hire date, full or part time, hours per week, worker type, pay grade, overtime exemption, union, SCA contract and occupation, and every pay rate |
| Personal | Name, birth date, Social Security number, home address and state, contact details, Form I-9, emergency contacts, dependents, licenses, certifications and education |
| Time and leave | The latest timecards and the leave balances, from Timekeeping |
| Pay and benefits | Paychecks, what the W-4 says and benefits, from Payroll |
| Tax forms and documents | Files such as a signed W-4, downloaded exactly as they were uploaded |
| History | Every change with the value before and after, the day it counts from, the reason and who made it. Downloads of documents are in it too |

The overview lists what needs attention, such as a missing W-4, a license that runs out, pay outside of the grade or below the SCA minimum, and what comes up in the next 60 days.

## How it works with Timekeeping and Payroll

| Changed in Populus | What follows |
| --- | --- |
| Hiring someone | They have a timecard from the hire date, and are in the pay runs of their pay period code |
| Work location | Decides the state whose taxes payroll uses. A location without a state, such as working from home, uses the state they live in |
| Pay | Timecards and pay runs use the new rate from its day on. If that is before time that was paid, [retro pay](payroll.md#retro-pay) covers the difference |
| Hire date | The months worked, and with them how fast leave is earned |
| Last day | Timecards and pay runs stop after it |
| Address and name | Pay statements and W-2s |

What a tax form **says** is entered in Payroll, on the employee's page. Uploading a file doesn't change any tax.

## Who sees what

- **Admins**, and [user groups](user-groups.md) with full access to HR, see and change everyone's record.
- **People whose group has Own records only** see only their own record, once an admin chose their login under Personal. They can upload tax forms, but not change anything else.
- **Managers** have no extra access. The manager decides the organization chart, not permissions.
- **Social Security numbers** and **uploaded files** are encrypted with the key in `.env`. Numbers are masked until an admin shows them.

## Setup

Admins make the lists that people are chosen from: work locations, pay grades with the lowest and highest pay for a year of full-time work, union contracts, and contracts under the Service Contract Act (SCA) with their wage determination and the health and welfare rate.

The SCA minimum of an occupation is typed in from the wage determination on [SAM.gov](https://sam.gov/wage-determinations). Populus compares pay with it, but doesn't look it up, and doesn't add up fringe benefits.

## What isn't included

- Race, ethnicity, gender, veteran and disability status, which have rules of their own for how they are asked and kept
- Bank details for direct deposit
- Changes of a job that start on a later day by themselves. Pay can start later
- Hiring someone again with a new hire date. Taking back their last day continues the old one
- Recruiting, performance reviews as a process, and approvals of changes

## Where things are

| What | Where |
| --- | --- |
| The record and its changes | `sections/hr/populus/` |
| Tables, which all start with `hr_` | `database/016_populus.sql` |
| The screens | `web/src/populus/` |
| Employees as payroll knows them, and leave | `sections/payroll/engine/people.py` and `leave.py` |
