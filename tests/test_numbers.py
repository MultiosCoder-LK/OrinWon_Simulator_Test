"""Full Social Security numbers: encrypted, masked by default, and only for admins."""

import logging

import pytest

from orinwon.pages import InputError
from sections.payroll.engine import numbers
from tests.test_payroll import BASE, PEOPLE, payroll  # noqa: F401
from tests.test_w2 import EMPLOYER, diner, paid  # noqa: F401

# The number that the Social Security Administration once printed in a pamphlet. It belongs to nobody.
NUMBER = "219-09-9999"
DIGITS = NUMBER.replace("-", "")
MASKED = "XXX-XX-9999"


@pytest.mark.parametrize("typed", [NUMBER, DIGITS, "219 09 9999", f" {NUMBER} "])
def test_ways_to_type_it(typed):
    assert numbers.read(typed) == DIGITS


@pytest.mark.parametrize("typed", ["777", "21909999", "219-099999", "000-12-3456", "666-12-3456", "912-34-5678", "219-00-9999", "219-09-0000"])
def test_what_isnt_a_number(typed):
    with pytest.raises(InputError) as refused:
        numbers.read(typed)
    assert typed not in str(refused.value)


@pytest.fixture
def filled(diner):  # noqa: F811
    diner.id, *_ = paid(diner, ssn=NUMBER, street="2 Example Street, Albany NY 12207")
    diner.post("employer", EMPLOYER)
    return diner


def as_admin(payroll, flag):  # noqa: F811
    with payroll.pool.connection() as db:
        db.execute("UPDATE users SET admin_fl = %s", ("Y" if flag else "N",))


def file(payroll, path):  # noqa: F811
    answer = payroll.site.get(f"{BASE}/{path}")
    assert answer.status_code == 200 and answer.headers["cache-control"] == "no-store"
    return answer.text


def test_masked_until_someone_asks(filled, caplog):
    caplog.set_level(logging.DEBUG)
    id = filled.id
    person = filled.get(f"employees/{id}")
    assert person["ssn_last4"] == "9999" and person["has_ssn"] and "ssn_encrypted" not in person
    for path in ("employees", f"employees/{id}", "basics", "w2s?year=2026", f"w2s/2026/{id}", "quarters/2026/4/NY", "runs"):
        text = filled.site.get(f"{BASE}/{path}").text
        assert NUMBER not in text and DIGITS not in text, path
    answer = filled.site.post(f"{BASE}/numbers", json={"employees": [id, 999999]})
    assert answer.json() == {str(id): NUMBER} and answer.headers["cache-control"] == "no-store"
    for path in ("w2-file?year=2026&format=csv", "quarters/2026/4/NY/wages?format=csv"):
        assert MASKED in file(filled, path) and NUMBER not in file(filled, path)
        assert NUMBER in file(filled, f"{path}&full=true")
    assert NUMBER not in caplog.text and DIGITS not in caplog.text


def test_the_database_only_has_it_encrypted(filled):
    filled.post("w2s/2026/issue", {"employees": [filled.id]})
    with filled.pool.connection() as db:
        tables = [row["tablename"] for row in db.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'").fetchall()]
        everything = "\n".join(str(row) for table in tables for row in db.execute(f'SELECT * FROM "{table}"').fetchall())
    assert "9999" in everything and NUMBER not in everything and DIGITS not in everything


def test_keeping_and_replacing_it(filled):
    id = filled.id
    form = filled.personal(id)
    filled.post(f"people/{id}/personal", form, PEOPLE)
    assert filled.get(f"employees/{id}")["has_ssn"]
    assert "219-00" not in filled.refused(f"people/{id}/personal", form | {"ssn": "219-00-9999"}, PEOPLE)
    # Someone can go back to keeping only four digits.
    filled.post(f"people/{id}/personal", form | {"ssn": "9999"}, PEOPLE)
    assert not filled.get(f"employees/{id}")["has_ssn"] and filled.post("numbers", {"employees": [id]}) == {}
    assert any("Copy A needs full" in warning for warning in filled.get("w2s", year=2026)["warnings"])


def test_what_employees_get(filled):
    filled.post("w2s/2026/issue", {"employees": [filled.id]})
    with filled.pool.connection() as db:
        db.execute("UPDATE pay_employees SET user_id = (SELECT min(id) FROM users) WHERE id = %s", (filled.id,))
    as_admin(filled, False)
    try:
        assert filled.get("me/w2s/2026")["issued"]["form"]["employee"]["ssn"] == MASKED
        assert filled.site.post(f"{BASE}/numbers", json={"employees": [filled.id]}).status_code == 403
        assert filled.site.get(f"{BASE}/w2-file?year=2026&full=true").status_code == 403
        as_admin(filled, True)
        filled.post("employer", EMPLOYER | {"full_ssn": True})
        shown = filled.get(f"w2s/2026/{filled.id}")
        assert shown["status"] == "issued" and shown["issued"]["form"]["employee"]["ssn"] == NUMBER
        as_admin(filled, False)
        assert filled.get("me/w2s/2026")["issued"]["form"]["employee"]["ssn"] == NUMBER
    finally:
        as_admin(filled, True)
        filled.post("employer", EMPLOYER)
