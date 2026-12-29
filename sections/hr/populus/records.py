"""Changes to someone's record. Each one is kept in their history, with who made it, when and why."""

import re
from datetime import date
from decimal import Decimal

from psycopg import Connection

from orinwon.pages import InputError
from sections.payroll.engine import people, retro
from sections.payroll.engine.people import STATES, Rate, find_employee, load_employees, pay_in_words, rate_on, shown
from sections.payroll.engine.places import built_in

from . import lists

SCHEDULES = {"full": "Full time", "part": "Part time"}
WORKERS = {"regular": "Regular", "temporary": "Temporary", "seasonal": "Seasonal", "intern": "Intern"}
ENDS = {"voluntary": "They chose to leave", "involuntary": "The company ended it", "other": "Other"}
RELATIONS = {"emergency": "Emergency contact", "dependent": "Dependent"}
CREDENTIALS = {"license": "License", "certification": "Certification", "education": "Education", "training": "Training"}

# Which are kept in hr_people, and which in pay_employees because payroll needs them.
PERSONAL = {
    "name": "Legal name", "preferred_name": "Preferred name", "email": "Work email", "personal_email": "Personal email", "phone": "Phone",
    "birth_date": "Birth date", "street": "Street", "city": "City", "home_state": "State of residence", "zip": "ZIP code",
    "i9_done": "Form I-9 completed", "authorized_until": "May work until", "user_id": "Login",
}  # fmt: skip
JOB = {
    "job_title": "Job title", "manager_id": "Manager", "location_id": "Work location", "state": "State they work in", "labor_id": "Labor account",
    "schedule": "Schedule", "weekly_hours": "Hours per week", "worker_type": "Worker type", "grade_id": "Pay grade",
    "flsa_exempt": "Exempt from overtime", "union_id": "Union", "sca_id": "SCA contract", "sca_occupation": "SCA occupation",
    "sca_wage": "SCA minimum wage", "hired": "Hire date",
}  # fmt: skip
IN_PAYROLL = {"name", "email", "user_id", "state", "labor_id", "flsa_exempt", "hired"}


def load_hr(db: Connection) -> dict[int, dict]:
    return {row["employee_id"]: row for row in db.execute("SELECT * FROM hr_people")}


def find(db: Connection, id: int) -> dict:
    """Someone's whole record: what payroll has and what HR adds."""
    return find_employee(db, id) | db.execute("SELECT * FROM hr_people WHERE employee_id = %s", (id,)).fetchone()


def address_of(details: dict) -> str:
    """The home address as it is on pay statements and tax forms."""
    place = ", ".join(part for part in (details["city"], f"{details['home_state']} {details['zip']}".strip()) if part)
    return "\n".join(part for part in (details["street"], place) if part)


def _write(db: Connection, id: int, details: dict) -> None:
    fields = [field for field in details if field not in IN_PAYROLL]
    sets = ", ".join(f"{field} = %({field})s" for field in fields)
    db.execute(f"UPDATE hr_people SET {sets} WHERE employee_id = %(id)s", details | {"id": id})


def _keep_agreements(db: Connection, id: int, details: dict, starts: date) -> None:
    """Pay types go by the agreements that someone was under on the day they worked."""
    db.execute("DELETE FROM hr_memberships WHERE employee_id = %s AND starts >= %s", (id, starts))
    db.execute(
        "INSERT INTO hr_memberships (employee_id, starts, union_id, sca_id) VALUES (%s, %s, %s, %s)",
        (id, starts, details["union_id"], details["sca_id"]),
    )


def _differences(db: Connection, before: dict, after: dict, fields: dict[str, str], logins: dict[int, str]) -> list[list[str]]:
    names = {
        "manager_id": lambda id: load_employees(db)[id]["name"], "location_id": lambda id: lists.load(db, "locations")[id]["name"],
        "grade_id": lambda id: lists.load(db, "grades")[id]["code"], "union_id": lambda id: lists.load(db, "agreements")[id]["name"],
        "sca_id": lambda id: lists.load(db, "agreements")[id]["name"], "labor_id": lambda id: people.load_labor(db)[id]["name"],
        "user_id": lambda id: logins.get(id, "A login that is gone"),
        "schedule": SCHEDULES.get, "worker_type": WORKERS.get,
    }  # fmt: skip

    def text(field: str, value: object) -> str:
        return names[field](value) if value and field in names else shown(value)

    return [[name, text(field, before.get(field)), text(field, after[field])] for field, name in fields.items() if before.get(field) != after[field]]


# Checks


def _check_email(typed: str) -> str:
    typed = typed.strip()
    if typed and not re.fullmatch(r"[^@\s]+@[^@\s]+", typed):
        raise InputError("Enter the email address like name@example.com.")
    return typed


def _clean_personal(details: dict, today: date) -> dict:
    details = {key: " ".join(value.split()) if isinstance(value, str) and key != "street" else value for key, value in details.items()}
    details["street"] = "\n".join(line.strip() for line in details["street"].splitlines() if line.strip())
    details |= {key: _check_email(details[key]) for key in ("email", "personal_email")}
    if details["home_state"] and details["home_state"] not in STATES:
        raise InputError("Choose the state they live in.")
    if details["zip"] and not re.fullmatch(r"[0-9]{5}(-[0-9]{4})?", details["zip"]):
        raise InputError("Enter the ZIP code as 12345 or 12345-6789.")
    if details["birth_date"] and not date(1900, 1, 1) <= details["birth_date"] < today:
        raise InputError("Check the birth date.")
    if details["i9_done"] and details["i9_done"] > today:
        raise InputError("The day that Form I-9 was completed can't be later than today.")
    return details


def _pick(db: Connection, which: str, id: int | None, kept: int | None, what: str, kind: str = "") -> dict | None:
    if not id:
        return None
    found = lists.load(db, which).get(id)
    if not found or (kind and found["kind"] != kind) or not (found["active"] or id == kept):
        raise InputError(f"Choose {what} from the list.")
    return found


def _check_job(db: Connection, id: int | None, details: dict, before: dict, home_state: str) -> dict:
    """What fits together. The location decides the state that taxes the pay, or the home does for a place without one."""
    details = details | {key: " ".join(details[key].split()) for key in ("job_title", "sca_occupation")}
    if not details["job_title"]:
        raise InputError("Enter the job title.")
    if not 0 < details["weekly_hours"] <= 168:
        raise InputError("Enter the hours of a usual week.")
    place = _pick(db, "locations", details["location_id"], before.get("location_id"), "the work location")
    if place:
        details["state"] = place["state"] or home_state
        if not details["state"]:
            raise InputError(f"{place['name']} has no state, so enter the state they live in first. Payroll needs it for taxes.")
    _pick(db, "grades", details["grade_id"], before.get("grade_id"), "the pay grade")
    _pick(db, "agreements", details["union_id"], before.get("union_id"), "the union", "union")
    if not _pick(db, "agreements", details["sca_id"], before.get("sca_id"), "the SCA contract", "sca"):
        details |= {"sca_occupation": "", "sca_wage": None}
    elif details["sca_wage"] is not None and details["sca_wage"] <= 0:
        raise InputError("Leave the SCA minimum wage empty when you don't know it.")
    _check_manager(db, id, details["manager_id"])
    return details


def _check_manager(db: Connection, id: int | None, manager_id: int | None) -> None:
    if not manager_id:
        return
    if manager_id == id:
        raise InputError("Nobody can be their own manager.")
    hr = load_hr(db)
    if manager_id not in hr:
        raise InputError("Choose the manager from the list.")
    above: int | None = manager_id
    while above:
        if above == id:
            raise InputError("That manager reports to this person, directly or through others. Choose someone else.")
        above = hr[above]["manager_id"]


def _check_ends(starts: date, hired: date) -> None:
    if starts < hired:
        raise InputError(f"Choose the hire date, {hired:%B %-d, %Y}, or a later day.")


# Changes


def hire(
    db: Connection, user_id: int | None, personal: dict, job: dict, rate: Rate, today: date, logins: dict[int, str]
) -> int:  # fmt: skip
    """Add someone. Payroll starts with a Form W-4 without adjustments until theirs is entered."""
    personal = _clean_personal(personal, today)
    job = _check_job(db, None, job, {}, personal["home_state"])
    details = personal | job
    zero = Decimal(0)
    id = people.save_employee(db, None, details | {
        "address": address_of(details), "ended": None, "filing": "single", "two_jobs": False, "credits": zero, "other_income": zero,
        "deductions": zero, "extra": zero, "exempt": False, "state_allowances": 0, "state_extra": zero, "state_percent": None,
        "state_exempt": False, "tip_code": "", "places": [],
    }, rate)  # fmt: skip
    _write(db, id, details)
    _keep_agreements(db, id, details, details["hired"])
    changes = [change for change in _differences(db, {}, details, JOB, logins) if change[2] and change[2] != "No"]
    people.note(db, user_id, id, "hired", details["hired"], [*changes, ["Pay", "", pay_in_words(rate)]])
    return id


def change_personal(db: Connection, user_id: int, id: int, details: dict, new_number: bool, today: date, logins: dict[int, str]) -> None:
    before = find(db, id)
    details = _clean_personal(details, today)
    for_payroll = {field: details[field] for field in ("name", "email", "user_id")}
    address = address_of(details)
    if any(before[field] != details[field] for field in ("street", "city", "home_state", "zip")):
        for_payroll["address"] = address
    # Someone who works from home is taxed where they live.
    place = lists.load(db, "locations").get(before["location_id"])
    moved = place and not place["state"] and details["home_state"] != before["state"]
    if moved:
        if not details["home_state"]:
            raise InputError(f"{before['name']} works from {place['name']}, so payroll needs the state they live in.")
        for_payroll |= {"state": details["home_state"], "places": []}
    people.change_employee(db, id, for_payroll)
    _write(db, id, details)
    changes = _differences(db, before, details, PERSONAL, logins)
    if moved:
        changes.append([JOB["state"], before["state"], details["home_state"]])
    if new_number:
        changes.append(["Social Security number", "", "Changed"])
    if changes:
        people.note(db, user_id, id, "personal", today, changes)


def change_job(db: Connection, user_id: int, id: int, details: dict, starts: date, reason: str, logins: dict[int, str]) -> None:
    before = find(db, id)
    details = _check_job(db, id, details, before, before["home_state"])
    _check_ends(starts, details["hired"])
    if details["hired"] != before["hired"]:
        _check_hired(db, before, details["hired"])
    # Local taxes belong to a state.
    local = built_in("local")
    kept = [row for row in before["places"] if local[row["place"]]["state"] == details["state"].lower()]
    people.change_employee(db, id, {field: details[field] for field in ("state", "labor_id", "flsa_exempt", "hired")} | {"places": kept})
    _write(db, id, details)
    if any(before[field] != details[field] for field in ("union_id", "sca_id")):
        _keep_agreements(db, id, details, starts)
    changes = _differences(db, before, details, JOB, logins)
    if len(kept) < len(before["places"]):
        gone = ", ".join(local[row["place"]]["name"] for row in before["places"] if row not in kept)
        changes.append(["Local taxes", gone, ""])
    if changes:
        people.note(db, user_id, id, "job", starts, changes, reason)


def _check_hired(db: Connection, before: dict, hired: date) -> None:
    """Hours and pay from before the hire date would have nobody to belong to."""
    row = db.execute(
        """
        SELECT min(day) AS day FROM (
            SELECT min(starts)::date AS day FROM pay_shifts WHERE employee_id = %(id)s
            UNION ALL SELECT min(day) FROM pay_time_off WHERE employee_id = %(id)s
        ) AS worked
        """,
        {"id": before["id"]},
    ).fetchone()
    if row["day"] and row["day"] < hired:
        raise InputError(f"{before['name']} has time on {row['day']:%B %-d, %Y}, so the hire date can't be later than that.")


def change_pay(db: Connection, user_id: int, id: int, rate: Rate, reason: str, retro_pay: str = "next", today: date | None = None) -> None:
    """A change that dates back also pays the difference for time that was paid already."""
    before = find_employee(db, id)
    if not reason.strip():
        raise InputError("Enter a reason, such as Yearly raise.")
    _check_ends(rate.starts, before["hired"])
    old = rate_on(before, rate.starts)
    if (old.kind, old.rate) == (rate.kind, rate.rate):
        raise InputError("That is their pay on that day already.")
    people.change_employee(db, id, {}, rate, late=True)
    changes, paid = [["Pay", pay_in_words(old), pay_in_words(rate)]], people.paid_through(db, id)
    if paid and rate.starts <= paid:
        owed = retro.post(db, user_id, find_employee(db, id), rate.starts, retro_pay, today or date.today())
        if owed:
            changes.append(["Retro pay" if owed > 0 else "Pay taken back", "", f"${abs(owed):,.2f}, {retro.WAYS[retro_pay]}"])
    people.note(db, user_id, id, "pay", rate.starts, changes, reason)


def preview_retro(db: Connection, id: int, rate: Rate) -> dict:
    """What a change of pay would owe for time that was paid already. Nothing is kept."""
    paid = people.paid_through(db, id)
    if not paid or rate.starts > paid:
        return {"periods": [], "total": Decimal(0)}
    with db.transaction(force_rollback=True):
        people.change_employee(db, id, {}, rate, late=True)
        return retro.preview(db, id, rate.starts)


def end(db: Connection, user_id: int, id: int, day: date, kind: str, reason: str, may_return: bool) -> None:
    before = find(db, id)
    if before["ended"]:
        raise InputError(f"{before['name']} has a last day already. Take it back first.")
    if kind not in ENDS:
        raise InputError("Choose why they leave.")
    late = db.execute(
        "SELECT max(starts)::date AS day FROM pay_shifts WHERE employee_id = %s HAVING max(starts)::date > %s", (id, day)
    ).fetchone()
    if late:
        raise InputError(f"There are hours on {late['day']:%B %-d, %Y}. Choose that day or a later one, or correct the timecard.")
    people.change_employee(db, id, {"ended": day})
    _write(db, id, {"end_kind": kind, "end_reason": " ".join(reason.split()), "may_return": may_return})
    changes = [["Last day", "", shown(day)], ["Why", "", ENDS[kind]], ["May be hired again", "", shown(may_return)]]
    people.note(db, user_id, id, "ended", day, changes, reason)


def take_back_end(db: Connection, user_id: int, id: int, today: date) -> None:
    before = find(db, id)
    if not before["ended"]:
        raise InputError(f"{before['name']} has no last day.")
    people.change_employee(db, id, {"ended": None})
    _write(db, id, {"end_kind": "", "end_reason": "", "may_return": None})
    people.note(db, user_id, id, "returned", today, [["Last day", shown(before["ended"]), ""]])


# Contacts, dependents, licenses and education


def add_contact(db: Connection, user_id: int, id: int, details: dict, today: date) -> None:
    find_employee(db, id)
    details = {key: " ".join(value.split()) if isinstance(value, str) else value for key, value in details.items()}
    if not details["name"]:
        raise InputError("Enter their name.")
    if details["kind"] == "emergency" and not details["phone"]:
        raise InputError("Enter a phone number for the emergency contact.")
    if details["birth_date"] and details["birth_date"] > today:
        raise InputError("Check the birth date.")
    db.execute(
        """
        INSERT INTO hr_contacts (employee_id, kind, name, relationship, phone, birth_date)
        VALUES (%(id)s, %(kind)s, %(name)s, %(relationship)s, %(phone)s, %(birth_date)s)
        """,
        details | {"id": id},
    )
    people.note(db, user_id, id, "personal", today, [[RELATIONS[details["kind"]], "", details["name"]]])


def add_credential(db: Connection, user_id: int, id: int, details: dict, today: date) -> None:
    find_employee(db, id)
    details = {key: " ".join(value.split()) if isinstance(value, str) else value for key, value in details.items()}
    if not details["name"]:
        raise InputError("Enter what it is, such as Forklift operator.")
    if details["earned"] and details["expires"] and details["expires"] < details["earned"]:
        raise InputError("It can't expire before it was earned.")
    db.execute(
        """
        INSERT INTO hr_credentials (employee_id, kind, name, issuer, earned, expires)
        VALUES (%(id)s, %(kind)s, %(name)s, %(issuer)s, %(earned)s, %(expires)s)
        """,
        details | {"id": id},
    )
    people.note(db, user_id, id, "personal", today, [[CREDENTIALS[details["kind"]], "", details["name"]]])


def remove(db: Connection, user_id: int, id: int, table: str, row_id: int, today: date) -> None:
    names = {"hr_contacts": RELATIONS, "hr_credentials": CREDENTIALS}[table]
    row = db.execute(f"DELETE FROM {table} WHERE employee_id = %s AND id = %s RETURNING kind, name", (id, row_id)).fetchone()
    if row:
        people.note(db, user_id, id, "personal", today, [[names[row["kind"]], row["name"], ""]])
