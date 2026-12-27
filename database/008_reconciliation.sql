-- Reconciling: comparing an account with an outside record, such as a bank statement.
-- Amounts are above zero when they make the account's balance grow.

CREATE TABLE ledger_reconciliations (
    id           integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    account_id   integer NOT NULL REFERENCES ledger_accounts,
    first        date NOT NULL,
    last         date NOT NULL CHECK (last >= first),
    -- The balance before the first day, and the one the statement ends with.
    opening      numeric(16, 2) NOT NULL,
    closing      numeric(16, 2) NOT NULL,
    finished     boolean NOT NULL DEFAULT false,
    finished_at  timestamptz,
    finished_by  bigint REFERENCES users ON DELETE SET NULL,
    UNIQUE (account_id, last)
);
-- One at a time per account.
CREATE UNIQUE INDEX ledger_reconciliations_in_progress ON ledger_reconciliations (account_id) WHERE NOT finished;

-- What the outside record says, when it came from a file.
CREATE TABLE ledger_statement_lines (
    id                 integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    reconciliation_id  integer NOT NULL REFERENCES ledger_reconciliations ON DELETE CASCADE,
    day                date NOT NULL,
    description        text NOT NULL DEFAULT '',
    amount             numeric(16, 2) NOT NULL CHECK (amount <> 0)
);
CREATE INDEX ledger_statement_lines_by_reconciliation ON ledger_statement_lines (reconciliation_id);

-- The ledger lines that are on the statement. Several can belong to one line of
-- it, such as checks deposited together. Without a file there is no statement line.
CREATE TABLE ledger_cleared (
    line_id            integer PRIMARY KEY REFERENCES ledger_lines ON DELETE CASCADE,
    reconciliation_id  integer NOT NULL REFERENCES ledger_reconciliations ON DELETE CASCADE,
    statement_line_id  integer REFERENCES ledger_statement_lines ON DELETE CASCADE
);
CREATE INDEX ledger_cleared_by_reconciliation ON ledger_cleared (reconciliation_id);
CREATE INDEX ledger_cleared_by_statement_line ON ledger_cleared (statement_line_id);
