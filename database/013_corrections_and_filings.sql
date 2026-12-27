-- Corrections of time that was exported already, and quarterly tax returns. See docs/payroll.md.

-- A pay period has one export, and one more for each time that corrections were posted. Each only holds the difference.
ALTER TABLE pay_exports
    DROP CONSTRAINT pay_exports_first_key,
    ADD correction boolean NOT NULL DEFAULT false;
CREATE UNIQUE INDEX pay_exports_one_original ON pay_exports (first) WHERE NOT correction;
CREATE INDEX pay_exports_by_first ON pay_exports (first);

-- A correction can take time off again, so its lines go below zero.
ALTER TABLE pay_export_lines
    DROP CONSTRAINT pay_export_lines_minutes_check,
    DROP CONSTRAINT pay_export_lines_check,
    ADD CONSTRAINT pay_export_lines_not_empty CHECK (minutes <> 0 OR flsa_minutes <> 0);
ALTER TABLE pay_check_lines DROP CONSTRAINT pay_check_lines_premium_check;

-- Each change to a day whose time was exported: what the day said before and after, who changed it and why.
-- export_id is the correction that posted it. Without one, the difference isn't in the ledger or in payroll yet.
CREATE TABLE pay_time_changes (
    id           integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    employee_id  integer NOT NULL REFERENCES pay_employees ON DELETE CASCADE,
    first        date NOT NULL,
    day          date NOT NULL,
    before       text NOT NULL,
    after        text NOT NULL,
    reason       text NOT NULL,
    user_id      bigint REFERENCES users ON DELETE SET NULL,
    at           timestamptz NOT NULL DEFAULT now(),
    export_id    integer REFERENCES pay_exports ON DELETE SET NULL
);
CREATE INDEX pay_time_changes_by_period ON pay_time_changes (first, employee_id);

-- How often federal taxes are deposited. Empty means as the taxes of the lookback period say.
ALTER TABLE pay_employer ADD deposits text NOT NULL DEFAULT '' CHECK (deposits IN ('', 'monthly', 'semiweekly'));

-- Returns that someone filed, with the figures as they were then. form is 941 or a state. The newest counts.
CREATE TABLE pay_filings (
    id         integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    year       integer NOT NULL CHECK (year BETWEEN 2000 AND 2100),
    quarter    integer NOT NULL CHECK (quarter BETWEEN 1 AND 4),
    form       text NOT NULL CHECK (form ~ '^(941|[A-Z]{2})$'),
    filed      date NOT NULL,
    reference  text NOT NULL DEFAULT '',
    figures    jsonb NOT NULL,
    withdrawn  boolean NOT NULL DEFAULT false,
    user_id    bigint REFERENCES users ON DELETE SET NULL,
    at         timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX pay_filings_by_quarter ON pay_filings (year, quarter, form);
