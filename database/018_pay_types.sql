-- Pay types, such as a night differential, hazard pay, weekend pay and double time. See docs/payroll.md.

CREATE TABLE pay_types (
    id     integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name   text NOT NULL,
    -- What the extra pay is for, which decides how federal overtime rules treat it.
    kind   text NOT NULL CHECK (kind IN ('shift', 'hazard', 'weekend', 'double')),
    -- The last day it is paid. Empty means that it goes on.
    ends   date
);
CREATE UNIQUE INDEX pay_types_by_name ON pay_types (lower(name));

-- How a type pays, by the day it starts, so that a new contract doesn't change what was earned before.
CREATE TABLE pay_type_rules (
    type_id      integer NOT NULL REFERENCES pay_types ON DELETE CASCADE,
    starts       date NOT NULL,
    -- A percentage of the hourly pay or dollars an hour on top of it, or so many times the hourly pay.
    how          text NOT NULL CHECK (how IN ('percent', 'amount', 'times')),
    value        numeric(8, 4) NOT NULL CHECK (value > 0),
    -- Whether timekeeping finds the hours by day and time. Without that, an admin chooses it for a shift.
    automatic    boolean NOT NULL,
    -- 0 is Monday. Empty means every day.
    weekdays     integer[] NOT NULL DEFAULT '{}' CHECK (weekdays <@ ARRAY[0, 1, 2, 3, 4, 5, 6]),
    -- Without times it is the whole day. A time to that isn't later than from is on the next day.
    from_time    time,
    to_time      time,
    -- Whether all of a day's work gets it once most of its hours are in that time, or only the hours that are.
    whole_shift  boolean NOT NULL DEFAULT false,
    -- Whether hours that are paid as overtime get it too.
    on_overtime  boolean NOT NULL DEFAULT true,
    PRIMARY KEY (type_id, starts),
    CHECK ((from_time IS NULL) = (to_time IS NULL))
);

-- The union and SCA agreements whose people get it. Without any, everyone who is paid by the hour does.
CREATE TABLE pay_type_agreements (
    type_id       integer NOT NULL,
    starts        date NOT NULL,
    agreement_id  integer NOT NULL REFERENCES hr_agreements,
    PRIMARY KEY (type_id, starts, agreement_id),
    FOREIGN KEY (type_id, starts) REFERENCES pay_type_rules ON DELETE CASCADE
);

-- Types that an admin chose for a shift.
CREATE TABLE pay_shift_types (
    shift_id  integer NOT NULL REFERENCES pay_shifts ON DELETE CASCADE,
    type_id   integer NOT NULL REFERENCES pay_types,
    PRIMARY KEY (shift_id, type_id)
);
CREATE INDEX pay_shift_types_by_type ON pay_shift_types (type_id);

CREATE TABLE pay_type_notes (
    id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    at       timestamptz NOT NULL DEFAULT now(),
    user_id  bigint REFERENCES users ON DELETE SET NULL,
    action   text NOT NULL
);

-- Which agreements someone was under, by the day it started, so that a correction of old time pays what counted then.
CREATE TABLE hr_memberships (
    employee_id  integer NOT NULL REFERENCES pay_employees ON DELETE CASCADE,
    starts       date NOT NULL,
    union_id     integer REFERENCES hr_agreements,
    sca_id       integer REFERENCES hr_agreements,
    PRIMARY KEY (employee_id, starts)
);
INSERT INTO hr_memberships (employee_id, starts, union_id, sca_id)
SELECT employee_id, hired, union_id, sca_id FROM hr_people JOIN pay_employees ON pay_employees.id = employee_id;

-- The part of an amount that is qualified overtime compensation. Pay types raise the rate that it is half of.
ALTER TABLE pay_export_lines
    ADD premium numeric(12, 2) NOT NULL DEFAULT 0,
    DROP CONSTRAINT pay_export_lines_not_empty,
    ADD CONSTRAINT pay_export_lines_not_empty CHECK (minutes <> 0 OR flsa_minutes <> 0 OR amount <> 0 OR premium <> 0);
UPDATE pay_export_lines SET premium = round(rate * flsa_minutes / 120, 2);
