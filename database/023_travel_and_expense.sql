-- Travel & Expense: trips, expense reports, and their approval by a manager and then Accounts Payable.
-- See docs/travel-and-expense.md.

ALTER TABLE ledger_transactions DROP CONSTRAINT ledger_transactions_source_check;
ALTER TABLE ledger_transactions ADD CONSTRAINT ledger_transactions_source_check CHECK (source IN ('', 'time', 'payroll', 'travel'));

CREATE TABLE travel_settings (
    one                 boolean PRIMARY KEY DEFAULT true CHECK (one),
    -- A receipt is needed from this amount on. The IRS asks for one from $75.
    receipt_from        numeric(12, 2) NOT NULL DEFAULT 75 CHECK (receipt_from >= 0),
    -- After this many days an expense is marked as late. The IRS calls 60 days reasonable.
    late_days           integer NOT NULL DEFAULT 60 CHECK (late_days BETWEEN 1 AND 3650),
    -- A cost of a trip needs a quote from this amount on.
    quote_from          numeric(12, 2) NOT NULL DEFAULT 75 CHECK (quote_from >= 0),
    -- What company cards are paid from.
    card_account_id     integer REFERENCES ledger_accounts ON DELETE SET NULL
);
INSERT INTO travel_settings (card_account_id) SELECT min(id) FROM ledger_accounts WHERE type = 'credit_card' AND active;

CREATE TABLE travel_categories (
    id          integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name        text NOT NULL,
    -- mileage is paid by the mile.
    kind        text NOT NULL DEFAULT '' CHECK (kind IN ('', 'mileage')),
    account_id  integer REFERENCES ledger_accounts ON DELETE SET NULL,
    -- More than this for one expense is marked for the approvers.
    most        numeric(12, 2) CHECK (most > 0),
    active      boolean NOT NULL DEFAULT true
);
CREATE UNIQUE INDEX travel_categories_by_name ON travel_categories (lower(name));
CREATE UNIQUE INDEX travel_categories_by_kind ON travel_categories (kind) WHERE kind <> '';
INSERT INTO travel_categories (name, kind, account_id)
SELECT name, kind, (SELECT id FROM ledger_accounts WHERE ledger_accounts.number = account AND type IN ('expense', 'cost_of_sales', 'other_expense'))
FROM (VALUES
    (1, 'Airfare', '', '6500'), (2, 'Hotel', '', '6500'), (3, 'Meals', '', '6500'), (4, 'Meals with clients', '', '6500'),
    (5, 'Taxi and ride share', '', '6500'), (6, 'Car rental', '', '6500'), (7, 'Train and bus', '', '6500'),
    (8, 'Mileage in your own car', 'mileage', '6500'), (9, 'Fuel', '', '6500'), (10, 'Parking and tolls', '', '6500'),
    (11, 'Conference fees', '', '6500'), (12, 'Office supplies', '', '6700'), (13, 'Other', '', '6500')
) AS start (position, name, kind, account) ORDER BY position;

-- What a mile in someone's own car pays, from a day on. These are the IRS's business rates.
CREATE TABLE travel_mileage (
    starts  date PRIMARY KEY,
    rate    numeric(6, 4) NOT NULL CHECK (rate > 0)
);
INSERT INTO travel_mileage VALUES
    ('2020-01-01', 0.575), ('2021-01-01', 0.56), ('2022-01-01', 0.585), ('2022-07-01', 0.625), ('2023-01-01', 0.655),
    ('2024-01-01', 0.67), ('2025-01-01', 0.70), ('2026-01-01', 0.725), ('2026-07-01', 0.76), ('2027-01-01', 0.765);

-- The vendor in accounting that someone's bills are for.
CREATE TABLE travel_vendors (
    employee_id  integer PRIMARY KEY REFERENCES pay_employees ON DELETE CASCADE,
    party_id     integer NOT NULL REFERENCES ledger_parties ON DELETE CASCADE
);

-- An expense report, or a trip that someone asks for. Both are approved in the same way.
CREATE TABLE travel_forms (
    id           integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind         text NOT NULL CHECK (kind IN ('report', 'trip')),
    number       integer NOT NULL,
    employee_id  integer NOT NULL REFERENCES pay_employees,
    title        text NOT NULL CHECK (title <> ''),
    purpose      text NOT NULL DEFAULT '',
    starts       date,
    ends         date CHECK (ends >= starts),
    -- manager and payable are who it waits for.
    status       text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'returned', 'manager', 'payable', 'approved')),
    -- The trip that a report is about.
    trip_id      integer REFERENCES travel_forms ON DELETE SET NULL,
    -- What was posted: the bill that pays the employee back, and the entry for what the company paid.
    bill_id      integer REFERENCES ledger_transactions,
    entry_id     integer REFERENCES ledger_transactions,
    -- Goes up with every change, so that nobody approves something else than they saw.
    version      integer NOT NULL DEFAULT 1,
    example      boolean NOT NULL DEFAULT false,
    UNIQUE (kind, number)
);
CREATE INDEX travel_forms_by_employee ON travel_forms (employee_id);

CREATE TABLE travel_steps (
    id       integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    form_id  integer NOT NULL REFERENCES travel_forms ON DELETE CASCADE,
    at       timestamptz NOT NULL DEFAULT now(),
    user_id  bigint REFERENCES users ON DELETE SET NULL,
    action   text NOT NULL,
    -- For an approval, which of the two it was.
    stage    text NOT NULL DEFAULT '',
    note     text NOT NULL DEFAULT ''
);
CREATE INDEX travel_steps_by_form ON travel_steps (form_id);

-- What a trip is expected to cost, as the employee enters it.
CREATE TABLE travel_costs (
    id           integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    form_id      integer NOT NULL REFERENCES travel_forms ON DELETE CASCADE,
    category_id  integer NOT NULL REFERENCES travel_categories,
    -- The airline, hotel or company, if it is known yet.
    vendor       text NOT NULL DEFAULT '',
    note         text NOT NULL DEFAULT '',
    amount       numeric(12, 2) NOT NULL CHECK (amount > 0)
);
CREATE INDEX travel_costs_by_form ON travel_costs (form_id);

CREATE TABLE travel_expenses (
    id           integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    employee_id  integer NOT NULL REFERENCES pay_employees,
    -- The report it is on. Without one it waits to be put on a report.
    form_id      integer REFERENCES travel_forms ON DELETE SET NULL,
    category_id  integer NOT NULL REFERENCES travel_categories,
    day          date NOT NULL,
    merchant     text NOT NULL DEFAULT '',
    city         text NOT NULL DEFAULT '',
    note         text NOT NULL DEFAULT '',
    -- In dollars.
    amount       numeric(12, 2) NOT NULL CHECK (amount > 0),
    -- What it cost in another currency, and the dollars for one of it.
    currency     text NOT NULL DEFAULT 'USD' CHECK (currency ~ '^[A-Z]{3}$'),
    foreign_amount numeric(14, 2),
    exchange     numeric(14, 6),
    miles        numeric(9, 1) CHECK (miles > 0),
    -- employee is paid back. card was paid by the company.
    paid_by      text NOT NULL DEFAULT 'employee' CHECK (paid_by IN ('employee', 'card'))
);
CREATE INDEX travel_expenses_by_form ON travel_expenses (form_id);
CREATE INDEX travel_expenses_by_employee ON travel_expenses (employee_id);

-- The receipts of an expense, or the quotes for a cost of a trip.
CREATE TABLE travel_files (
    id          integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    expense_id  integer REFERENCES travel_expenses ON DELETE CASCADE,
    cost_id     integer REFERENCES travel_costs ON DELETE CASCADE,
    file_name   text NOT NULL,
    size        integer NOT NULL,
    -- Encrypted.
    content     bytea NOT NULL,
    CHECK (num_nonnulls(expense_id, cost_id) = 1)
);
CREATE INDEX travel_files_by_expense ON travel_files (expense_id);
CREATE INDEX travel_files_by_cost ON travel_files (cost_id);
