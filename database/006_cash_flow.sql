-- Every plan gets a cash flow statement beside its income statement.

-- Which statement an account is on. For one that is part of another, the top one counts.
-- carries_from is for a balance, such as the cash at the start of a month: each
-- month begins with what that account had a month earlier, and only January is typed.
ALTER TABLE plan_accounts ADD COLUMN statement text NOT NULL DEFAULT 'income' CHECK (statement IN ('income', 'cash'));
ALTER TABLE plan_accounts ADD COLUMN carries_from integer REFERENCES plan_accounts;

-- The same accounts as in sections/finance/budget/templates.py.
CREATE TEMP TABLE cash_lines (kind text, n integer, name text, part_of text, weight integer, headline boolean) ON COMMIT DROP;
INSERT INTO cash_lines VALUES
    ('business', 1, 'Change in cash', NULL, 1, true),
    ('business', 2, 'Cash from operations', 'Change in cash', 1, true),
    ('business', 3, 'Cash from operating income', 'Cash from operations', 1, false),
    ('business', 4, 'Increase in unpaid customer invoices', 'Cash from operations', -1, false),
    ('business', 5, 'Increase in stock', 'Cash from operations', -1, false),
    ('business', 6, 'Increase in unpaid bills', 'Cash from operations', 1, false),
    ('business', 7, 'Interest paid', 'Cash from operations', -1, false),
    ('business', 8, 'Income taxes paid', 'Cash from operations', -1, false),
    ('business', 9, 'Cash from investing', 'Change in cash', 1, false),
    ('business', 10, 'Equipment sold', 'Cash from investing', 1, false),
    ('business', 11, 'Equipment bought', 'Cash from investing', -1, false),
    ('business', 12, 'Cash from financing', 'Change in cash', 1, false),
    ('business', 13, 'Loans received', 'Cash from financing', 1, false),
    ('business', 14, 'Loans paid back', 'Cash from financing', -1, false),
    ('business', 15, 'Paid in by owners', 'Cash from financing', 1, false),
    ('business', 16, 'Paid out to owners', 'Cash from financing', -1, false),
    ('household', 1, 'Change in cash', NULL, 1, true),
    ('household', 2, 'Cash from money left over', 'Change in cash', 1, false),
    ('household', 3, 'Taken out of savings', 'Change in cash', 1, false),
    ('household', 4, 'Moved to savings', 'Change in cash', -1, false),
    ('household', 5, 'Money borrowed', 'Change in cash', 1, false),
    ('blank', 1, 'Change in cash', NULL, 1, true),
    ('blank', 2, 'Cash from the result', 'Change in cash', 1, false),
    ('blank', 3, 'Other cash in', 'Change in cash', 1, false),
    ('blank', 4, 'Other cash out', 'Change in cash', -1, false);

DO $$
DECLARE
    plan record;
    line record;
    ids jsonb;  -- The new accounts by the name they have in cash_lines.
    result integer;
    place integer;
    added integer;
BEGIN
    FOR plan IN SELECT id, CASE WHEN template IN ('household', 'blank') THEN template ELSE 'business' END AS kind FROM plans LOOP
        ids := '{}';
        SELECT max(position) INTO place FROM plan_accounts WHERE plan_id = plan.id;
        place := coalesce(place, 0);
        -- What the income statement comes to is its first account.
        SELECT id INTO result FROM plan_accounts
            WHERE plan_id = plan.id AND parent_id IS NULL AND format = 'money' ORDER BY position, id LIMIT 1;
        FOR line IN
            SELECT * FROM cash_lines WHERE kind = plan.kind
            UNION ALL VALUES (plan.kind, 98, 'Cash at the start', NULL, 1, false), (plan.kind, 99, 'Cash at the end', NULL, 1, true)
            ORDER BY n
        LOOP
            place := place + 1;
            INSERT INTO plan_accounts (plan_id, name, parent_id, weight, headline, position, statement)
            VALUES (
                plan.id,
                line.name || CASE WHEN EXISTS (
                    SELECT FROM plan_accounts WHERE plan_id = plan.id AND lower(name) = lower(line.name)
                ) THEN ' (cash flow)' ELSE '' END,
                (ids->>line.part_of)::integer, line.weight, line.headline, place, 'cash'
            ) RETURNING id INTO added;
            ids := ids || jsonb_build_object(line.name, added);
            IF line.name IN ('Cash from operating income', 'Cash from money left over', 'Cash from the result') THEN
                UPDATE plan_accounts SET month_rule = '{' || result || '}', total_rule = '{' || result || '}' WHERE id = added;
            END IF;
        END LOOP;
        UPDATE plan_accounts SET carries_from = (ids->>'Cash at the end')::integer
            WHERE id = (ids->>'Cash at the start')::integer;
        UPDATE plan_accounts SET
            month_rule = '{' || (ids->>'Cash at the start') || '} + {' || (ids->>'Change in cash') || '}',
            total_rule = '{' || (ids->>'Cash at the start') || '} + {' || (ids->>'Change in cash') || '}'
            WHERE id = (ids->>'Cash at the end')::integer;
    END LOOP;
END $$;
