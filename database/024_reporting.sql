-- The reporting tool: reports that people build, and the fields and functions they write. See docs/reporting.md.

CREATE TABLE report_reports (
    id           integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name         text NOT NULL,
    summary      text NOT NULL DEFAULT '',
    -- Nobody when the one who made it is gone. Admins can still change it.
    owner_id     integer REFERENCES users ON DELETE SET NULL,
    -- Whether everyone who can open Reports sees it, or only whoever made it.
    shared       boolean NOT NULL DEFAULT false,
    -- The pages, with their visuals and filters.
    definition   jsonb NOT NULL,
    -- Counts up with every change, so that two people can't undo each other's work without noticing.
    version      integer NOT NULL DEFAULT 1,
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now()
);

-- Measures, calculated columns and functions. Every report can use them.
CREATE TABLE report_fields (
    id           integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind         text NOT NULL CHECK (kind IN ('measure', 'column', 'function')),
    -- The table that a calculated column is in, or that a measure is listed under.
    table_name   text NOT NULL DEFAULT '',
    name         text NOT NULL,
    formula      text NOT NULL,
    -- For a function: its inputs, each with a name and whether it is a value or an expression.
    inputs       jsonb NOT NULL DEFAULT '[]',
    -- How it is shown, such as money. Empty follows from the formula.
    format       text NOT NULL DEFAULT '',
    about        text NOT NULL DEFAULT '',
    owner_id     integer REFERENCES users ON DELETE SET NULL,
    version      integer NOT NULL DEFAULT 1,
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now(),
    CHECK (kind <> 'column' OR table_name <> '')
);
-- [Revenue] has to mean one thing. Two tables can each have a column with the same name.
CREATE UNIQUE INDEX report_fields_by_name ON report_fields (kind, lower(name), (CASE kind WHEN 'column' THEN table_name ELSE '' END));
