-- The plan no longer splits numbers by department. What was entered for each
-- department is added up, and rates are averaged.

CREATE TEMP TABLE merged ON COMMIT DROP AS
    SELECT version_id, year, account_id, month,
           CASE WHEN format = 'percent' THEN round(avg(value), 6) ELSE sum(value) END AS value
    FROM plan_cells JOIN plan_accounts ON plan_accounts.id = account_id
    GROUP BY version_id, year, account_id, month, format;

DELETE FROM plan_cells;
ALTER TABLE plan_cells DROP COLUMN department_id;
ALTER TABLE plan_cells ADD PRIMARY KEY (version_id, year, account_id, month);
INSERT INTO plan_cells (version_id, year, account_id, month, value)
    SELECT version_id, year, account_id, month, value FROM merged;

-- The same for what Undo remembers. An entry was
-- [version, year, department, account, month, before, after].
UPDATE plan_changes SET cells = (
    SELECT coalesce(jsonb_agg(jsonb_build_array(version, year, account, month, before::text, after::text)), '[]')
    FROM (
        SELECT (cell->>0)::integer AS version, (cell->>1)::integer AS year,
               (cell->>3)::integer AS account, (cell->>4)::integer AS month,
               CASE WHEN format = 'percent' THEN round(avg((cell->>5)::numeric), 6) ELSE sum((cell->>5)::numeric) END AS before,
               CASE WHEN format = 'percent' THEN round(avg((cell->>6)::numeric), 6) ELSE sum((cell->>6)::numeric) END AS after
        FROM jsonb_array_elements(cells) AS cell
        LEFT JOIN plan_accounts ON plan_accounts.id = (cell->>3)::integer
        GROUP BY 1, 2, 3, 4, format
    ) AS entries
);

DROP TABLE plan_departments;
