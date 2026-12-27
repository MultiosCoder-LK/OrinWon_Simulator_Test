# Sample data

Every visitor gets a made-up company in every section. **Start over** at the top of the demo makes a new one.

Larkhaven Field Services cleans and maintains a federal building under the Service Contract Act, and services heating and cooling with a union crew. It has 16 people, 2 of whom have left, in an office in Maryland, a federal site in Virginia, a shop in Pennsylvania and at home in Texas.

It has data from January 1 to the day it is made. From January to March it starts a year sooner, so that there is enough to look at. The sections agree with each other: timecards were paid by pay runs, pay runs and invoices are in the ledger, and the actuals of the budget come from the ledger.

The union crew has a night differential, Saturday pay and double pay for holidays, and the federal site has hazard pay.

Some things are left to try:

- The newest finished pay period has to be approved, exported and paid.
- The newest bank statement is being reconciled and has a few differences.
- Populus points out a missing Form I-9, pay below the SCA minimum and an expired license.

Nobody in it exists. Social Security numbers start with 900, which is never given out, and the wage determination, union and tax account numbers are made up too. What was done is shown as done by Grace Holloway, the admin that visitors look around as.

The company is in `sample/company.py`, and `sample/build.py` fills the database, the same as in the real website.
