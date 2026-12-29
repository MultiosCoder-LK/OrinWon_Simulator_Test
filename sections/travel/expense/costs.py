"""What a trip is expected to cost, as the employee enters it, with the quotes behind it."""

from decimal import Decimal

from psycopg import Connection

from orinwon.pages import InputError, money

from . import files
from .expenses import LARGEST

SELECT = f"""
    SELECT travel_costs.*, travel_categories.name AS category, most, {files.listed("cost")} AS quotes
    FROM travel_costs JOIN travel_categories ON travel_categories.id = category_id
"""


def of_form(db: Connection, form_id: int) -> list[dict]:
    """With what stops each from being submitted, and what the approvers should look at."""
    quote_from = db.execute("SELECT quote_from FROM travel_settings").fetchone()["quote_from"]
    found = []
    for row in db.execute(f"{SELECT} WHERE form_id = %s ORDER BY travel_costs.id", (form_id,)).fetchall():
        stops, warnings = [], []
        if not row["quotes"] and row["amount"] >= quote_from:
            if row["note"]:
                warnings.append("No quote")
            else:
                stops.append(f"Upload a quote, because it is {money(quote_from)} or more, or say in the note why there is none.")
        if row["most"] and row["amount"] > row["most"]:
            warnings.append(f"More than the usual {money(row['most'])}")
        found.append(row | {"stops": stops, "warnings": warnings})
    return found


def find(db: Connection, id: int) -> dict:
    row = db.execute(f"{SELECT} WHERE travel_costs.id = %s", (id,)).fetchone()
    if not row:
        raise InputError("That cost doesn't exist, or you don't have access to it.")
    return row


def save(db: Connection, id: int | None, form_id: int, *, category: int, vendor: str, note: str, amount: Decimal) -> int:
    kind = db.execute("SELECT active FROM travel_categories WHERE id = %s", (category,)).fetchone()
    if not kind or not (kind["active"] or (id and find(db, id)["category_id"] == category)):
        raise InputError("Choose what kind of cost it is.")
    if amount <= 0:
        raise InputError("Enter what it costs.")
    if amount > LARGEST:
        raise InputError("Check the amount.")
    values = (category, " ".join(vendor.split()), note.strip(), amount)
    if id:
        db.execute("UPDATE travel_costs SET category_id = %s, vendor = %s, note = %s, amount = %s WHERE id = %s", (*values, id))
        return id
    return db.execute(
        "INSERT INTO travel_costs (category_id, vendor, note, amount, form_id) VALUES (%s, %s, %s, %s, %s) RETURNING id", (*values, form_id)
    ).fetchone()["id"]
