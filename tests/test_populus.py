import json
from datetime import date, timedelta
from urllib.parse import quote

import pytest

from sections.payroll.engine.leave import month_reached, months_worked
from tests.test_payroll import PEOPLE, WEEKDAYS, payroll  # noqa: F401

FORM = b"%PDF-1.4\n\x00\xff\xfe a signed form \r\n%%EOF"
TODAY = date.today()


def soon(days):
    return str(TODAY + timedelta(days=days))


@pytest.fixture
def firm(payroll):  # noqa: F811
    payroll.office = payroll.post("labor", {"code": "100", "name": "Office"})["id"]
    payroll.boss = payroll.hire("Boss", payroll.office, "120,000", "salary", state="TX", hired="2020-01-31", job_title="Director")
    payroll.ann = payroll.hire("Ann", payroll.office, state="TX", manager_id=payroll.boss)
    return payroll


def of(firm, id):
    return firm.get(f"people/{id}", PEOPLE)


def send(firm, path, content=FORM, **about):
    about = {"kind": "w4", "name": "W-4 signed.pdf", **about}
    return firm.site.post(f"{PEOPLE}/{path}", content=content, headers={"X-Document": quote(json.dumps(about))})


def as_employee(firm, id):
    """The login that is there stops being an admin and belongs to an employee."""
    with firm.pool.connection() as db:
        db.execute("UPDATE users SET admin_fl = 'N'")
        db.execute("UPDATE pay_employees SET user_id = (SELECT min(id) FROM users) WHERE id = %s", (id,))


def as_admin(firm):
    with firm.pool.connection() as db:
        db.execute("UPDATE users SET admin_fl = 'Y'")


# Months worked


@pytest.mark.parametrize(
    "hired, day, months",
    [
        ("2024-01-15", "2024-01-15", 0), ("2024-01-15", "2024-02-14", 0), ("2024-01-15", "2024-02-15", 1), ("2024-01-15", "2026-01-15", 24),
        ("2024-01-31", "2024-02-28", 0), ("2024-01-31", "2024-02-29", 1), ("2024-01-31", "2024-03-30", 1), ("2024-01-31", "2024-04-30", 3),
        ("2024-02-29", "2025-02-27", 11), ("2024-02-29", "2025-02-28", 12), ("2026-12-01", "2026-11-30", 0),
    ],
)  # fmt: skip
def test_months_worked(hired, day, months):
    assert months_worked(date.fromisoformat(hired), date.fromisoformat(day)) == months


def test_the_day_a_month_is_reached_is_the_first_that_counts():
    for hired in (date(2024, 1, 31), date(2024, 2, 29), date(2023, 8, 30), date(2025, 12, 1)):
        for months in range(1, 40):
            day = month_reached(hired, months)
            assert months_worked(hired, day) == months and months_worked(hired, day - timedelta(days=1)) == months - 1


def test_leave_goes_up_with_the_months_of_the_hire_date(firm):
    """Someone hired on the 31st gets more from the last day of a shorter month."""
    steps = [{"months": 6, "hours": "6"}, {"months": 60, "hours": "8"}]
    rule = {"starts": "2026-01-05", "method": "period", "hours": "4", "steps": steps}
    firm.post("leave/types/PTO", {"name": "PTO", "rule": rule})
    [ann], [boss] = of(firm, firm.ann)["leave"]["balances"], of(firm, firm.boss)["leave"]["balances"]
    # Six months after January 5 is July 5, so the period that ends on July 5 is the first with 6 hours.
    hours = {event["day"]: event["hours"] for event in ann["events"]}
    assert hours["2026-06-21"] == 4 and hours["2026-07-05"] == 6
    assert ann["rate"].startswith("6") and boss["rate"].startswith("8") and boss["next"] is None
    assert ann["next"] == {"months": 60, "hours": 8, "day": "2031-01-05"}
    # A corrected hire date changes what was earned.
    firm.post(f"people/{firm.ann}/job", firm.job(firm.ann, hired="2025-07-01", starts="2025-07-01", reason="Typo"), PEOPLE)
    assert of(firm, firm.ann)["leave"]["balances"][0]["events"][-1]["hours"] == 6


# Who can see what


def test_employees_only_see_themselves(firm):
    document = send(firm, f"people/{firm.ann}/documents", kind="review", name="Review.pdf", shared=False).json()["id"]
    shared = send(firm, f"people/{firm.ann}/documents").json()["id"]
    theirs = send(firm, f"people/{firm.boss}/documents").json()["id"]
    as_employee(firm, firm.ann)
    try:
        for path in ("overview", "people", "people/file", f"people/{firm.ann}", f"people/{firm.boss}", "setup", f"people/{firm.ann}/documents/{shared}/file"):
            assert firm.site.get(f"{PEOPLE}/{path}").status_code == 403, path
        for path in ("people", f"people/{firm.ann}/pay", f"people/{firm.ann}/documents/{shared}/delete", "setup/grades", "numbers"):
            assert firm.site.post(f"{PEOPLE}/{path}", json={}).status_code == 403, path
        assert send(firm, f"people/{firm.ann}/documents").status_code == 403
        mine = firm.get("mine", PEOPLE)
        assert mine["name"] == "Ann" and mine["manager"]["name"] == "Boss"
        assert not {"events", "flags", "logins", "end_reason", "may_return"} & mine.keys()
        assert [row["id"] for row in mine["documents"]] == [shared]
        assert firm.site.get(f"{PEOPLE}/mine/documents/{shared}/file").content == FORM
        for other in (document, theirs):
            assert firm.site.get(f"{PEOPLE}/mine/documents/{other}/file").status_code == 400
        assert send(firm, "mine/documents", kind="state_tax", name="NY IT-2104.pdf").status_code == 200
        assert "tax forms" in send(firm, "mine/documents", kind="review").json()["detail"]
    finally:
        as_admin(firm)
    assert {row["name"] for row in of(firm, firm.ann)["documents"]} == {"Performance review", "Form W-4", "State withholding form"}


def test_needs_a_login(site):
    for path in ("people", "mine", "choices", "basics"):
        assert site.get(f"{PEOPLE}/{path}").status_code == 401


# Documents


def test_a_document_comes_back_as_it_was(firm):
    name = "Ann’s W-4 “2026”.pdf"
    id = send(firm, f"people/{firm.ann}/documents", name=f"C:\\forms\\{name}", signed="2026-01-05").json()["id"]
    [row] = of(firm, firm.ann)["documents"]
    assert (row["file_name"], row["size"], row["signed"], row["is_tax"], row["shared"]) == (name, len(FORM), "2026-01-05", True, True)
    response = firm.site.get(f"{PEOPLE}/people/{firm.ann}/documents/{id}/file")
    assert response.content == FORM and response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"].startswith("attachment") and quote(name, safe="") in response.headers["content-disposition"]
    assert response.headers["x-content-type-options"] == "nosniff" and response.headers["cache-control"] == "no-store"
    with firm.pool.connection() as db:
        assert b"signed form" not in db.execute("SELECT content FROM hr_documents").fetchone()["content"]
    # Someone else's address doesn't open it, and opening it is in the history.
    assert firm.site.get(f"{PEOPLE}/people/{firm.boss}/documents/{id}/file").status_code == 400
    assert [event["kind"] for event in of(firm, firm.ann)["events"]][:2] == ["opened", "document"]
    assert "why" in firm.refused(f"people/{firm.ann}/documents/{id}/delete", {}, PEOPLE)
    firm.post(f"people/{firm.ann}/documents/{id}/delete", {"reason": "Wrong person"}, PEOPLE)
    person = of(firm, firm.ann)
    assert person["documents"] == [] and person["events"][0]["reason"] == "Deleted: Wrong person"


def test_documents_that_dont_fit(firm):
    path = f"people/{firm.ann}/documents"
    for about, content, why in (
        ({"name": "page.html"}, FORM, "PDF"), ({"name": "W4"}, FORM, "PDF"), ({}, b"", "empty"), ({"kind": "gossip"}, FORM, "kind"),
        ({"signed": soon(1)}, FORM, "later than today"), ({}, b"x" * 10_000_001, "larger than 10 MB"),
    ):  # fmt: skip
        response = send(firm, path, content, **about)
        assert response.status_code == 400 and why in response.json()["detail"]
    assert firm.site.post(f"{PEOPLE}/{path}", content=FORM, headers={"X-Document": "%7Bnope"}).status_code == 400


# Records


def test_one_record_for_payroll_and_hr(firm):
    form = firm.personal(firm.ann, street="1 Example St\nApt 2", city="Austin", home_state="TX", zip="78701", email="ann@example.com")
    firm.post(f"people/{firm.ann}/personal", form, PEOPLE)
    employee = firm.get(f"employees/{firm.ann}")
    assert employee["address"] == "1 Example St\nApt 2\nAustin, TX 78701" and employee["email"] == "ann@example.com"
    firm.post(f"people/{firm.ann}/job", firm.job(firm.ann, job_title="Lead"), PEOPLE)
    assert {row["name"]: row["job_title"] for row in firm.get("employees")} == {"Ann": "Lead", "Boss": "Director"}
    # What payroll changes shows in the history here.
    firm.post(f"employees/{firm.ann}", {"filing": "joint", "extra": "25"})
    event = of(firm, firm.ann)["events"][0]
    assert event["kind"] == "taxes" and [change[0] for change in event["changes"]] == ["Filing status", "Extra withholding"]
    assert "ZIP" in firm.refused(f"people/{firm.ann}/personal", form | {"zip": "7870"}, PEOPLE)
    assert "email" in firm.refused(f"people/{firm.ann}/personal", form | {"personal_email": "ann"}, PEOPLE)


def test_time_and_paychecks_show_up(firm):
    firm.work(firm.ann, firm.office, WEEKDAYS)
    status = lambda: {row["first"]: row for row in of(firm, firm.ann)["time"]["periods"]}["2026-11-23"]  # noqa: E731
    if TODAY > date(2027, 1, 20):
        pytest.skip("That period isn't among the latest any more.")
    assert (status()["worked"], status()["status"]) == (80 * 60, "open")
    firm.post("approve-all", {"first": "2026-11-23"})
    assert status()["status"] == "approved"
    firm.post("exports", {"first": "2026-11-23"})
    assert status()["status"] == "exported"
    firm.post(f"runs/{firm.run()}/finish")
    assert status()["status"] == "paid" and status()["check"]["number"]
    person = of(firm, firm.ann)
    assert [check["gross"] for check in person["checks"]] == [1600]
    if TODAY.year == 2026:
        year = person["year"]
        assert year["gross"] == 1600 and round(year["gross"] - year["taxes"] - year["deductions"], 2) == year["net"]
    assert "paid" in firm.refused(f"people/{firm.ann}/delete", {}, PEOPLE)


def test_the_number_never_shows_in_the_history(firm):
    firm.post(f"people/{firm.ann}/personal", firm.personal(firm.ann, ssn="219-09-9999"), PEOPLE)
    person = of(firm, firm.ann)
    assert person["events"][0]["changes"] == [["Social Security number", "", "Changed"]]
    assert person["ssn_last4"] == "9999" and "219-09" not in json.dumps(person) and "21909" not in json.dumps(person)


def test_managers(firm):
    cat = firm.hire("Cat", firm.office, manager_id=firm.ann)
    path = f"people/{firm.boss}/job"
    assert "reports to this person" in firm.refused(path, firm.job(firm.boss, manager_id=cat), PEOPLE)
    assert "own manager" in firm.refused(path, firm.job(firm.boss, manager_id=firm.boss), PEOPLE)
    assert [row["name"] for row in of(firm, firm.boss)["reports"]] == ["Ann"]
    firm.post(f"people/{firm.ann}/end", {"day": str(TODAY - timedelta(days=1)), "kind": "voluntary", "reason": "Moved"}, PEOPLE)
    assert "Reports to Ann, who has left" in of(firm, cat)["flags"] and of(firm, firm.boss)["reports"] == []


def test_leaving_and_coming_back(firm):
    firm.work(firm.ann, firm.office, WEEKDAYS)
    path = f"people/{firm.ann}/end"
    assert "December 4" in firm.refused(path, {"day": "2026-12-03", "kind": "voluntary"}, PEOPLE)
    firm.post(path, {"day": "2026-12-04", "kind": "involuntary", "reason": "Position closed", "may_return": True}, PEOPLE)
    assert firm.get(f"employees/{firm.ann}")["ended"] == "2026-12-04"
    assert "already" in firm.refused(path, {"day": "2026-12-05", "kind": "other"}, PEOPLE)
    firm.post(f"{path}/take-back", {}, PEOPLE)
    person = of(firm, firm.ann)
    assert person["ended"] is None and person["end_reason"] == "" and person["events"][0]["kind"] == "returned"


def test_pay_changes(firm):
    path = f"people/{firm.ann}/pay"
    assert "reason" in firm.refused(path, {"kind": "hourly", "rate": "22", "starts": "2026-12-01"}, PEOPLE)
    assert "already" in firm.refused(path, {"kind": "hourly", "rate": "20", "starts": "2026-12-01", "reason": "Raise"}, PEOPLE)
    assert "January 5" in firm.refused(path, {"kind": "hourly", "rate": "22", "starts": "2025-12-01", "reason": "Raise"}, PEOPLE)
    firm.post(path, {"kind": "hourly", "rate": "22", "starts": "2026-12-01", "reason": "Yearly raise"}, PEOPLE)
    person = of(firm, firm.ann)
    assert [rate["rate"] for rate in person["rates"]] == [22, 20]
    assert person["events"][0]["changes"] == [["Pay", "$20.00 an hour", "$22.00 an hour"]]


def test_a_location_decides_the_state(firm):
    albany = firm.post("setup/locations", {"name": "Albany", "state": "NY"}, PEOPLE)["id"]
    home = firm.post("setup/locations", {"name": "Works from home"}, PEOPLE)["id"]
    assert "already" in firm.refused("setup/locations", {"name": "albany"}, PEOPLE)
    firm.post(f"people/{firm.ann}/job", firm.job(firm.ann, location_id=albany), PEOPLE)
    city = next(place for place in firm.get("places") if place["code"] == "ny")["local"][0]["code"]
    firm.post(f"employees/{firm.ann}", {"places": [{"place": city, "resident": True}]})
    employee = firm.get(f"employees/{firm.ann}")
    assert employee["state"] == "NY" and employee["places"]
    assert "taxes" in firm.refused(f"setup/locations/{albany}", {"name": "Albany", "state": "VT"}, PEOPLE)
    assert "state they live in" in firm.refused(f"people/{firm.ann}/job", firm.job(firm.ann, location_id=home), PEOPLE)
    firm.post(f"people/{firm.ann}/personal", firm.personal(firm.ann, home_state="PA"), PEOPLE)
    firm.post(f"people/{firm.ann}/job", firm.job(firm.ann, location_id=home), PEOPLE)
    employee = firm.get(f"employees/{firm.ann}")
    assert employee["state"] == "PA" and employee["places"] == []
    # Moving house moves the taxes of someone who works there.
    firm.post(f"people/{firm.ann}/personal", firm.personal(firm.ann, home_state="OH"), PEOPLE)
    assert firm.get(f"employees/{firm.ann}")["state"] == "OH"
    assert "on their record" in firm.refused(f"setup/locations/{home}/delete", {}, PEOPLE)
    firm.post(f"setup/locations/{albany}/delete", {}, PEOPLE)


def test_grades_unions_and_the_service_contract_act(firm):
    grade = firm.post("setup/grades", {"code": "G3", "least": "42,000", "most": "60,000"}, PEOPLE)["id"]
    union = firm.post("setup/agreements", {"kind": "union", "name": "Local 12", "welfare": "5"}, PEOPLE)["id"]
    sca = firm.post("setup/agreements", {"kind": "sca", "name": "Base services", "number": "2015-1234", "welfare": "5.36"}, PEOPLE)["id"]
    form = firm.job(firm.ann, grade_id=grade, union_id=union, sca_id=sca, sca_occupation="Janitor", sca_wage="21.50")
    assert "SCA contract" in firm.refused(f"people/{firm.ann}/job", form | {"sca_id": union}, PEOPLE)
    firm.post(f"people/{firm.ann}/job", form, PEOPLE)
    person = of(firm, firm.ann)
    # $20 an hour is $41,600 a year.
    assert "Pay is below the range of grade G3" in person["flags"] and "Pay is below the SCA minimum of $21.50 an hour" in person["flags"]
    assert person["union"]["name"] == "Local 12" and person["sca"]["welfare"] == 5.36
    firm.post(f"people/{firm.ann}/pay", {"kind": "hourly", "rate": "21.50", "starts": "2026-12-01", "reason": "SCA"}, PEOPLE)
    assert not any("Pay is" in flag for flag in of(firm, firm.ann)["flags"])
    setup = firm.get("setup", PEOPLE)
    assert {row["name"]: (row["people"], row["welfare"]) for row in setup["agreements"]} == {"Local 12": (1, None), "Base services": (1, 5.36)}
    assert "kind can't change" in firm.refused(f"setup/agreements/{sca}", {"kind": "union", "name": "Base services"}, PEOPLE)
    # Without the contract its wage goes too.
    firm.post(f"people/{firm.ann}/job", form | {"sca_id": None}, PEOPLE)
    assert of(firm, firm.ann)["sca_wage"] is None


def test_what_needs_attention(firm):
    path = f"people/{firm.ann}"
    before = of(firm, firm.ann)["flags"]
    assert {"No Form W-4 on file", "Form I-9 isn't completed", "No Social Security number", "No home address"} <= set(before)
    send(firm, f"{path}/documents")
    form = firm.personal(firm.ann, i9_done="2026-01-06", authorized_until=soon(30), ssn="219-09-9999", street="1 Example St")
    firm.post(f"{path}/personal", form, PEOPLE)
    firm.post(f"{path}/credentials", {"kind": "license", "name": "Forklift", "expires": soon(-1)}, PEOPLE)
    firm.post(f"{path}/credentials", {"kind": "education", "name": "BA"}, PEOPLE)
    flags = of(firm, firm.ann)["flags"]
    assert len(flags) == 2 and "Permission to work ends" in flags[0] and "Forklift expired" in flags[1]
    overview = firm.get("overview", PEOPLE)
    assert overview["people"] == 2 and overview["yearly_pay"] == 120_000 + 41_600
    assert {row["name"] for row in overview["attention"]} == {"Ann", "Boss"}
    assert any(row["text"] == "1 year here" for row in overview["coming"]) or TODAY.month not in (11, 12)


def test_contacts(firm):
    path = f"people/{firm.ann}/contacts"
    assert "phone" in firm.refused(path, {"kind": "emergency", "name": "Joe"}, PEOPLE)
    firm.post(path, {"kind": "emergency", "name": "Joe", "phone": "555-0101", "relationship": "Brother"}, PEOPLE)
    [contact] = of(firm, firm.ann)["contacts"]
    firm.post(f"people/{firm.boss}/contacts/{contact['id']}/delete", {}, PEOPLE)
    assert of(firm, firm.ann)["contacts"]  # It isn't theirs.
    firm.post(f"{path}/{contact['id']}/delete", {}, PEOPLE)
    assert of(firm, firm.ann)["contacts"] == []


def test_the_directory_as_a_file(firm):
    text = firm.site.get(f"{PEOPLE}/people/file?format=csv").text
    assert "Ann" in text and "Director" in text and "Months worked" in text


def test_the_hire_date_cant_pass_hours_that_are_there(firm):
    firm.work(firm.ann, firm.office, WEEKDAYS[:1])
    assert "November 23" in firm.refused(f"people/{firm.ann}/job", firm.job(firm.ann, hired="2026-11-24", starts="2026-11-24"), PEOPLE)


def test_the_payroll_screens_work_inside_populus(firm):
    assert firm.get("basics", PEOPLE)["employees"] and firm.get(f"leave/people/{firm.ann}", PEOPLE)["employee"]["name"] == "Ann"
