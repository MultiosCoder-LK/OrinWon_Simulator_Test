-- Email addresses and usernames are stored twice: as a keyed hash, to look
-- people up and keep each one unique, and encrypted, so the site can write to
-- them. Private keys, passcodes and sessions are stored only as hashes.

CREATE TABLE users (
    id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email_hash          bytea NOT NULL UNIQUE,
    email_encrypted     bytea NOT NULL,
    username_hash       bytea UNIQUE,
    username_encrypted  bytea,
    private_key_hash    bytea NOT NULL,
    created_at          timestamptz NOT NULL DEFAULT now(),
    CHECK ((username_hash IS NULL) = (username_encrypted IS NULL))
);

CREATE TABLE passcodes (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id        bigint NOT NULL REFERENCES users ON DELETE CASCADE,
    passcode_hash  bytea NOT NULL,
    sent_at        timestamptz NOT NULL DEFAULT now(),
    expires_at     timestamptz NOT NULL,
    tries          integer NOT NULL DEFAULT 0
);
CREATE INDEX passcodes_by_user ON passcodes (user_id, sent_at DESC);

CREATE TABLE sessions (
    token_hash  bytea PRIMARY KEY,
    user_id     bigint NOT NULL REFERENCES users ON DELETE CASCADE,
    expires_at  timestamptz NOT NULL
);
CREATE INDEX sessions_by_user ON sessions (user_id);
