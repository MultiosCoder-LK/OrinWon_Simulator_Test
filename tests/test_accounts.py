import pytest

from orinwon.mail import MailError

from .conftest import SAM, key_in, passcode_in


def allow_more_passcodes(pool):
    with pool.connection() as db:
        db.execute("UPDATE passcodes SET sent_at = sent_at - interval '1 minute'")


def test_register_then_log_in(sam):
    site, _ = sam
    assert site.get("/api/session").json()["user"] == {"email": SAM, "username": None, "is_admin": False}


def test_same_email_registers_once(site, inbox, pool):
    first = site.post("/api/register", json={"email": SAM})
    second = site.post("/api/register", json={"email": " SAM@Example.com "})
    assert (first.status_code, first.text) == (second.status_code, second.text) == (204, "")
    assert "already have" in inbox()[1]
    with pool.connection() as db:
        assert db.execute("SELECT count(*) AS n FROM users").fetchone()["n"] == 1


@pytest.mark.parametrize("bad", ["", "sam", "sam@example", "a b@example.com", "a@b.co\nBcc: x@y.co", "x" * 250 + "@b.co"])
def test_only_email_addresses_register(site, inbox, bad):
    assert site.post("/api/register", json={"email": bad}).status_code == 400
    assert inbox() == []


def test_database_holds_nothing_readable(sam, pool, inbox):
    site, key = sam
    site.post("/api/username", json={"username": "sammy"})
    with pool.connection() as db:
        rows = [str(db.execute(f"SELECT * FROM {t}").fetchall()) for t in ("users", "passcodes", "sessions")]
    everything = " ".join(rows)
    for private in (SAM, "sammy", key, key.replace("-", ""), passcode_in(inbox()[-1]), site.cookies["orinwon_session"]):
        assert private not in everything


def test_both_parts_are_needed(sam, inbox, pool):
    site, key = sam
    allow_more_passcodes(pool)
    site.post("/api/logout")
    site.post("/api/passcode", json={"account": SAM})
    code = passcode_in(inbox()[-1])
    for wrong in ({"passcode": "AAAAAA"}, {"private_key": key[:-1] + "?"}, {"account": "eve@example.com"}):
        form = {"account": SAM, "passcode": code, "private_key": key} | wrong
        assert site.post("/api/login", json=form).status_code == 400
    # Case, spaces and hyphens don't matter.
    form = {"account": SAM, "passcode": f" {code.lower()} ", "private_key": key.replace("-", " ").lower()}
    assert site.post("/api/login", json=form).status_code == 204
    # The passcode is used up.
    assert site.post("/api/login", json=form).status_code == 400


def test_passcode_stops_after_five_tries(sam, inbox, pool):
    site, key = sam
    allow_more_passcodes(pool)
    site.post("/api/passcode", json={"account": SAM})
    right = {"account": SAM, "passcode": passcode_in(inbox()[-1]), "private_key": key}
    for _ in range(5):
        site.post("/api/login", json=right | {"passcode": "AAAAAA"})
    assert site.post("/api/login", json=right).status_code == 400


def test_passcode_expires(sam, inbox, pool):
    site, key = sam
    allow_more_passcodes(pool)
    site.post("/api/passcode", json={"account": SAM})
    with pool.connection() as db:
        db.execute("UPDATE passcodes SET expires_at = expires_at - interval '11 minutes'")
    form = {"account": SAM, "passcode": passcode_in(inbox()[-1]), "private_key": key}
    assert site.post("/api/login", json=form).status_code == 400


def test_passcode_emails_are_limited(site, inbox, pool):
    site.post("/api/register", json={"email": SAM})
    for _ in range(2):
        site.post("/api/passcode", json={"account": SAM})
    assert len(inbox()) == 2  # The key and one passcode: the second request came too soon.
    for _ in range(10):
        allow_more_passcodes(pool)
        site.post("/api/passcode", json={"account": SAM})
    assert len(inbox()) == 1 + 6


def test_unknown_accounts_look_the_same(site, inbox):
    response = site.post("/api/passcode", json={"account": "nobody@example.com"})
    assert (response.status_code, response.text) == (204, "")
    assert inbox() == []


def test_username(sam, inbox, pool):
    site, key = sam
    for bad in ("ab", "has space", "a@b.co", "-dash", "x" * 31):
        assert site.post("/api/username", json={"username": bad}).status_code == 400
    assert site.post("/api/username", json={"username": "Sammy"}).status_code == 204
    allow_more_passcodes(pool)
    site.post("/api/passcode", json={"account": "SAMMY"})
    form = {"account": "sammy", "passcode": passcode_in(inbox()[-1]), "private_key": key}
    assert site.post("/api/login", json=form).status_code == 204


def test_usernames_are_unique(sam, accounts, inbox):
    site, _ = sam
    accounts.set_username(accounts.signed_in(site.cookies["orinwon_session"]), "taken")
    accounts.register("eve@example.com")
    accounts.send_passcode("eve@example.com")
    key, code = key_in(inbox()[-2]), passcode_in(inbox()[-1])
    token = accounts.log_in("eve@example.com", code, key)
    with pytest.raises(Exception, match="taken"):
        accounts.set_username(accounts.signed_in(token), "TAKEN")


def test_admin_replaces_a_lost_key(sam, accounts, inbox, pool):
    site, old_key = sam
    allow_more_passcodes(pool)
    accounts.replace_private_key(accounts.find_id(SAM))
    assert site.get("/api/session").json()["user"] is None
    new_key = key_in(inbox()[-1])
    accounts.send_passcode(SAM)
    code = passcode_in(inbox()[-1])
    with pytest.raises(Exception, match="don't match"):
        accounts.log_in(SAM, code, old_key)
    assert accounts.log_in(SAM, code, new_key)


def test_logging_out_ends_the_session(sam):
    site, _ = sam
    token = site.cookies["orinwon_session"]
    site.post("/api/logout")
    assert site.get("/api/sections", headers={"Cookie": f"orinwon_session={token}"}).status_code == 401


def test_failed_email_leaves_no_account(site, accounts, monkeypatch, pool):
    def fail(*_):
        raise MailError("The email couldn't be sent.")

    monkeypatch.setattr(accounts._mailer, "send", fail)
    assert site.post("/api/register", json={"email": SAM}).status_code == 503
    with pool.connection() as db:
        assert db.execute("SELECT count(*) AS n FROM users").fetchone()["n"] == 0
