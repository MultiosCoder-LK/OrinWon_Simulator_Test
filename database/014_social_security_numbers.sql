-- Full Social Security numbers. See docs/payroll.md.

-- Encrypted with the key from .env, so the database or a copy of it doesn't have the numbers.
-- ssn_last4 stays readable, for the masked number. Without a full number it can be there alone.
ALTER TABLE pay_employees
    ADD ssn_encrypted bytea,
    ADD CHECK (ssn_encrypted IS NULL OR ssn_last4 <> '');

-- Whether employees' copies of the W-2 show the full number. Masking it there is allowed, but not on what the government gets.
ALTER TABLE pay_employer ADD full_ssn boolean NOT NULL DEFAULT false;
