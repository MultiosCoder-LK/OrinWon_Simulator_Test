"""What the screens show: the directory, one person with their time and pay, and what needs attention."""

from datetime import date, timedelta
from decimal import Decimal

from psycopg import Connection

from sections.payroll.engine import calendars, leave, runs, timecards
from sections.payroll.engine.federal import FILINGS
from sections.payroll.engine.leave import month_reached, months_worked
from sections.payroll.engine.people import enrollments_of, load_employees, load_labor, paid_through, rate_on
from sections.payroll.engine.periods import calendar_on, every_settings, load_settings, own_periods

from . import documents, lists
from .records import CREDENTIALS, ENDS, SCHEDULES, WORKERS, load_hr

# How far ahead something that ends or starts is shown.
AHEAD = timedelta(days=60)
FULL_YEAR = 2080


def everyone(db: Connection) -> dict[int, dict]:
    hr = load_hr(db)
    return {id: employee | hr[id] for id, employee in load_employees(db).items()}


def has_left(person: dict, today: date) -> bool:
    return person["ended"] is not None and person["ended"] < today


def manager_of(person: dict, people: dict[int, dict]) -> dict | None:
    return people.get(person["manager_id"])


def _grouped(rows, key: str = "employee_id") -> dict[int, list[dict]]:
    found: dict[int, list[dict]] = {}
    for row in rows:
        found.setdefault(row[key], []).append(row)
    return found


class Checker:
    """Finds what is missing, about to end or doesn't fit on people's records."""

    def __init__(self, db: Connection, today: date) -> None:
        self.today = today
        self.people = everyone(db)
        self.grades, self.agreements = lists.load(db, "grades"), lists.load(db, "agreements")
        self.has_w4 = {row["employee_id"] for row in db.execute("SELECT employee_id FROM hr_documents WHERE kind = 'w4'")}
        self.credentials = _grouped(db.execute("SELECT * FROM hr_credentials WHERE expires IS NOT NULL ORDER BY expires"))
        self.enrolled = {
            row["employee_id"]
            for row in db.execute("SELECT employee_id FROM pay_enrollments WHERE ends IS NULL OR ends > %s", (today,))
        }

    def of(self, id: int) -> list[str]:
        person, today = self.people[id], self.today
        if has_left(person, today):
            return ["Still enrolled in benefits after their last day"] if id in self.enrolled else []
        found = []
        if id not in self.has_w4:
            found.append("No Form W-4 on file")
        if not person["i9_done"]:
            found.append("Form I-9 isn't completed")
        if not person["ssn_last4"]:
            found.append("No Social Security number")
        if not person["address"]:
            found.append("No home address")
        if not person["state"]:
            found.append("No state to work in, so state taxes aren't withheld")
        rate, grade = rate_on(person, today), self.grades.get(person["grade_id"])
        if rate and grade:
            year = rate.rate if rate.kind == "salary" else rate.rate * FULL_YEAR
            if not grade["least"] <= year <= grade["most"]:
                found.append(f"Pay is {'below' if year < grade['least'] else 'above'} the range of grade {grade['code']}")
        if rate and person["sca_id"] and person["sca_wage"]:
            hourly = rate.rate if rate.kind == "hourly" else rate.rate / FULL_YEAR
            if hourly < person["sca_wage"]:
                found.append(f"Pay is below the SCA minimum of ${person['sca_wage']:,.2f} an hour")
        if ends := person["authorized_until"]:
            if ends <= today + AHEAD:
                found.append(f"Permission to work {'ended' if ends < today else 'ends'} on {ends:%B %-d, %Y}")
        for row in self.credentials.get(id, []):
            if row["expires"] <= today + AHEAD:
                found.append(f"{row['name']} {'expired' if row['expires'] < today else 'expires'} on {row['expires']:%B %-d, %Y}")
        boss = manager_of(person, self.people)
        if boss and has_left(boss, today):
            found.append(f"Reports to {boss['name']}, who has left")
        return found


def directory(db: Connection, today: date) -> list[dict]:
    checker, labor = Checker(db, today), load_labor(db)
    places, grades, agreements = lists.load(db, "locations"), checker.grades, checker.agreements
    clocked_in = {row["employee_id"] for row in db.execute("SELECT employee_id FROM pay_shifts WHERE stops IS NULL")}

    def name(of: dict[int, dict], id: int | None, key: str = "name") -> str:
        return of[id][key] if id else ""

    rows = []
    for id, person in checker.people.items():
        rate = rate_on(person, today)
        rows.append(
            {key: person[key] for key in (
                "id", "number", "name", "preferred_name", "job_title", "email", "state", "hired", "ended", "manager_id", "location_id",
                "schedule", "worker_type",
            )}
            | {
                "manager": name(checker.people, person["manager_id"]), "location": name(places, person["location_id"]),
                "grade": name(grades, person["grade_id"], "code"), "union": name(agreements, person["union_id"]),
                "sca": name(agreements, person["sca_id"]), "labor": labor[person["labor_id"]]["name"],
                "pay_kind": rate.kind, "pay_rate": rate.rate, "months": months_worked(person["hired"], min(today, person["ended"] or today)),
                "clocked_in": id in clocked_in, "flags": checker.of(id),
            }
        )  # fmt: skip
    return rows


def table(db: Connection, today: date) -> tuple[list[str], list]:
    """The directory as a file."""
    header = [
        "Name", "Number", "Job title", "Manager", "Work location", "State", "Schedule", "Worker type", "Hire date", "Months worked", "Last day",
        "Pay grade", "Paid by", "Pay", "Union", "SCA contract", "Labor account", "Work email",
    ]  # fmt: skip
    rows = [
        ([row["name"], str(row["number"]), row["job_title"], row["manager"], row["location"], row["state"], SCHEDULES[row["schedule"]],
          WORKERS[row["worker_type"]], row["hired"], str(row["months"]), row["ended"] or "", row["grade"],
          "Hour" if row["pay_kind"] == "hourly" else "Year", row["pay_rate"], row["union"], row["sca"], row["labor"], row["email"]], 0, False)
        for row in directory(db, today)
    ]  # fmt: skip
    return header, rows


def coming_up(db: Connection, people: dict[int, dict], today: date) -> list[dict]:
    """First days, last days, and when leave is earned faster, in the next weeks."""
    until, found = today + AHEAD, []
    here = [person for person in people.values() if not has_left(person, today)]
    types = leave.load_types(db)
    earning = leave.load_people(db, load_settings(db), here, types)
    for person in here:
        def add(day: date, text: str) -> None:
            if today <= day <= until and (person["ended"] is None or day <= person["ended"]):
                found.append({"id": person["id"], "name": person["name"], "day": day, "text": text})

        add(person["hired"], "First day")
        if person["ended"]:
            add(person["ended"], "Last day")
        for years in range(1, 61):
            add(month_reached(person["hired"], years * 12), f"{years} {'year' if years == 1 else 'years'} here")
        for type in types.values():
            for step, hours in (rule.steps if (rule := leave.rule_on(type["rules"], until)) and type["id"] not in earning[person["id"]].without else ()):
                add(month_reached(person["hired"], step), f"{type['name']} goes up to {hours.normalize():f} h after {step} months")
    return sorted(found, key=lambda row: (row["day"], row["name"]))


def overview(db: Connection, today: date) -> dict:
    checker = Checker(db, today)
    here = [person for person in checker.people.values() if not has_left(person, today) and person["hired"] <= today]
    year_ago = today.replace(year=today.year - 1, day=min(today.day, 28))
    rates = [rate_on(person, today) for person in here]
    usual = [rate.rate if rate.kind == "salary" else rate.rate * person["weekly_hours"] * 52 for rate, person in zip(rates, here)]
    flagged = [{"id": id, "name": person["name"], "flags": flags} for id, person in checker.people.items() if (flags := checker.of(id))]
    return {
        "people": len(here),
        "full": sum(person["schedule"] == "full" for person in here),
        "union": sum(person["union_id"] is not None for person in here),
        "sca": sum(person["sca_id"] is not None for person in here),
        "hired": sum(year_ago < person["hired"] <= today for person in checker.people.values()),
        "left": sum(year_ago < person["ended"] < today for person in checker.people.values() if person["ended"]),
        "yearly_pay": sum(usual, Decimal(0)).quantize(Decimal("0.01")),
        "attention": flagged,
        "coming": coming_up(db, checker.people, today),
    }


def _time(db: Connection, person: dict, today: date, checks: list[dict]) -> dict:
    """The latest pay periods from timekeeping, each with how far it is on its way to a paycheck."""
    every, periods = every_settings(db), []
    paid = {check["first"]: check for check in checks if check["first"]}
    for period in own_periods(every, person, today, before=5, after=0):
        settings = every[calendar_on(person, period.first)]
        if person["hired"] > period.last or (person["ended"] and person["ended"] < period.first):
            continue
        _, off, pieces, _ = timecards.load_card(db, settings, period.first, period.last, person["id"]).get(person["id"], timecards.NO_CARD)
        roles = {
            row["role"] for row in db.execute("SELECT role FROM pay_approvals WHERE employee_id = %s AND first = %s", (person["id"], period.first))
        }
        check = paid.get(period.first)
        status = "paid" if check else "exported" if timecards.find_export(db, settings, period.first) else "approved" if "manager" in roles else "open"
        periods.append({
            "first": period.first, "last": period.last, "worked": sum(piece.minutes for piece in pieces),
            "overtime": sum(piece.minutes for piece in pieces if piece.code in ("OT", "DT")), "leave": sum(entry["minutes"] for entry in off),
            "status": status, "check": check and {"id": check["id"], "number": check["number"]},
        })  # fmt: skip
    now = db.execute("SELECT starts FROM pay_shifts WHERE employee_id = %s AND stops IS NULL", (person["id"],)).fetchone()
    return {"clocked_in": now and now["starts"], "periods": periods}


def _year(db: Connection, id: int, checks: list[dict], today: date) -> dict:
    parts: dict[str, Decimal] = {}
    for (part, _), (_, amount) in runs.totals_before(db, today.year).get(id, {}).items():
        parts[part] = parts.get(part, Decimal(0)) + amount
    paid = [check for check in checks if check["pay_day"].year == today.year]
    zero = Decimal(0)
    return {
        "year": today.year, "gross": sum((check["gross"] for check in paid), zero), "net": sum((check["net"] for check in paid), zero),
        "taxes": parts.get("tax", zero), "deductions": parts.get("deduction", zero),
        "employer": parts.get("employer_tax", zero) + parts.get("contribution", zero),
    }  # fmt: skip


HR_FIELDS = (
    "preferred_name", "birth_date", "phone", "personal_email", "street", "city", "home_state", "zip", "job_title", "schedule",
    "weekly_hours", "worker_type", "location_id", "grade_id", "manager_id", "union_id", "sca_id", "sca_occupation", "sca_wage",
    "i9_done", "authorized_until", "end_kind", "end_reason", "may_return",
)  # fmt: skip
PAYROLL_FIELDS = (
    "id", "number", "name", "email", "address", "user_id", "ssn_last4", "has_ssn", "state", "labor_id", "hired", "ended", "flsa_exempt",
    "filing", "two_jobs", "credits", "other_income", "deductions", "extra", "exempt",
)  # fmt: skip
# What only admins see about someone.
PRIVATE = ("user_id", "end_kind", "end_reason", "may_return")


def person(db: Connection, id: int, today: date, names: dict[int, str], own: bool = False) -> dict | None:
    """Someone's record with what timekeeping and payroll have about them. `own` leaves out what only admins see."""
    people = everyone(db)
    found = people.get(id)
    if not found:
        return None
    places, grades, agreements = (lists.load(db, which) for which in lists.LISTS)
    checks = runs.checks_for(db, id)
    boss = manager_of(found, people)
    grade = grades.get(found["grade_id"])
    union, sca = agreements.get(found["union_id"]), agreements.get(found["sca_id"])
    until, codes = min(today, found["ended"] or today), {row["id"]: row["code"] for row in calendars.rows(db)}
    enrolled = enrollments_of(db, today, id)
    if own:
        enrolled = [row for row in enrolled if row["active"] and (row["ends"] is None or row["ends"] >= today)]
    result = {key: found[key] for key in (*PAYROLL_FIELDS, *HR_FIELDS) if not (own and key in PRIVATE)} | {
        "manager": boss and {"id": boss["id"], "name": boss["name"], "job_title": boss["job_title"]},
        "reports": [
            {"id": other["id"], "name": other["name"], "job_title": other["job_title"]}
            for other in people.values() if other["manager_id"] == id and not has_left(other, today)
        ],
        "location": places.get(found["location_id"]),
        "grade": grade and {"code": grade["code"], "name": grade["name"]} | ({} if own else {"least": grade["least"], "most": grade["most"]}),
        "union": union and {key: union[key] for key in ("name", "number", "ends")},
        "sca": sca and {key: sca[key] for key in ("name", "number", "ends", "welfare")},
        "labor": load_labor(db)[found["labor_id"]]["name"],
        "rates": [vars(rate) for rate in found["rates"]],
        "calendars": [{"starts": starts, "code": codes[id]} for starts, id in found["calendars"]],
        "paid_through": None if own else paid_through(db, id),
        "months": months_worked(found["hired"], until),
        "contacts": db.execute("SELECT * FROM hr_contacts WHERE employee_id = %s ORDER BY kind DESC, id", (id,)).fetchall(),
        "credentials": db.execute("SELECT * FROM hr_credentials WHERE employee_id = %s ORDER BY kind, name, id", (id,)).fetchall(),
        "documents": documents.of_person(db, id, names, only_shared=own),
        "time": _time(db, found, today, checks),
        "leave": leave.of_person(db, found, today, names, with_notes=not own),
        "checks": checks,
        "year": _year(db, id, checks, today),
        "enrollments": enrolled,
    }  # fmt: skip
    if own:
        return result
    events = db.execute("SELECT * FROM hr_events WHERE employee_id = %s ORDER BY at DESC, id DESC LIMIT 500", (id,)).fetchall()
    return result | {
        "flags": Checker(db, today).of(id),
        "events": [{key: row[key] for key in ("kind", "day", "changes", "reason", "at")} | {"who": names.get(row["user_id"], "")} for row in events],
    }


def choices() -> dict:
    """The words for what is chosen from a short list."""
    return {
        "schedules": SCHEDULES, "worker_types": WORKERS, "ends": ENDS, "credentials": CREDENTIALS, "filings": FILINGS,
        "documents": [{"kind": kind, "name": name, "is_tax": is_tax} for kind, (name, is_tax) in documents.KINDS.items()],
        "file_types": ",".join(f".{ending}" for ending in documents.MEDIA),
    }  # fmt: skip
