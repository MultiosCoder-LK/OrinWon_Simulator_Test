-- Pay period codes and retro pay. See docs/payroll.md.

-- A pay period code: how often its people are paid. Everyone has one at a time.
CREATE TABLE pay_calendars (
    id         integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code       text NOT NULL UNIQUE CHECK (code ~ '^[A-Z0-9][A-Z0-9-]{0,9}$'),
    name       text NOT NULL CHECK (name <> ''),
    frequency  text NOT NULL CHECK (frequency IN ('weekly', 'biweekly', 'semimonthly', 'monthly')),
    -- A day that a pay period starts on. Weekly and biweekly periods are counted from it.
    anchor     date NOT NULL,
    -- Days from the end of a period to its pay day.
    pay_delay  integer NOT NULL CHECK (pay_delay BETWEEN 0 AND 30),
    active     boolean NOT NULL DEFAULT true
);
INSERT INTO pay_calendars (code, name, frequency, anchor, pay_delay)
SELECT CASE frequency WHEN 'weekly' THEN 'WEEKLY' WHEN 'biweekly' THEN 'BIWEEKLY' WHEN 'semimonthly' THEN 'SEMIMONTH' ELSE 'MONTHLY' END,
       CASE frequency WHEN 'weekly' THEN 'Every week' WHEN 'biweekly' THEN 'Every two weeks' WHEN 'semimonthly' THEN 'Twice a month' ELSE 'Every month' END,
       frequency, anchor, pay_delay
FROM pay_settings;
ALTER TABLE pay_settings DROP frequency, DROP anchor, DROP pay_delay;

-- Pay days that an admin moved, such as for a holiday. first is the start of the pay period.
CREATE TABLE pay_calendar_days (
    calendar_id  integer NOT NULL REFERENCES pay_calendars ON DELETE CASCADE,
    first        date NOT NULL,
    pay_day      date NOT NULL,
    PRIMARY KEY (calendar_id, first)
);

-- Which code someone has from a day on. The first one also counts for anything before it.
CREATE TABLE pay_employee_calendars (
    employee_id  integer NOT NULL REFERENCES pay_employees ON DELETE CASCADE,
    starts       date NOT NULL,
    calendar_id  integer NOT NULL REFERENCES pay_calendars,
    PRIMARY KEY (employee_id, starts)
);
CREATE INDEX pay_employee_calendars_by_calendar ON pay_employee_calendars (calendar_id);
INSERT INTO pay_employee_calendars (employee_id, starts, calendar_id)
SELECT pay_employees.id, hired, pay_calendars.id FROM pay_employees, pay_calendars;

CREATE FUNCTION pay_calendar_on(employee integer, day date) RETURNS integer LANGUAGE sql STABLE AS $$
    SELECT calendar_id FROM pay_employee_calendars WHERE employee_id = employee
    ORDER BY starts <= day DESC, CASE WHEN starts <= day THEN starts END DESC, starts LIMIT 1
$$;

-- Each code has its own pay runs and exported time.
ALTER TABLE pay_runs ADD calendar_id integer REFERENCES pay_calendars;
UPDATE pay_runs SET calendar_id = (SELECT id FROM pay_calendars) WHERE kind = 'regular';
ALTER TABLE pay_runs ADD CHECK (kind = 'extra' OR calendar_id IS NOT NULL);
DROP INDEX pay_runs_one_regular;
CREATE UNIQUE INDEX pay_runs_one_regular ON pay_runs (calendar_id, first) WHERE kind = 'regular' AND status <> 'voided';

ALTER TABLE pay_exports
    ADD calendar_id integer REFERENCES pay_calendars,
    -- Pay for time that was paid at an old rate. Like a correction, it only holds the difference.
    ADD retro boolean NOT NULL DEFAULT false,
    -- The extra pay run that pays it. Otherwise the next regular one does.
    ADD separate_run integer REFERENCES pay_runs ON DELETE SET NULL,
    ADD CHECK (correction OR NOT retro);
UPDATE pay_exports SET calendar_id = (SELECT id FROM pay_calendars);
ALTER TABLE pay_exports ALTER calendar_id SET NOT NULL;
DROP INDEX pay_exports_one_original;
CREATE UNIQUE INDEX pay_exports_one_original ON pay_exports (calendar_id, first) WHERE NOT correction;
