-- 'Y' for people who can open the admin page. To change it for someone:
-- sh start.sh set-admin person@example.com Y

ALTER TABLE users
    ADD COLUMN admin_fl char(1) NOT NULL DEFAULT 'N' CHECK (admin_fl IN ('Y', 'N'));
