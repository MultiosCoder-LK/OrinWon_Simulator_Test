-- Timekeeping and payroll. Both post journal entries to the ledger and create the
-- accounts they need there. See docs/payroll.md.

-- Entries that payroll posted can only be changed or voided from there.
ALTER TABLE ledger_transactions ADD source text NOT NULL DEFAULT '' CHECK (source IN ('', 'time', 'payroll'));

CREATE TABLE pay_settings (
    id                integer PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    frequency         text NOT NULL DEFAULT 'biweekly' CHECK (frequency IN ('weekly', 'biweekly', 'semimonthly', 'monthly')),
    -- A day that a pay period starts on. Weekly and biweekly periods are counted from it.
    anchor            date NOT NULL DEFAULT '2026-01-05',
    -- Days from the end of a period to its pay day.
    pay_delay         integer NOT NULL DEFAULT 5 CHECK (pay_delay BETWEEN 0 AND 30),
    -- The first day of the workweek that overtime is counted in. 0 is Monday.
    week_start        integer NOT NULL DEFAULT 0 CHECK (week_start BETWEEN 0 AND 6),
    -- Punches are rounded to the nearest so many minutes.
    rounding          integer NOT NULL DEFAULT 0 CHECK (rounding IN (0, 5, 6, 15)),
    -- Hours before overtime. Without a daily number, only the week counts.
    weekly_overtime   numeric(5, 2) NOT NULL DEFAULT 40 CHECK (weekly_overtime BETWEEN 1 AND 168),
    daily_overtime    numeric(4, 2) CHECK (daily_overtime BETWEEN 1 AND 24),
    daily_double      numeric(4, 2) CHECK (daily_double BETWEEN 1 AND 24),
    -- Whether the seventh day worked in a workweek is overtime, and double after 8 hours.
    seventh_day       boolean NOT NULL DEFAULT false,
    bank_account_id   integer REFERENCES ledger_accounts ON DELETE SET NULL
);
INSERT INTO pay_settings DEFAULT VALUES;

-- What time is charged to, such as a team, a place or a project.
CREATE TABLE pay_labor (
    id       integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code     text NOT NULL UNIQUE CHECK (code ~ '^[0-9]{3}$'),
    name     text NOT NULL,
    -- Whether its wages are a cost of sales instead of an operating expense.
    direct   boolean NOT NULL DEFAULT false,
    active   boolean NOT NULL DEFAULT true,
    example  boolean NOT NULL DEFAULT false
);
CREATE UNIQUE INDEX pay_labor_by_name ON pay_labor (lower(name));

-- user_id is the login that someone sees their own timecard and pay with.
CREATE TABLE pay_employees (
    id           integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    number       integer NOT NULL UNIQUE,
    name         text NOT NULL,
    email        text NOT NULL DEFAULT '',
    address      text NOT NULL DEFAULT '',
    user_id      bigint UNIQUE REFERENCES users ON DELETE SET NULL,
    labor_id     integer NOT NULL REFERENCES pay_labor,
    state        text NOT NULL DEFAULT '' CHECK (state ~ '^([A-Z]{2})?$'),
    hired        date NOT NULL,
    ended        date CHECK (ended >= hired),
    -- Form W-4 from 2020 or later.
    filing       text NOT NULL DEFAULT 'single' CHECK (filing IN ('single', 'joint', 'head')),
    two_jobs     boolean NOT NULL DEFAULT false,
    credits      numeric(12, 2) NOT NULL DEFAULT 0 CHECK (credits >= 0),
    other_income numeric(12, 2) NOT NULL DEFAULT 0 CHECK (other_income >= 0),
    deductions   numeric(12, 2) NOT NULL DEFAULT 0 CHECK (deductions >= 0),
    extra        numeric(12, 2) NOT NULL DEFAULT 0 CHECK (extra >= 0),
    exempt       boolean NOT NULL DEFAULT false,
    -- The state's own form: allowances, more to withhold, a rate where employees choose one, or exempt.
    state_allowances integer NOT NULL DEFAULT 0 CHECK (state_allowances BETWEEN 0 AND 99),
    state_extra      numeric(12, 2) NOT NULL DEFAULT 0 CHECK (state_extra >= 0),
    state_percent    numeric(5, 2) CHECK (state_percent BETWEEN 0 AND 100),
    state_exempt     boolean NOT NULL DEFAULT false,
    example      boolean NOT NULL DEFAULT false
);

-- Cities, counties and transit districts that tax someone's pay. place is from sections/payroll/taxes/local.json.
CREATE TABLE pay_employee_places (
    employee_id  integer NOT NULL REFERENCES pay_employees ON DELETE CASCADE,
    place        text NOT NULL,
    -- Whether they live there. Many places have a lower rate for people who only work there.
    resident     boolean NOT NULL DEFAULT true,
    PRIMARY KEY (employee_id, place)
);

-- Pay by the day it starts, so that a raise doesn't change what was earned before.
CREATE TABLE pay_rates (
    employee_id  integer NOT NULL REFERENCES pay_employees ON DELETE CASCADE,
    starts       date NOT NULL,
    kind         text NOT NULL CHECK (kind IN ('hourly', 'salary')),
    -- An hour's pay, or a year's.
    rate         numeric(12, 4) NOT NULL CHECK (rate > 0),
    PRIMARY KEY (employee_id, starts)
);

-- Time worked, from punching in to punching out. A shift counts on the day it starts.
CREATE TABLE pay_shifts (
    id           integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    employee_id  integer NOT NULL REFERENCES pay_employees ON DELETE CASCADE,
    labor_id     integer NOT NULL REFERENCES pay_labor,
    starts       timestamp NOT NULL,
    stops        timestamp CHECK (stops > starts AND stops <= starts + interval '24 hours')
);
CREATE INDEX pay_shifts_by_employee ON pay_shifts (employee_id, starts);
-- Nobody can be punched in twice.
CREATE UNIQUE INDEX pay_shifts_open ON pay_shifts (employee_id) WHERE stops IS NULL;

-- Hours paid but not worked.
CREATE TABLE pay_time_off (
    id           integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    employee_id  integer NOT NULL REFERENCES pay_employees ON DELETE CASCADE,
    day          date NOT NULL,
    code         text NOT NULL,
    minutes      integer NOT NULL CHECK (minutes BETWEEN 1 AND 1440)
);
CREATE INDEX pay_time_off_by_employee ON pay_time_off (employee_id, day);

-- Who approved a timecard. Changing the timecard takes the approvals away.
CREATE TABLE pay_approvals (
    employee_id  integer NOT NULL REFERENCES pay_employees ON DELETE CASCADE,
    first        date NOT NULL,
    role         text NOT NULL CHECK (role IN ('employee', 'manager')),
    user_id      bigint REFERENCES users ON DELETE SET NULL,
    at           timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (employee_id, first, role)
);

CREATE TABLE pay_time_notes (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    employee_id  integer NOT NULL REFERENCES pay_employees ON DELETE CASCADE,
    first        date NOT NULL,
    at           timestamptz NOT NULL DEFAULT now(),
    user_id      bigint REFERENCES users ON DELETE SET NULL,
    action       text NOT NULL
);
CREATE INDEX pay_time_notes_by_card ON pay_time_notes (employee_id, first);

-- Deductions and contributions. kind says which taxes a deduction lowers. See engine/plans.py.
CREATE TABLE pay_plans (
    id            integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name          text NOT NULL,
    kind          text NOT NULL CHECK (kind IN ('401k', 'roth', 'health', 'hsa', 'after_tax')),
    -- What one employee may put in per year. 401(k) plans use the IRS limit without one.
    annual_limit  numeric(12, 2) CHECK (annual_limit > 0),
    active        boolean NOT NULL DEFAULT true,
    example       boolean NOT NULL DEFAULT false
);
CREATE UNIQUE INDEX pay_plans_by_name ON pay_plans (lower(name));

-- Who has which plan. Units are dollars per paycheck, a percentage of pay, or for the
-- employer a percentage of what the employee puts in, up to match_cap percent of pay.
CREATE TABLE pay_enrollments (
    employee_id    integer NOT NULL REFERENCES pay_employees ON DELETE CASCADE,
    plan_id        integer NOT NULL REFERENCES pay_plans,
    employee_unit  text NOT NULL DEFAULT 'amount' CHECK (employee_unit IN ('amount', 'percent')),
    employee_value numeric(12, 4) NOT NULL DEFAULT 0 CHECK (employee_value >= 0),
    employer_unit  text NOT NULL DEFAULT 'amount' CHECK (employer_unit IN ('amount', 'percent', 'match')),
    employer_value numeric(12, 4) NOT NULL DEFAULT 0 CHECK (employer_value >= 0),
    match_cap      numeric(7, 4) NOT NULL DEFAULT 0 CHECK (match_cap BETWEEN 0 AND 100),
    -- Instead of the plan's limit, such as for someone who may put in more after 50.
    annual_limit   numeric(12, 2) CHECK (annual_limit > 0),
    PRIMARY KEY (employee_id, plan_id)
);

-- The unemployment rate that a state gave this employer for a year.
CREATE TABLE pay_state_rates (
    state     text NOT NULL CHECK (state ~ '^[A-Z]{2}$'),
    year      integer NOT NULL CHECK (year BETWEEN 2000 AND 2100),
    percent   numeric(7, 4) NOT NULL CHECK (percent BETWEEN 0 AND 100),
    PRIMARY KEY (state, year)
);

-- Tax figures that an admin added or corrected. They count instead of those in sections/payroll/taxes.
CREATE TABLE pay_tax_figures (
    place     text NOT NULL,
    topic     text NOT NULL,
    year      integer NOT NULL CHECK (year BETWEEN 2000 AND 2100),
    figures   jsonb NOT NULL,
    source    text NOT NULL,
    user_id   bigint REFERENCES users ON DELETE SET NULL,
    at        timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (place, topic, year)
);

-- Other taxes with one rate, such as those of a city that isn't built in.
CREATE TABLE pay_taxes (
    id        integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name      text NOT NULL,
    -- For employees who work in this state. Empty means everyone.
    state     text NOT NULL DEFAULT '' CHECK (state ~ '^([A-Z]{2})?$'),
    payer     text NOT NULL CHECK (payer IN ('employee', 'employer')),
    -- The wages it is on: those for federal income tax, or those for Social Security.
    base      text NOT NULL CHECK (base IN ('income', 'fica')),
    active    boolean NOT NULL DEFAULT true,
    example   boolean NOT NULL DEFAULT false
);
CREATE UNIQUE INDEX pay_taxes_by_name ON pay_taxes (lower(name));
CREATE TABLE pay_tax_rates (
    tax_id    integer NOT NULL REFERENCES pay_taxes ON DELETE CASCADE,
    year      integer NOT NULL CHECK (year BETWEEN 2000 AND 2100),
    percent   numeric(7, 4) NOT NULL CHECK (percent BETWEEN 0 AND 100),
    -- The most wages per employee and year that it is on.
    wage_cap  numeric(12, 2) CHECK (wage_cap > 0),
    PRIMARY KEY (tax_id, year)
);

-- A pay run. A regular one is for a pay period, a bonus run for whatever is added to it.
CREATE TABLE pay_runs (
    id              integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    number          integer NOT NULL UNIQUE,
    kind            text NOT NULL CHECK (kind IN ('regular', 'extra')),
    first           date NOT NULL,
    last            date NOT NULL CHECK (last >= first),
    pay_day         date NOT NULL,
    status          text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'final', 'voided')),
    transaction_id  integer REFERENCES ledger_transactions ON DELETE SET NULL,
    user_id         bigint REFERENCES users ON DELETE SET NULL,
    finished        timestamptz
);
CREATE UNIQUE INDEX pay_runs_one_regular ON pay_runs (first) WHERE kind = 'regular' AND status <> 'voided';

-- Time that was exported to the ledger for a pay period. Its hours can't change until that is undone.
CREATE TABLE pay_exports (
    id              integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    first           date NOT NULL UNIQUE,
    last            date NOT NULL,
    transaction_id  integer REFERENCES ledger_transactions ON DELETE SET NULL,
    user_id         bigint REFERENCES users ON DELETE SET NULL,
    at              timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE pay_export_lines (
    id           integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    export_id    integer NOT NULL REFERENCES pay_exports ON DELETE CASCADE,
    employee_id  integer NOT NULL REFERENCES pay_employees,
    labor_id     integer NOT NULL REFERENCES pay_labor,
    code         text NOT NULL,
    minutes      integer NOT NULL CHECK (minutes > 0),
    rate         numeric(12, 4) NOT NULL,
    amount       numeric(12, 2) NOT NULL,
    -- The pay run that paid it.
    run_id       integer REFERENCES pay_runs ON DELETE SET NULL
);
CREATE INDEX pay_export_lines_by_export ON pay_export_lines (export_id);
CREATE INDEX pay_export_lines_by_run ON pay_export_lines (run_id);

-- What was added to a run by hand: a bonus, a commission or money paid back.
CREATE TABLE pay_additions (
    id           integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id       integer NOT NULL REFERENCES pay_runs ON DELETE CASCADE,
    employee_id  integer NOT NULL REFERENCES pay_employees,
    code         text NOT NULL,
    amount       numeric(12, 2) NOT NULL CHECK (amount > 0),
    memo         text NOT NULL DEFAULT ''
);
CREATE TABLE pay_left_out (
    run_id       integer NOT NULL REFERENCES pay_runs ON DELETE CASCADE,
    employee_id  integer NOT NULL REFERENCES pay_employees,
    PRIMARY KEY (run_id, employee_id)
);

-- Paychecks of finished runs, as they were worked out then.
CREATE TABLE pay_checks (
    id           integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id       integer NOT NULL REFERENCES pay_runs ON DELETE CASCADE,
    employee_id  integer NOT NULL REFERENCES pay_employees,
    gross        numeric(12, 2) NOT NULL,
    net          numeric(12, 2) NOT NULL CHECK (net >= 0),
    UNIQUE (run_id, employee_id)
);
CREATE INDEX pay_checks_by_employee ON pay_checks (employee_id);

-- part says what a line is: pay, a deduction, a tax, or what the employer adds. code
-- says which, such as REG, plan:3 or fit. base is the wages a tax was worked out on.
CREATE TABLE pay_check_lines (
    id        integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    check_id  integer NOT NULL REFERENCES pay_checks ON DELETE CASCADE,
    part      text NOT NULL CHECK (part IN ('pay', 'deduction', 'tax', 'employer_tax', 'contribution')),
    code      text NOT NULL,
    name      text NOT NULL,
    labor_id  integer REFERENCES pay_labor,
    minutes   integer,
    rate      numeric(12, 4),
    base      numeric(12, 2),
    amount    numeric(12, 2) NOT NULL,
    -- Pay that the time export already posted.
    accrued   boolean NOT NULL DEFAULT false
);
CREATE INDEX pay_check_lines_by_check ON pay_check_lines (check_id);

-- Which ledger account each kind of posting goes to. Missing ones are created when they are needed.
CREATE TABLE pay_accounts (
    key         text PRIMARY KEY,
    account_id  integer NOT NULL REFERENCES ledger_accounts ON DELETE CASCADE
);
CREATE INDEX pay_accounts_by_account ON pay_accounts (account_id);
