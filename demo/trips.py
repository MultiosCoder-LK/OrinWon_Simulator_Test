"""Made-up trips and expense reports for the sample company, at every stage of approval."""

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from orinwon.access import Access
from sections.travel import section
from sections.travel.expense import costs, expenses, files, forms


def paper(text: str) -> bytes:
    """A small PDF with one line, to stand in for a receipt or a quote."""
    content = f"BT /F 16 Tf 40 100 Td ({text}) Tj ET"
    parts = [
        "<</Type/Catalog/Pages 2 0 R>>",
        "<</Type/Pages/Kids[3 0 R]/Count 1>>",
        "<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 200]/Contents 4 0 R"
        "/Resources<</Font<</F<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>>>>>>>",
        f"<</Length {len(content)}>>stream\n{content}\nendstream",
    ]
    made, starts = "%PDF-1.4\n", []
    for number, part in enumerate(parts, 1):
        starts.append(len(made))
        made += f"{number} 0 obj{part}endobj\n"
    table = "".join(f"{start:010} 00000 n \n" for start in starts)
    made += f"xref\n0 5\n0000000000 65535 f \n{table}trailer<</Size 5/Root 1 0 R>>\nstartxref\n{len(made)}\n%%EOF"
    return made.encode()


class Trips:
    def __init__(self, db: Any, vault: Any, admin: Any, today: date) -> None:
        self.db, self.vault, self.admin, self.today = db, vault, admin, today
        self.who = forms.Viewer(admin, Access(is_admin=True).page("travel", section.pages["travel-expense"]), None)
        self.kinds = {row["name"]: row["id"] for row in db.execute("SELECT id, name FROM travel_categories")}
        self.people = {row["name"]: row["id"] for row in db.execute("SELECT id, name FROM pay_employees")}

    def form(self, kind: str, person: str, title: str, purpose: str, first: int, last: int) -> int:
        """`first` and `last` count days from today."""
        days = (self.today + timedelta(days=first), self.today + timedelta(days=last))
        return forms.save(self.db, self.who, None, kind, title, purpose, *days, self.people[person])

    def spend(self, person: str, report: int | None, kind: str, days: int, merchant: str, amount: str, **more: Any) -> None:
        typed = {"city": "", "note": "", "currency": "USD", "exchange": Decimal(0), "miles": Decimal(0), "paid_by": "employee"} | more
        receipt = typed.pop("receipt", True)
        id = expenses.save(
            self.db, None, self.people[person], report, self.today, category=self.kinds[kind],
            day=self.today - timedelta(days=days), merchant=merchant, amount=Decimal(amount), **typed,
        )  # fmt: skip
        if receipt:
            files.add(self.db, self.vault, "expense", id, "receipt.pdf", paper("Made-up receipt"))

    def cost(self, trip: int, kind: str, vendor: str, amount: str, note: str = "", quote: str = "") -> None:
        id = costs.save(self.db, None, trip, category=self.kinds[kind], vendor=vendor, note=note, amount=Decimal(amount))
        if quote:
            files.add(self.db, self.vault, "cost", id, quote, paper("Made-up quote"))

    def submit(self, id: int, approvals: int = 0) -> None:
        forms.submit(self.db, self.who, id, self.today)
        for _ in range(approvals):
            forms.decide(self.db, self.who, id, forms.find(self.db, self.who, id)["version"], True, "", self.today)


def add(db: Any, vault: Any, admin: Any, today: date) -> None:
    made = Trips(db, vault, admin, today)

    joe = made.form("report", "Joe Kowalski", "Supplier visit in Richmond", "Look at the new packaging line with the supplier", -26, -25)
    made.spend("Joe Kowalski", joe, "Mileage in your own car", 26, "Office to Richmond and back", "0", miles=Decimal(212), receipt=False)
    made.spend("Joe Kowalski", joe, "Hotel", 26, "Sample Inn", "148.60", city="Richmond")
    made.spend("Joe Kowalski", joe, "Meals", 25, "Corner Cafe", "23.15", city="Richmond", receipt=False)
    made.submit(joe, approvals=2)

    priya = made.form("report", "Priya Raman", "Accounting conference", "Yearly training that the license needs", -14, -12)
    made.spend("Priya Raman", priya, "Conference fees", 14, "Example Institute", "425", paid_by="card")
    made.spend("Priya Raman", priya, "Train and bus", 14, "Sample Rail", "88", city="Philadelphia")
    made.submit(priya, approvals=1)

    luis = made.form("report", "Luis Ortega", "Customer meeting in Boston", "Go over the spring order with the customer", -9, -8)
    guests = "Dinner with two people of the customer, about the spring order"
    made.spend("Luis Ortega", luis, "Meals with clients", 9, "Testway Restaurant", "186.20", city="Boston", note=guests)
    made.spend("Luis Ortega", luis, "Taxi and ride share", 8, "Example Cabs", "34", city="Boston", receipt=False)
    made.submit(luis)

    # What Owen, the demo's employee, finds: a trip that waits for approval, and an expense for the next report.
    owen = made.form("trip", "Owen Murphy", "Software training in Atlanta", "Learn the new reporting tools", 24, 26)
    made.cost(owen, "Airfare", "Placeholder Air", "286", "Nonstop, one carry-on bag", "flight-quote.pdf")
    made.cost(owen, "Hotel", "Example Suites, 2 nights", "318", quote="hotel-quote.pdf")
    made.submit(owen)
    made.spend("Owen Murphy", None, "Office supplies", 3, "Desk and Paper Example Co.", "27.80")

    marcus = made.form("trip", "Marcus Bell", "Plant tour in Denver", "See how the partner plant is run", 28, 30)
    made.cost(marcus, "Airfare", "Testway Airlines", "425.20", "Out in the morning, back in the evening", "flight-quote.pdf")
    made.cost(marcus, "Hotel", "Sample Inn Denver, 2 nights", "264", quote="hotel-quote.pdf")
    made.cost(marcus, "Meals", "", "150", "About $50 a day")
    made.submit(marcus, approvals=2)

    rachel = made.form("trip", "Rachel Kim", "Trade show in Chicago", "Show the new products at our booth", 41, 44)
    made.cost(rachel, "Airfare", "Placeholder Air", "379", "Nonstop, one checked bag", "flight-quote.pdf")
    made.cost(rachel, "Hotel", "Practice Plaza, 3 nights", "565", quote="hotel-quote.pdf")
    made.submit(rachel)
