-- Which part of the cash flow statement an account's payments belong to. Without
-- one, it follows from the account's type. See sections/accounting/ledger/cashflow.py.
ALTER TABLE ledger_accounts ADD cash_flow text CHECK (cash_flow IN (
    'customers', 'vendors', 'employees', 'sales_tax', 'interest', 'income_tax', 'operating',
    'assets', 'loans', 'owners'
));

-- The starter accounts whose type doesn't say enough, unless someone made them into something else.
UPDATE ledger_accounts SET cash_flow = starter.cash_flow
FROM (VALUES
    ('1800', 'Deposits paid', 'vendors'),
    ('2300', 'Payroll taxes payable', 'employees'),
    ('2400', 'Deferred revenue', 'customers'),
    ('6000', 'Salaries', 'employees'),
    ('6050', 'Payroll taxes', 'employees'),
    ('6100', 'Benefits', 'employees'),
    ('7000', 'Interest income', 'interest'),
    ('8000', 'Interest expense', 'interest'),
    ('8100', 'Income taxes', 'income_tax')
) AS starter (number, name, cash_flow)
WHERE ledger_accounts.number = starter.number AND ledger_accounts.name = starter.name;
