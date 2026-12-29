-- What people who aren't admins can open. Admins can always open everything.

-- access says what the group can do in each section, application and tab, by its address:
-- {"accounting": "read", "accounting/accounting-system/bills": "full"}. What isn't named follows
-- the application or section it is in, and a section that isn't named can't be opened.
CREATE TABLE user_groups (
    id       integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name     text NOT NULL CHECK (name <> ''),
    summary  text NOT NULL DEFAULT '',
    access   jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(access) = 'object')
);
CREATE UNIQUE INDEX user_groups_by_name ON user_groups (lower(name));

-- Who is in a group: a login, or an employee, for whichever login they are connected to.
CREATE TABLE user_group_members (
    group_id     integer NOT NULL REFERENCES user_groups ON DELETE CASCADE,
    user_id      bigint REFERENCES users ON DELETE CASCADE,
    employee_id  integer REFERENCES pay_employees ON DELETE CASCADE,
    CHECK (num_nonnulls(user_id, employee_id) = 1),
    UNIQUE (group_id, user_id),
    UNIQUE (group_id, employee_id)
);
CREATE INDEX user_group_members_by_user ON user_group_members (user_id);
CREATE INDEX user_group_members_by_employee ON user_group_members (employee_id);

INSERT INTO user_groups (name, summary, access) VALUES (
    'Accounts Payable',
    'Enters and pays bills, keeps the vendors, and approves expense reports.',
    '{
        "finance": "none",
        "payroll": "none",
        "hr": "none",
        "accounting": "read",
        "accounting/accounting-system/journals": "full",
        "accounting/accounting-system/bills": "full",
        "accounting/accounting-system/bill-payments": "full",
        "accounting/accounting-system/vendors": "full",
        "travel": "full"
    }'
);
