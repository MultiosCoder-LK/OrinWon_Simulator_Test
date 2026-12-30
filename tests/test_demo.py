"""What visitors find when the demo opens."""

import json
from datetime import date

import pytest
from pyodide.ffi import run_sync

from demo import example, server


@pytest.fixture(scope="module")
def demo():
    class Later(date):
        """Long after the newest tax tables, when the demo still has to open."""

        @classmethod
        def today(cls):
            return date(2031, 5, 5)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(example, "date", Later)
        yield run_sync(server.start())


def call(demo, method, url, body=None):
    sent = b"" if body is None else json.dumps(body).encode()
    return run_sync(demo.answer(method, url, {"content-type": "application/json"}, sent))


def test_both_people_can_enter_and_have_a_record(demo):
    assert call(demo, "GET", "/api/sections/hr/populus/people").status == 401
    for who, status in (("admin", 200), ("employee", 403)):
        assert call(demo, "POST", f"/demo/enter/{who}").status == 204
        assert call(demo, "GET", "/api/sections/hr/populus/me").status == 200
        assert call(demo, "GET", "/api/sections/hr/populus/people").status == status
    assert call(demo, "POST", "/demo/enter/nobody").status == 404


def test_the_employee_sees_only_their_own(demo):
    assert call(demo, "POST", "/demo/enter/employee").status == 204
    assert {section["slug"] for section in call(demo, "GET", "/api/sections").json()} == {"payroll", "travel", "hr"}
    home = call(demo, "GET", "/api/sections/travel/travel-expense/home")
    assert home.status == 200 and b"Software training in Atlanta" in home.body and b"Trade show" not in home.body


def test_every_email_can_be_read(demo):
    emails = call(demo, "GET", "/demo/emails").json()
    assert {email["address"] for email in emails} == {email for email, _ in server.PEOPLE.values()}


def test_opening_it_again_keeps_what_is_there(demo):
    count = "SELECT count(*) AS n FROM pay_employees"
    before = demo.pool._connection.execute(count).fetchone()
    assert run_sync(server.start()).pool._connection.execute(count).fetchone() == before


def test_reports_open_with_data_and_without_the_demo_s_own_tables(demo):
    assert call(demo, "POST", "/demo/enter/admin").status == 204
    path = "/api/sections/reporting/reporting-tool"
    new = call(demo, "GET", f"{path}/new")
    assert new.status == 200 and new.json()["tables"] == [] and new.json()["left_out"] == []
