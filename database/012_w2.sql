-- Tips, the overtime premium that federal law requires, and Form W-2. See docs/payroll.md.

-- Only the last four digits of a Social Security number are kept. Employee copies of a W-2 may show just those.
ALTER TABLE pay_employees
    ADD ssn_last4    text NOT NULL DEFAULT '' CHECK (ssn_last4 ~ '^([0-9]{4})?$'),
    -- The Treasury Tipped Occupation Code that their tips usually count for. 000 is an occupation that isn't on the list.
    ADD tip_code     text NOT NULL DEFAULT '' CHECK (tip_code ~ '^([0-9]{3})?$'),
    -- Whether the Fair Labor Standards Act doesn't require overtime for them.
    ADD flsa_exempt  boolean NOT NULL DEFAULT false,
    -- Whether they agreed to get their W-2 here instead of on paper, and when they last chose.
    ADD w2_online    boolean NOT NULL DEFAULT false,
    ADD w2_chosen    timestamptz;

-- The minutes that are over 40 in a workweek and were paid at a premium in that week.
ALTER TABLE pay_export_lines ADD flsa_minutes integer NOT NULL DEFAULT 0 CHECK (flsa_minutes BETWEEN 0 AND minutes);

ALTER TABLE pay_additions ADD tip_code text NOT NULL DEFAULT '' CHECK (tip_code ~ '^([0-9]{3})?$');

-- premium is the part of the amount that is qualified overtime compensation, for box 12 code TT.
ALTER TABLE pay_check_lines
    ADD premium   numeric(12, 2) NOT NULL DEFAULT 0 CHECK (premium >= 0),
    ADD tip_code  text NOT NULL DEFAULT '' CHECK (tip_code ~ '^([0-9]{3})?$');

-- The employer as it is on tax forms. Without a name, that of the ledger counts.
CREATE TABLE pay_employer (
    id       integer PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    name     text NOT NULL DEFAULT '',
    ein      text NOT NULL DEFAULT '' CHECK (ein ~ '^([0-9]{2}-[0-9]{7})?$'),
    address  text NOT NULL DEFAULT ''
);
INSERT INTO pay_employer DEFAULT VALUES;
CREATE TABLE pay_state_ids (
    state   text PRIMARY KEY CHECK (state ~ '^[A-Z]{2}$'),
    number  text NOT NULL
);

-- What a W-2 needs that isn't on paychecks. box is such as 10, 12DD or 14.
CREATE TABLE pay_w2_entries (
    id           integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    employee_id  integer NOT NULL REFERENCES pay_employees ON DELETE CASCADE,
    year         integer NOT NULL CHECK (year BETWEEN 2000 AND 2100),
    box          text NOT NULL,
    label        text NOT NULL DEFAULT '',
    amount       numeric(12, 2) NOT NULL CHECK (amount > 0),
    user_id      bigint REFERENCES users ON DELETE SET NULL
);
CREATE INDEX pay_w2_entries_by_employee ON pay_w2_entries (employee_id, year);

-- Every W-2 as it was given to an employee. The newest counts, and none does once it is withdrawn.
CREATE TABLE pay_w2s (
    id           integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    employee_id  integer NOT NULL REFERENCES pay_employees ON DELETE CASCADE,
    year         integer NOT NULL CHECK (year BETWEEN 2000 AND 2100),
    form         jsonb NOT NULL,
    -- Printed at the top: nothing, CORRECTED or REISSUED STATEMENT.
    mark         text NOT NULL DEFAULT '',
    withdrawn    boolean NOT NULL DEFAULT false,
    user_id      bigint REFERENCES users ON DELETE SET NULL,
    at           timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX pay_w2s_by_employee ON pay_w2s (employee_id, year);
