"""Trips and expense reports: who may do what with them, their approval, and what is posted in the end.

Someone submits one. Their manager approves it, and then Accounts Payable. Each of them can send it back.
An approved report becomes a bill in accounting, which Accounts Payable pays like any other bill.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from fastapi import HTTPException
from psycopg import Connection

from orinwon.access import Level, PageAccess
from orinwon.accounts import User
from orinwon.pages import InputError
from sections.accounting.ledger import books, parties
from sections.accounting.ledger.books import Header, Line, label
from sections.accounting.ledger.chart import load_accounts

from . import costs, expenses

ZERO = Decimal(0)
PREFIX = {"report": "EXP-", "trip": "TRIP-"}
AREA = {"report": "expenses", "trip": "trips"}
NAMES = {"report": "expense report", "trip": "trip"}
# While it is one of these, it can change.
OPEN = ("draft", "returned")
SPENDING = ("expense", "cost_of_sales", "other_expense")


@dataclass(frozen=True)
class Viewer:
    """The person who is asking, and what they may do with each trip and report."""

    user: User
    access: PageAccess
    # Who they are as an employee, if their login is connected to one.
    employee: int | None

    @property
    def is_admin(self) -> bool:
        return self.access.all.is_admin

    def full(self, kind: str) -> bool:
        return self.access.may(Level.FULL, AREA[kind])

    def for_whom(self, wanted: int | None, kind: str) -> int:
        """Whose new trip or expense it is: their own, or anyone's with full access."""
        id = wanted or self.employee
        if not id:
            raise InputError("Choose the employee this is for. Your own login isn't connected to one.")
        if id != self.employee and not self.full(kind):
            raise HTTPException(403, "You can only do this for yourself.")
        return id

    def owns(self, row: dict) -> bool:
        return self.employee is not None and row["employee_id"] == self.employee

    def manages(self, form: dict) -> bool:
        return self.employee is not None and form["manager_id"] == self.employee

    def may_see(self, form: dict) -> bool:
        if self.owns(form) or self.access.may(Level.READ, AREA[form["kind"]], "payable"):
            return True
        return self.manages(form) and form["status"] != "draft"

    def may_keep(self, form: dict) -> bool:
        """Whether it is theirs to look after: change, submit and take back."""
        return self.owns(form) or self.full(form["kind"])

    def may_edit(self, form: dict) -> bool:
        return form["status"] in OPEN and self.may_keep(form)

    def why_not_decide(self, db: Connection, form: dict) -> str:
        """Empty if they may approve it or send it back now."""
        if form["status"] not in ("manager", "payable"):
            return "This isn't waiting for approval any more. Reload the page."
        if self.owns(form):
            return "Nobody can approve their own. Someone else has to."
        if self.is_admin:
            return ""
        if form["status"] == "manager":
            return "" if self.manages(form) else "This waits for their manager."
        if not self.access.may(Level.FULL, "payable"):
            return "This waits for Accounts Payable."
        first = db.execute(
            "SELECT user_id FROM travel_steps WHERE form_id = %s AND action = 'Approved' AND stage = 'manager' ORDER BY id DESC LIMIT 1",
            (form["id"],),
        ).fetchone()
        if first and first["user_id"] == self.user.id:
            return "You approved this as their manager, so someone else in Accounts Payable has to approve it too."
        return ""


def viewer(db: Connection, user: User, access: PageAccess) -> Viewer:
    row = db.execute("SELECT id FROM pay_employees WHERE user_id = %s", (user.id,)).fetchone()
    return Viewer(user, access, row and row["id"])


SELECT = """
    SELECT travel_forms.*, pay_employees.name AS employee, manager_id, boss.name AS manager,
           (boss.user_id IS NOT NULL) AS manager_can_log_in
    FROM travel_forms
    JOIN pay_employees ON pay_employees.id = employee_id
    LEFT JOIN hr_people ON hr_people.employee_id = travel_forms.employee_id
    LEFT JOIN pay_employees AS boss ON boss.id = manager_id
"""


def find(db: Connection, who: Viewer, id: int) -> dict:
    row = db.execute(f"{SELECT} WHERE travel_forms.id = %s", (id,)).fetchone()
    # The same answer for one that isn't there, so that nobody can find out which numbers exist.
    if not row or not who.may_see(row):
        raise InputError("That doesn't exist, or you don't have access to it.")
    return row


def find_mine(db: Connection, who: Viewer, id: int, kind: str | None = None) -> dict:
    """One that they can change now."""
    form = find(db, who, id)
    if kind and form["kind"] != kind:
        raise InputError(f"Choose {'an expense report' if kind == 'report' else 'a trip'}.")
    if not who.may_keep(form):
        raise HTTPException(403, "Only the person it is for can change this.")
    if form["status"] not in OPEN:
        raise InputError("This was submitted, so it can't change. Take it back first.")
    return form


def name_of(form: dict) -> str:
    return f"{PREFIX[form['kind']]}{form['number']}"


def note(db: Connection, form_id: int, user_id: int | None, action: str, stage: str = "", text: str = "") -> None:
    db.execute(
        "INSERT INTO travel_steps (form_id, user_id, action, stage, note) VALUES (%s, %s, %s, %s, %s)",
        (form_id, user_id, action, stage, text.strip()),
    )


def touch(db: Connection, id: int) -> None:
    db.execute("UPDATE travel_forms SET version = version + 1 WHERE id = %s", (id,))


def save(
    db: Connection, who: Viewer, id: int | None, kind: str, title: str, purpose: str, starts: date | None, ends: date | None,
    employee: int | None = None, trip: int | None = None, example: bool = False,
) -> int:  # fmt: skip
    title = " ".join(title.split())
    if not title:
        raise InputError("Give it a name, such as Client visit in Denver.")
    if starts and ends and ends < starts:
        raise InputError("The last day can't be before the first.")
    if id:
        find_mine(db, who, id, kind)
        db.execute(
            "UPDATE travel_forms SET title = %s, purpose = %s, starts = %s, ends = %s, version = version + 1 WHERE id = %s",
            (title, purpose.strip(), starts, ends, id),
        )
        return id
    if trip:
        about = find(db, who, trip)
        if about["kind"] != "trip" or not who.may_keep(about):
            raise InputError("Choose one of your own trips.")
        employee = about["employee_id"]
    employee = who.for_whom(employee, kind)
    if not db.execute("SELECT 1 FROM pay_employees WHERE id = %s", (employee,)).fetchone():
        raise InputError("That employee doesn't exist any more. Reload the page.")
    id = db.execute(
        """
        INSERT INTO travel_forms (kind, number, employee_id, title, purpose, starts, ends, trip_id, example)
        VALUES (%(kind)s, (SELECT coalesce(max(number) + 1, 1001) FROM travel_forms WHERE kind = %(kind)s),
                %(employee)s, %(title)s, %(purpose)s, %(starts)s, %(ends)s, %(trip)s, %(example)s) RETURNING id
        """,
        {"kind": kind, "employee": employee, "title": title, "purpose": purpose.strip(), "starts": starts, "ends": ends, "trip": trip, "example": example},
    ).fetchone()["id"]
    note(db, id, who.user.id, "Started")
    return id


def delete(db: Connection, who: Viewer, id: int) -> None:
    form = find_mine(db, who, id)
    db.execute("DELETE FROM travel_forms WHERE id = %s", (form["id"],))


# Approval


def submit(db: Connection, who: Viewer, id: int, today: date) -> None:
    form = find_mine(db, who, id)
    if not form["purpose"]:
        raise InputError("Say what it is for first. The approvers and the IRS ask for the business purpose.")
    if form["kind"] == "report":
        rows = expenses.of_form(db, id, today)
        if not rows:
            raise InputError("Add at least one expense first.")
    else:
        if not form["starts"] or not form["ends"]:
            raise InputError("Enter the first and last day of the trip.")
        rows = costs.of_form(db, id)
        if not rows:
            raise InputError("Add what the trip will cost first, such as the flight and the hotel.")
    stops = [f"{row['category']}: {text}" for row in rows for text in row["stops"]]
    if stops:
        raise InputError(" ".join(stops[:3]))
    db.execute("UPDATE travel_forms SET status = 'manager', version = version + 1 WHERE id = %s", (id,))
    note(db, id, who.user.id, "Submitted")


def may_take_back(form: dict) -> bool:
    """Also an approved trip, because it needs approval again after a change."""
    return form["status"] in ("manager", "payable") or (form["kind"] == "trip" and form["status"] == "approved")


def take_back(db: Connection, who: Viewer, id: int) -> None:
    form = find(db, who, id)
    if not who.may_keep(form):
        raise HTTPException(403, "Only the person it is for can take this back.")
    if not may_take_back(form):
        raise InputError("This can't be taken back any more. Reload the page.")
    db.execute("UPDATE travel_forms SET status = 'draft', version = version + 1 WHERE id = %s", (id,))
    note(db, id, who.user.id, "Taken back")


def decide(db: Connection, who: Viewer, id: int, version: int, approve: bool, text: str, today: date) -> None:
    form = find(db, who, id)
    problem = who.why_not_decide(db, form)
    if problem:
        raise InputError(problem)
    if form["version"] != version:
        raise InputError("This changed since you opened it. Reload the page and look at it again.")
    stage = form["status"]
    if not approve:
        if not text.strip():
            raise InputError("Say what has to change.")
        status, action = "returned", "Sent back"
    else:
        status, action = ("payable" if stage == "manager" else "approved"), "Approved"
    db.execute("UPDATE travel_forms SET status = %s, version = version + 1 WHERE id = %s", (status, id))
    note(db, id, who.user.id, action, stage, text)
    if status == "approved" and form["kind"] == "report":
        _post(db, who.user.id, form, today)


def undo(db: Connection, who: Viewer, id: int, version: int, text: str) -> None:
    """Take back the last approval, for a mistake that is found before it is paid."""
    form = find(db, who, id)
    if not who.access.may(Level.FULL, "payable"):
        raise HTTPException(403, "Only Accounts Payable can do this.")
    if form["status"] != "approved" or form["version"] != version:
        raise InputError("This changed since you opened it. Reload the page.")
    if not text.strip():
        raise InputError("Say why.")
    for posted in (form["bill_id"], form["entry_id"]):
        if posted:
            books.void(db, who.user.id, posted, books.find(db, posted)["version"], "travel")
    db.execute("UPDATE travel_forms SET status = 'payable', bill_id = NULL, entry_id = NULL, version = version + 1 WHERE id = %s", (id,))
    note(db, id, who.user.id, "Approval undone", "payable", text)


# Posting


def _vendor(db: Connection, employee_id: int) -> int:
    """The vendor that pays this person back. A first report adds it."""
    known = db.execute("SELECT party_id FROM travel_vendors WHERE employee_id = %s", (employee_id,)).fetchone()
    if known:
        return known["party_id"]
    person = db.execute("SELECT name, email, address FROM pay_employees WHERE id = %s", (employee_id,)).fetchone()
    taken = {row["name"].lower() for row in db.execute("SELECT name FROM ledger_parties WHERE kind = 'vendor'")}
    wanted = name = f"{person['name'][:80]} (employee)"
    count = 2
    while name.lower() in taken:
        name, count = f"{wanted} {count}", count + 1
    party = parties.save(db, None, "vendor", name, person["email"], "", person["address"], terms_days=0)
    db.execute("INSERT INTO travel_vendors VALUES (%s, %s)", (employee_id, party))
    # Paying an employee back never goes on a 1099.
    db.execute("INSERT INTO ledger_vendor_tax (party_id, box) VALUES (%s, 'none')", (party,))
    return party


def _post(db: Connection, user_id: int, form: dict, today: date) -> None:
    accounts = load_accounts(db)
    settings = db.execute("SELECT * FROM travel_settings").fetchone()
    name = name_of(form)
    owed: list[Line] = []
    company: list[Line] = []
    credits: dict[int, Decimal] = {}
    for row in expenses.of_form(db, form["id"], today):
        account = accounts.get(row["account_id"])
        if not account or not account.active or account.type not in SPENDING:
            raise InputError(f"{row['category']} has no active expense account. Choose one in Setup first.")
        memo = ", ".join(text for text in (f"{row['day']:%b %-d}", row["category"], row["merchant"]) if text)
        if row["paid_by"] == "employee":
            owed.append(Line(account.id, row["amount"], memo))
            continue
        card = accounts.get(settings["card_account_id"])
        if not card or not card.active or card.role:
            raise InputError("Choose the account that company cards are paid from in Setup first.")
        company.append(Line(account.id, row["amount"], memo))
        credits[card.id] = credits.get(card.id, ZERO) - row["amount"]
    bill = entry = None
    memo = f"{form['employee']}: {form['title']}"
    if owed:
        header = Header("bill", today, _vendor(db, form["employee_id"]), today, name, memo)
        bill = books.save(db, user_id, header, owed, example=form["example"], source="travel")
    if company:
        company += [Line(account, amount, memo) for account, amount in credits.items() if amount]
        entry = books.save(db, user_id, Header("journal", today, reference=name, memo=memo), company, example=form["example"], source="travel")
    db.execute("UPDATE travel_forms SET bill_id = %s, entry_id = %s WHERE id = %s", (bill, entry, form["id"]))


def posted(db: Connection, form: dict) -> dict:
    """The bill and entry in accounting, and how much of the bill is still to be paid."""
    found: dict = {"bill": None, "entry": None}
    for key in found:
        if form[f"{key}_id"]:
            row = books.find(db, form[f"{key}_id"])
            found[key] = {"id": row["id"], "kind": row["kind"], "label": label(row["kind"], row["number"]), "total": row["total"]}
    if found["bill"]:
        paid = sum((one["amount"] for one in books.payments_of(db, form["bill_id"])), ZERO)
        found["bill"]["left"] = found["bill"]["total"] - paid
    return found


# Lists


def _totals(db: Connection, ids: list[int]) -> dict[int, dict]:
    rows = db.execute(
        """
        SELECT form_id, sum(amount) AS total, coalesce(sum(amount) FILTER (WHERE paid_by = 'employee'), 0) AS owed, count(*) AS items
        FROM travel_expenses WHERE form_id = ANY(%(ids)s) GROUP BY form_id
        UNION ALL
        SELECT form_id, sum(amount), 0, count(*)
        FROM travel_costs WHERE form_id = ANY(%(ids)s) GROUP BY form_id
        """,
        {"ids": ids},
    )
    return {row["form_id"]: row for row in rows}


def brief(db: Connection, who: Viewer, rows: list[dict]) -> list[dict]:
    totals = _totals(db, [row["id"] for row in rows])
    left = {
        row["id"]: row["left"]
        for row in db.execute(
            """
            SELECT bill.id, bill.total - coalesce(sum(amount) FILTER (WHERE NOT payment.voided), 0) AS left
            FROM ledger_transactions AS bill
            LEFT JOIN ledger_applications ON document_id = bill.id
            LEFT JOIN ledger_transactions AS payment ON payment.id = payment_id
            WHERE bill.id = ANY(%s) GROUP BY bill.id
            """,
            ([row["bill_id"] for row in rows if row["bill_id"]],),
        )
    }
    found = []
    for row in rows:
        sums = totals.get(row["id"], {"total": ZERO, "owed": ZERO, "items": 0})
        status = row["status"]
        if status == "approved" and row["kind"] == "report":
            status = "paid" if not left.get(row["bill_id"]) else "to_pay"
        found.append({
            "id": row["id"], "kind": row["kind"], "name": name_of(row), "title": row["title"], "employee": row["employee"],
            "employee_id": row["employee_id"], "starts": row["starts"], "ends": row["ends"], "status": status,
            "waits_for": waits_for(row), "total": sums["total"], "owed": sums["owed"], "items": sums["items"], "mine": who.owns(row),
        })  # fmt: skip
    return found


def waits_for(form: dict) -> str:
    if form["status"] == "payable":
        return "Accounts Payable"
    if form["status"] == "manager":
        if not form["manager"]:
            return "an admin, because they have no manager in Populus"
        return form["manager"] if form["manager_can_log_in"] else f"{form['manager']}, who has no login yet, or an admin"
    return ""


def listed(db: Connection, who: Viewer, kind: str, everyone: bool) -> list[dict]:
    where, values = "travel_forms.kind = %s", [kind]
    if not (everyone and who.access.may(Level.READ, AREA[kind], "payable")):
        where, values = f"{where} AND travel_forms.employee_id = %s", [kind, who.employee]
    rows = db.execute(f"{SELECT} WHERE {where} ORDER BY travel_forms.id DESC LIMIT 1000", values).fetchall()
    return brief(db, who, rows)


def to_decide(db: Connection, who: Viewer) -> list[dict]:
    rows = db.execute(f"{SELECT} WHERE travel_forms.status IN ('manager', 'payable') ORDER BY travel_forms.id").fetchall()
    return brief(db, who, [row for row in rows if who.may_see(row) and not who.why_not_decide(db, row)])


def decided(db: Connection, who: Viewer) -> list[dict]:
    """What they approved or sent back lately."""
    rows = db.execute(
        f"""{SELECT} WHERE travel_forms.id IN (
            SELECT form_id FROM travel_steps WHERE user_id = %s AND action IN ('Approved', 'Sent back') ORDER BY id DESC LIMIT 50
        ) AND travel_forms.status NOT IN ('manager') ORDER BY travel_forms.id DESC LIMIT 20""",
        (who.user.id,),
    ).fetchall()
    return brief(db, who, [row for row in rows if who.may_see(row)])


def detail(db: Connection, who: Viewer, id: int, names: dict[int, str], today: date) -> dict:
    form = find(db, who, id)
    # The history names employees as Payroll does, and others by their login.
    known = db.execute("SELECT user_id, name FROM pay_employees WHERE user_id IS NOT NULL").fetchall()
    names = names | {row["user_id"]: row["name"] for row in known}
    steps = db.execute("SELECT at, user_id, action, stage, note FROM travel_steps WHERE form_id = %s ORDER BY id", (id,)).fetchall()
    related = db.execute(f"{SELECT} WHERE trip_id = %s OR travel_forms.id = %s ORDER BY travel_forms.id", (id, form["trip_id"])).fetchall()
    return brief(db, who, [form])[0] | {
        "purpose": form["purpose"], "version": form["version"], "raw_status": form["status"], "manager": form["manager"],
        "can_edit": who.may_edit(form), "can_take_back": who.may_keep(form) and may_take_back(form),
        "can_decide": form["status"] in ("manager", "payable") and not who.why_not_decide(db, form),
        "can_undo": form["status"] == "approved" and who.access.may(Level.FULL, "payable"),
        "can_report": form["kind"] == "trip" and form["status"] == "approved" and who.may_keep(form),
        "expenses": expenses.of_form(db, id, today) if form["kind"] == "report" else [],
        "costs": costs.of_form(db, id) if form["kind"] == "trip" else [],
        "posted": posted(db, form),
        # With the total, so that the approvers of a report see what the trip was expected to cost.
        "related": brief(db, who, [row for row in related if who.may_see(row)]),
        "steps": [
            {"at": step["at"], "who": names.get(step["user_id"], "Someone who has left"), "action": step["action"], "stage": step["stage"], "note": step["note"]}
            for step in steps
        ],
    }  # fmt: skip
