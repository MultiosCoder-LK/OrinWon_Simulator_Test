-- Account types become a list that admins maintain. base says how a type behaves:
-- where it is on the statements and which side it grows on. See chart.py.
CREATE TABLE ledger_types (
    id        integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name      text NOT NULL,
    base      text NOT NULL CHECK (base IN (
        'bank', 'receivable', 'current_asset', 'fixed_asset', 'other_asset',
        'payable', 'credit_card', 'current_liability', 'long_term_liability', 'equity',
        'income', 'cost_of_sales', 'expense', 'other_income', 'other_expense'
    )),
    position  integer NOT NULL,
    -- A retired type can't be chosen any more. The accounts that have it keep it.
    active    boolean NOT NULL DEFAULT true,
    -- One of the types every company starts with. There is one for each base.
    standard  boolean NOT NULL DEFAULT false,
    UNIQUE (id, base)
);
CREATE UNIQUE INDEX ledger_types_by_name ON ledger_types (lower(name));
CREATE UNIQUE INDEX ledger_types_standard ON ledger_types (base) WHERE standard;

INSERT INTO ledger_types (name, base, position, standard) VALUES
    ('Bank', 'bank', 1, true),
    ('Accounts receivable', 'receivable', 2, true),
    ('Other current asset', 'current_asset', 3, true),
    ('Fixed asset', 'fixed_asset', 4, true),
    ('Other asset', 'other_asset', 5, true),
    ('Accounts payable', 'payable', 6, true),
    ('Credit card', 'credit_card', 7, true),
    ('Other current liability', 'current_liability', 8, true),
    ('Long-term liability', 'long_term_liability', 9, true),
    ('Equity', 'equity', 10, true),
    ('Income', 'income', 11, true),
    ('Cost of sales', 'cost_of_sales', 12, true),
    ('Expense', 'expense', 13, true),
    ('Other income', 'other_income', 14, true),
    ('Other expense', 'other_expense', 15, true);

-- An account's type column stays as the base of its type, and the database keeps the two the same.
ALTER TABLE ledger_accounts ADD type_id integer;
UPDATE ledger_accounts SET type_id = ledger_types.id FROM ledger_types WHERE base = type AND standard;
ALTER TABLE ledger_accounts ALTER type_id SET NOT NULL,
    ADD FOREIGN KEY (type_id, type) REFERENCES ledger_types (id, base) ON UPDATE CASCADE;
CREATE INDEX ledger_accounts_by_type ON ledger_accounts (type_id);
