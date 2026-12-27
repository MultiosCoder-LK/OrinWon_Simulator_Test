-- Populus: the HR record of every employee. See docs/populus.md.
-- pay_employees stays the one row that timekeeping and payroll use. hr_people adds what only HR needs.

-- Leave grows with the months someone has worked since their hire date, instead of with whole years.
UPDATE pay_leave_rules SET steps = (
    SELECT jsonb_agg(jsonb_build_object('months', (step->>'years')::int * 12, 'hours', step->'hours') ORDER BY (step->>'years')::int)
    FROM jsonb_array_elements(steps) AS step
) WHERE steps <> '[]';

-- Where people work. Without a state, such as for people who work from home, it is the state they live in.
CREATE TABLE hr_locations (
    id       integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name     text NOT NULL,
    address  text NOT NULL DEFAULT '',
    state    text NOT NULL DEFAULT '' CHECK (state ~ '^([A-Z]{2})?$'),
    active   boolean NOT NULL DEFAULT true
);
CREATE UNIQUE INDEX hr_locations_by_name ON hr_locations (lower(name));

-- What a grade pays for a year of full-time work.
CREATE TABLE hr_grades (
    id       integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code     text NOT NULL,
    name     text NOT NULL DEFAULT '',
    least    numeric(12, 2) NOT NULL CHECK (least > 0),
    most     numeric(12, 2) NOT NULL CHECK (most >= least),
    active   boolean NOT NULL DEFAULT true
);
CREATE UNIQUE INDEX hr_grades_by_code ON hr_grades (lower(code));

-- Union contracts, and contracts under the Service Contract Act (SCA) with their wage determination.
CREATE TABLE hr_agreements (
    id       integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind     text NOT NULL CHECK (kind IN ('union', 'sca')),
    name     text NOT NULL,
    -- The union's local, or the number of the wage determination.
    number   text NOT NULL DEFAULT '',
    ends     date,
    -- What an SCA contract requires for health and welfare, per hour.
    welfare  numeric(8, 2) CHECK (welfare >= 0),
    active   boolean NOT NULL DEFAULT true
);
CREATE UNIQUE INDEX hr_agreements_by_name ON hr_agreements (kind, lower(name));

CREATE TABLE hr_people (
    employee_id          integer PRIMARY KEY REFERENCES pay_employees ON DELETE CASCADE,
    preferred_name       text NOT NULL DEFAULT '',
    birth_date           date,
    phone                text NOT NULL DEFAULT '',
    personal_email       text NOT NULL DEFAULT '',
    -- The home address. pay_employees.address is made from it, for pay statements and tax forms.
    street               text NOT NULL DEFAULT '',
    city                 text NOT NULL DEFAULT '',
    home_state           text NOT NULL DEFAULT '' CHECK (home_state ~ '^([A-Z]{2})?$'),
    zip                  text NOT NULL DEFAULT '',
    job_title            text NOT NULL DEFAULT '',
    schedule             text NOT NULL DEFAULT 'full' CHECK (schedule IN ('full', 'part')),
    weekly_hours         numeric(5, 2) NOT NULL DEFAULT 40 CHECK (weekly_hours > 0 AND weekly_hours <= 168),
    worker_type          text NOT NULL DEFAULT 'regular' CHECK (worker_type IN ('regular', 'temporary', 'seasonal', 'intern')),
    location_id          integer REFERENCES hr_locations,
    grade_id             integer REFERENCES hr_grades,
    manager_id           integer REFERENCES pay_employees ON DELETE SET NULL CHECK (manager_id <> employee_id),
    union_id             integer REFERENCES hr_agreements,
    sca_id               integer REFERENCES hr_agreements,
    -- The occupation of the wage determination, and the least that it allows per hour.
    sca_occupation       text NOT NULL DEFAULT '',
    sca_wage             numeric(8, 2) CHECK (sca_wage > 0),
    -- When Form I-9 was completed, and until when someone may work here if that ends.
    i9_done              date,
    authorized_until     date,
    end_kind             text NOT NULL DEFAULT '' CHECK (end_kind IN ('', 'voluntary', 'involuntary', 'other')),
    end_reason           text NOT NULL DEFAULT '',
    may_return           boolean
);
CREATE INDEX hr_people_by_manager ON hr_people (manager_id);

-- An address that ends like "City, ST 12345" is taken apart. Any other one stays together.
INSERT INTO hr_people (employee_id, street, city, home_state, zip)
SELECT id, coalesce(btrim(parts[1], E' ,\n\r'), address), coalesce(btrim(parts[2]), ''), coalesce(parts[3], ''), coalesce(parts[4], '')
FROM pay_employees
LEFT JOIN LATERAL regexp_match(address, '^(.*)[,\n]\s*([^,\n]+),\s*([A-Z]{2})\s+([0-9]{5}(?:-[0-9]{4})?)\s*$') AS parts ON true;

CREATE TABLE hr_contacts (
    id            integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    employee_id   integer NOT NULL REFERENCES pay_employees ON DELETE CASCADE,
    kind          text NOT NULL CHECK (kind IN ('emergency', 'dependent')),
    name          text NOT NULL,
    relationship  text NOT NULL DEFAULT '',
    phone         text NOT NULL DEFAULT '',
    birth_date    date
);
CREATE INDEX hr_contacts_by_employee ON hr_contacts (employee_id);

-- Licenses, certifications, education and training.
CREATE TABLE hr_credentials (
    id            integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    employee_id   integer NOT NULL REFERENCES pay_employees ON DELETE CASCADE,
    kind          text NOT NULL CHECK (kind IN ('license', 'certification', 'education', 'training')),
    name          text NOT NULL,
    issuer        text NOT NULL DEFAULT '',
    earned        date,
    expires       date
);
CREATE INDEX hr_credentials_by_employee ON hr_credentials (employee_id);

-- Files as they were uploaded. content is encrypted with the key from .env.
CREATE TABLE hr_documents (
    id           integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    employee_id  integer NOT NULL REFERENCES pay_employees ON DELETE CASCADE,
    kind         text NOT NULL,
    file_name    text NOT NULL,
    size         integer NOT NULL,
    content      bytea NOT NULL,
    signed       date,
    -- Whether the employee sees it too.
    shared       boolean NOT NULL,
    user_id      bigint REFERENCES users ON DELETE SET NULL,
    at           timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX hr_documents_by_employee ON hr_documents (employee_id);

-- What happened to someone's record: hired, a new job or pay, a document that was opened. Rows are never changed.
-- day is when it counts from, and changes is a list of [field, old, new].
CREATE TABLE hr_events (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    employee_id  integer NOT NULL REFERENCES pay_employees ON DELETE CASCADE,
    kind         text NOT NULL,
    day          date NOT NULL,
    changes      jsonb NOT NULL DEFAULT '[]',
    reason       text NOT NULL DEFAULT '',
    user_id      bigint REFERENCES users ON DELETE SET NULL,
    at           timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX hr_events_by_employee ON hr_events (employee_id);
