-- Leave types with balances, and benefit plans with coverage levels and dates. See docs/payroll.md.

-- What kinds of time off there are, which admins decide. code is what timecards and paychecks remember.
CREATE TABLE pay_leave_types (
    id       integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code     text NOT NULL UNIQUE,
    name     text NOT NULL,
    paid     boolean NOT NULL DEFAULT true,
    active   boolean NOT NULL DEFAULT true
);
CREATE UNIQUE INDEX pay_leave_types_by_name ON pay_leave_types (lower(name));
INSERT INTO pay_leave_types (code, name) VALUES ('PTO', 'PTO'), ('SICK', 'Sick'), ('HOL', 'Holiday');

-- How a type is earned, by the day it starts, so that a new rule doesn't change what was earned before.
-- A type without any rule has no balance.
CREATE TABLE pay_leave_rules (
    type_id    integer NOT NULL REFERENCES pay_leave_types ON DELETE CASCADE,
    starts     date NOT NULL,
    -- For hours worked, every pay period, once a year, or only what an admin adds.
    method     text NOT NULL CHECK (method IN ('hours', 'period', 'year', 'none')),
    -- What is earned: for every per_hours worked, in each pay period, or each year.
    hours      numeric(7, 2) NOT NULL DEFAULT 0 CHECK (hours >= 0),
    per_hours  numeric(7, 2) NOT NULL DEFAULT 30 CHECK (per_hours > 0),
    -- More after years of service: [{"years": 5, "hours": 4.62}], fewest years first.
    steps      jsonb NOT NULL DEFAULT '[]',
    -- The balance that earning stops at, and the most that goes on into the next leave year. Empty means no limit.
    most       numeric(7, 2) CHECK (most > 0),
    carry      numeric(7, 2) CHECK (carry >= 0),
    -- When a leave year starts: on January 1, or on the day someone was hired.
    year_from  text NOT NULL DEFAULT 'calendar' CHECK (year_from IN ('calendar', 'hired')),
    -- Whether someone who joins during a leave year gets only the part that is left of it.
    prorate    boolean NOT NULL DEFAULT false,
    -- Days from being hired until it can be taken.
    wait_days  integer NOT NULL DEFAULT 0 CHECK (wait_days BETWEEN 0 AND 365),
    -- Whether more can be taken than there is.
    below      boolean NOT NULL DEFAULT false,
    example    boolean NOT NULL DEFAULT false,
    PRIMARY KEY (type_id, starts)
);

-- Employees who don't get a type.
CREATE TABLE pay_leave_without (
    employee_id  integer NOT NULL REFERENCES pay_employees ON DELETE CASCADE,
    type_id      integer NOT NULL REFERENCES pay_leave_types ON DELETE CASCADE,
    PRIMARY KEY (employee_id, type_id)
);

-- What an admin added to a balance or took off. Rows are never changed: another one puts a mistake right.
-- Everything else in a balance is worked out from the rules and the timecards each time.
CREATE TABLE pay_leave_adjustments (
    id           integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    employee_id  integer NOT NULL REFERENCES pay_employees ON DELETE CASCADE,
    type_id      integer NOT NULL REFERENCES pay_leave_types,
    day          date NOT NULL,
    hours        numeric(7, 2) NOT NULL CHECK (hours <> 0),
    reason       text NOT NULL,
    user_id      bigint REFERENCES users ON DELETE SET NULL,
    at           timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX pay_leave_adjustments_by_employee ON pay_leave_adjustments (employee_id);

-- Who changed what about leave, and when. Without an employee it is about a type and its rules.
CREATE TABLE pay_leave_notes (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    employee_id  integer REFERENCES pay_employees ON DELETE CASCADE,
    at           timestamptz NOT NULL DEFAULT now(),
    user_id      bigint REFERENCES users ON DELETE SET NULL,
    action       text NOT NULL
);
CREATE INDEX pay_leave_notes_by_employee ON pay_leave_notes (employee_id);

-- The balances that a pay statement shows, as they were when the run was finished.
ALTER TABLE pay_checks ADD leave jsonb;

-- Flexible spending accounts have limits and W-2 boxes of their own.
ALTER TABLE pay_plans
    DROP CONSTRAINT pay_plans_kind_check,
    ADD CONSTRAINT pay_plans_kind_check CHECK (kind IN ('401k', 'roth', 'health', 'fsa', 'dcfsa', 'hsa', 'after_tax')),
    -- The insurer or whoever runs the plan.
    ADD provider text NOT NULL DEFAULT '',
    -- What the costs of its coverage levels are for: a paycheck, or a month, which paychecks share.
    ADD cost_per text NOT NULL DEFAULT 'paycheck' CHECK (cost_per IN ('paycheck', 'month')),
    -- Whether its cost counts for box 12 code DD of Form W-2.
    ADD on_w2 boolean NOT NULL DEFAULT false;

-- Who a benefit covers, such as the employee only or the family, and what that costs from a day on.
CREATE TABLE pay_plan_levels (
    id       integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    plan_id  integer NOT NULL REFERENCES pay_plans ON DELETE CASCADE,
    name     text NOT NULL,
    UNIQUE (plan_id, name)
);
CREATE TABLE pay_plan_costs (
    level_id  integer NOT NULL REFERENCES pay_plan_levels ON DELETE CASCADE,
    starts    date NOT NULL,
    employee  numeric(12, 2) NOT NULL CHECK (employee >= 0),
    employer  numeric(12, 2) NOT NULL CHECK (employer >= 0),
    PRIMARY KEY (level_id, starts)
);

-- An enrollment counts for pay days from starts to ends. Someone has a plan once at a time, but can have it again later.
ALTER TABLE pay_enrollments
    DROP CONSTRAINT pay_enrollments_pkey,
    ADD id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ADD level_id integer REFERENCES pay_plan_levels,
    ADD starts date,
    ADD ends date;
UPDATE pay_enrollments SET starts = hired FROM pay_employees WHERE pay_employees.id = employee_id;
ALTER TABLE pay_enrollments
    ALTER starts SET NOT NULL,
    ADD CHECK (ends >= starts),
    ADD UNIQUE (employee_id, plan_id, starts);
