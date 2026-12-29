-- Update Tax Data: compares payroll's figures with the shared tax data file, for every place and year. What is new or
-- different waits here until someone accepts it. Accepted figures go to pay_tax_figures, like corrections by hand.
CREATE TABLE pay_tax_updates (
    id          integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    -- The day that the file is from.
    published   date NOT NULL,
    user_id     bigint REFERENCES users ON DELETE SET NULL,
    started_at  timestamptz NOT NULL DEFAULT now()
);

-- How it went for the federal government, a state (md), or all local taxes of a state (md:local).
CREATE TABLE pay_tax_results (
    update_id   integer NOT NULL REFERENCES pay_tax_updates ON DELETE CASCADE,
    place       text NOT NULL,
    position    integer NOT NULL,
    -- What was left out, and why.
    message     text NOT NULL DEFAULT '',
    -- How many were the same already.
    confirmed   integer NOT NULL DEFAULT 0,
    PRIMARY KEY (update_id, place)
);

CREATE TABLE pay_tax_findings (
    id          integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    update_id   integer NOT NULL REFERENCES pay_tax_updates ON DELETE CASCADE,
    place       text NOT NULL,
    topic       text NOT NULL,
    year        integer NOT NULL CHECK (year BETWEEN 2000 AND 2100),
    figures     jsonb NOT NULL,
    -- The figures that payroll would use without these, and the year they are from.
    before      jsonb,
    before_year integer,
    source      text NOT NULL,
    url         text NOT NULL,
    note        text NOT NULL DEFAULT '',
    decision    text CHECK (decision IN ('accepted', 'declined')),
    UNIQUE (update_id, place, topic, year)
);
