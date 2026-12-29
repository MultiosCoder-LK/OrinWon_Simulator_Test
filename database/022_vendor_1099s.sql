-- 1099s for vendors: what the IRS asks about each of them, and every form as it was issued.

-- What a vendor's W-9 says. box is what they are paid for: '' when nobody decided yet, and none
-- when it never goes on a 1099, such as goods. Only the last four digits of the number are plain.
CREATE TABLE ledger_vendor_tax (
    party_id       integer PRIMARY KEY REFERENCES ledger_parties ON DELETE CASCADE,
    box            text NOT NULL DEFAULT '',
    name           text NOT NULL DEFAULT '',
    class          text NOT NULL DEFAULT '',
    attorney       boolean NOT NULL DEFAULT false,
    tin_kind       text NOT NULL DEFAULT 'ein' CHECK (tin_kind IN ('ein', 'ssn')),
    tin_last4      text NOT NULL DEFAULT '',
    tin_encrypted  bytea,
    street         text NOT NULL DEFAULT '',
    room           text NOT NULL DEFAULT '',
    city           text NOT NULL DEFAULT '',
    state          text NOT NULL DEFAULT '',
    zip            text NOT NULL DEFAULT '',
    tip_code       text NOT NULL DEFAULT '',
    w9_day         date
);

-- Accounts whose bills always go in one box, whoever is paid. none leaves them off.
CREATE TABLE ledger_1099_accounts (
    account_id  integer PRIMARY KEY REFERENCES ledger_accounts ON DELETE CASCADE,
    box         text NOT NULL
);

-- Who the forms are from. What is empty comes from the employer details in Payroll.
CREATE TABLE ledger_1099_payer (
    one     boolean PRIMARY KEY DEFAULT true CHECK (one),
    name    text NOT NULL DEFAULT '',
    ein     text NOT NULL DEFAULT '',
    street  text NOT NULL DEFAULT '',
    room    text NOT NULL DEFAULT '',
    city    text NOT NULL DEFAULT '',
    state   text NOT NULL DEFAULT '',
    zip     text NOT NULL DEFAULT '',
    phone   text NOT NULL DEFAULT '',
    -- The payer's number in each state, such as {"MD": "12345678"}.
    states  jsonb NOT NULL DEFAULT '{}'
);
INSERT INTO ledger_1099_payer DEFAULT VALUES;

-- What a 1099 needs that isn't on bill payments, such as tax that was withheld. Below zero takes away.
CREATE TABLE ledger_1099_entries (
    id        integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    party_id  integer NOT NULL REFERENCES ledger_parties ON DELETE CASCADE,
    year      integer NOT NULL CHECK (year BETWEEN 2020 AND 2100),
    box       text NOT NULL,
    amount    numeric(16, 2) NOT NULL CHECK (amount <> 0),
    note      text NOT NULL DEFAULT '',
    user_id   bigint REFERENCES users ON DELETE SET NULL
);
CREATE INDEX ledger_1099_entries_by_party ON ledger_1099_entries (party_id, year);

-- Every form as it was issued, without the full number. The newest of a kind counts.
CREATE TABLE ledger_1099s (
    id         integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    party_id   integer NOT NULL REFERENCES ledger_parties,
    year       integer NOT NULL CHECK (year BETWEEN 2020 AND 2100),
    kind       text NOT NULL CHECK (kind IN ('nec', 'misc')),
    form       jsonb NOT NULL,
    corrected  boolean NOT NULL DEFAULT false,
    withdrawn  boolean NOT NULL DEFAULT false,
    user_id    bigint REFERENCES users ON DELETE SET NULL,
    at         timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ledger_1099s_by_party ON ledger_1099s (party_id, year);
