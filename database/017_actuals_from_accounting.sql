-- Which line of a plan each ledger account's amounts go to when actuals are brought in
-- from Accounting. See sections/finance/budget/ledger.py.
CREATE TABLE plan_ledger_links (
    plan_id     integer NOT NULL REFERENCES plans ON DELETE CASCADE,
    ledger_id   integer NOT NULL REFERENCES ledger_accounts ON DELETE CASCADE,
    -- Nothing here means that the account is left out.
    account_id  integer REFERENCES plan_accounts ON DELETE CASCADE,
    -- For accounts such as a loan: where money out goes, when account_id only takes money in.
    out_id      integer REFERENCES plan_accounts ON DELETE CASCADE,
    PRIMARY KEY (plan_id, ledger_id),
    CHECK (out_id IS NULL OR account_id IS NOT NULL)
);
CREATE INDEX plan_ledger_links_by_account ON plan_ledger_links (account_id);
CREATE INDEX plan_ledger_links_by_out ON plan_ledger_links (out_id);
