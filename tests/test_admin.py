import pytest

from .conftest import SAM, key_in, passcode_in
from .test_accounts import allow_more_passcodes

EVE = "eve@example.com"


@pytest.fixture
def admin(sam, accounts):
    """Sam's browser, with Sam as an admin and Eve as another user."""
    accounts.register(EVE)
    accounts.set_admin(accounts.find_id(SAM), True)
    return sam[0]


def path(accounts, action):
    return f"/api/admin/users/{accounts.find_id(EVE)}/{action}"


def test_only_admins_get_in(sam, accounts, inbox):
    site, _ = sam
    accounts.register(EVE)
    sent = len(inbox())
    for logged_out in (403, 401):
        assert site.get("/api/admin/users").status_code == logged_out
        assert site.post(path(accounts, "passcode")).status_code == logged_out
        assert site.post(path(accounts, "private-key")).status_code == logged_out
        site.post("/api/logout")
    assert len(inbox()) == sent


def test_the_flag_takes_effect_at_once(admin, accounts, pool):
    assert admin.get("/api/session").json()["user"]["is_admin"] is True
    with pool.connection() as db:
        rows = db.execute("SELECT ADMIN_FL FROM users ORDER BY id").fetchall()
    assert [row["admin_fl"] for row in rows] == ["Y", "N"]
    accounts.set_admin(accounts.find_id(SAM), False)
    assert admin.get("/api/admin/users").status_code == 403


def test_the_flag_is_y_or_n(admin, pool):
    with pytest.raises(Exception, match="admin_fl"), pool.connection() as db:
        db.execute("UPDATE users SET admin_fl = 'X'")


def test_list_shows_people_but_no_secrets(admin):
    people = admin.get("/api/admin/users").json()
    assert [(p["email"], p["is_admin"]) for p in people] == [(EVE, False), (SAM, True)]
    assert set(people[0]) == {"id", "email", "username", "is_admin", "created_at"}


def test_resend_passcode(admin, accounts, inbox):
    key = key_in(inbox()[-1])
    assert admin.post(path(accounts, "passcode")).status_code == 204
    assert f"To: {EVE}" in inbox()[-1]
    assert accounts.log_in(EVE, passcode_in(inbox()[-1]), key)
    again = admin.post(path(accounts, "passcode"))
    assert (again.status_code, "No passcode was sent" in again.json()["detail"]) == (400, True)


def test_reset_private_key(admin, accounts, inbox, pool):
    old_key = key_in(inbox()[-1])
    accounts.send_passcode(EVE)
    earlier_code = passcode_in(inbox()[-1])
    assert admin.post(path(accounts, "private-key")).status_code == 204
    assert f"To: {EVE}" in inbox()[-1]
    new_key = key_in(inbox()[-1])
    with pytest.raises(Exception, match="don't match"):
        accounts.log_in(EVE, earlier_code, new_key)
    allow_more_passcodes(pool)
    accounts.send_passcode(EVE)
    code = passcode_in(inbox()[-1])
    with pytest.raises(Exception, match="don't match"):
        accounts.log_in(EVE, code, old_key)
    assert accounts.log_in(EVE, code, new_key)
    # The admin stays logged in.
    assert admin.get("/api/admin/users").status_code == 200


def test_unknown_person(admin):
    assert admin.post("/api/admin/users/999999/private-key").status_code == 400
