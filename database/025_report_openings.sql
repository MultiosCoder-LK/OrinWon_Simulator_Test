-- Which user groups see a field that the reporting tool found by itself. Without a row, only admins do.
-- See sections/reporting/tool/automatic.py.
CREATE TABLE report_openings (
    table_name   text NOT NULL,
    column_name  text NOT NULL,
    group_id     integer NOT NULL REFERENCES user_groups ON DELETE CASCADE,
    PRIMARY KEY (table_name, column_name, group_id)
);
