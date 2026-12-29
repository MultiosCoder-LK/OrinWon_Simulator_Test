"""Single expenses with their receipts, and what the approvers should know about each."""

from datetime import date, timedelta
from decimal import Decimal

from psycopg import Connection

from orinwon.pages import InputError, money
from sections.accounting.ledger.books import cents

from . import files

LARGEST = Decimal(1_000_000)

SELECT = f"""
    SELECT travel_expenses.*, travel_categories.name AS category, travel_categories.kind AS category_kind, account_id, most,
        {files.listed("expense")} AS receipts,
        EXISTS (
            SELECT FROM travel_expenses AS other
            WHERE other.employee_id = travel_expenses.employee_id AND other.id <> travel_expenses.id AND other.day = travel_expenses.day
              AND other.amount = travel_expenses.amount AND lower(other.merchant) = lower(travel_expenses.merchant)
        ) AS twice
    FROM travel_expenses JOIN travel_categories ON travel_categories.id = category_id
"""


def _shown(row: dict, settings: dict, today: date) -> dict:
    """With what stops it from being submitted, and what the approvers should look at."""
    stops, warnings = [], []
    if row["category_kind"] != "mileage" and not row["receipts"] and row["amount"] >= settings["receipt_from"]:
        if row["note"]:
            warnings.append("No receipt")
        else:
            stops.append(f"Add a receipt, because it is {money(settings['receipt_from'])} or more, or say in the note why there is none.")
    if row["most"] and row["amount"] > row["most"]:
        warnings.append(f"More than the usual {money(row['most'])}")
    if row["twice"]:
        warnings.append("Another expense has the same day, amount and merchant")
    if row["day"] < today - timedelta(days=settings["late_days"]):
        warnings.append(f"More than {settings['late_days']} days old")
    return row | {"stops": stops, "warnings": warnings}


def _settings(db: Connection) -> dict:
    return db.execute("SELECT * FROM travel_settings").fetchone()


def of_form(db: Connection, form_id: int, today: date) -> list[dict]:
    settings = _settings(db)
    rows = db.execute(f"{SELECT} WHERE form_id = %s ORDER BY day, travel_expenses.id", (form_id,)).fetchall()
    return [_shown(row, settings, today) for row in rows]


def waiting(db: Connection, employee_id: int | None, today: date) -> list[dict]:
    """The ones that aren't on a report yet."""
    settings = _settings(db)
    rows = db.execute(f"{SELECT} WHERE form_id IS NULL AND employee_id = %s ORDER BY day, travel_expenses.id", (employee_id,)).fetchall()
    return [_shown(row, settings, today) for row in rows]


def find(db: Connection, id: int) -> dict:
    row = db.execute(f"{SELECT} WHERE travel_expenses.id = %s", (id,)).fetchone()
    if not row:
        raise InputError("That expense doesn't exist, or you don't have access to it.")
    return row


def mile_rate(db: Connection, day: date) -> Decimal:
    row = db.execute("SELECT rate FROM travel_mileage WHERE starts <= %s ORDER BY starts DESC LIMIT 1", (day,)).fetchone()
    if not row:
        raise InputError(f"There is no mileage rate for {day:%B %-d, %Y}. An admin can add one in Setup.")
    return row["rate"]


def save(
    db: Connection, id: int | None, employee_id: int, form_id: int | None, today: date, *, category: int, day: date, merchant: str,
    city: str, note: str, amount: Decimal, currency: str, exchange: Decimal, miles: Decimal, paid_by: str,
) -> int:  # fmt: skip
    before = find(db, id) if id else None
    kind = db.execute("SELECT * FROM travel_categories WHERE id = %s", (category,)).fetchone()
    if not kind or not (kind["active"] or (before and before["category_id"] == category)):
        raise InputError("Choose what kind of expense it is.")
    if day > today:
        raise InputError("The day can't be later than today.")
    if day.year < 2000:
        raise InputError("Check the year of the day.")
    currency = currency.strip().upper() or "USD"
    foreign = rate = None
    if kind["kind"] == "mileage":
        if not 0 < miles <= 20_000:
            raise InputError("Enter how many miles you drove.")
        if paid_by != "employee":
            raise InputError("Miles in your own car are always paid back to you.")
        amount, currency = cents(miles * mile_rate(db, day)), "USD"
    else:
        miles = None
        if amount <= 0:
            raise InputError("Enter what it cost.")
        if currency != "USD":
            if len(currency) != 3 or not (currency.isascii() and currency.isalpha()):
                raise InputError("Enter the currency as three letters, such as EUR.")
            if exchange <= 0:
                raise InputError(f"Enter how many dollars one {currency} was.")
            foreign, rate = amount, exchange
            amount = cents(amount * exchange)
        if not merchant.strip():
            raise InputError("Enter who was paid, such as the restaurant or taxi company.")
    if not 0 < amount <= LARGEST:
        raise InputError("Check the amount.")
    values = {
        "category_id": category, "day": day, "merchant": " ".join(merchant.split()), "city": " ".join(city.split()), "note": note.strip(),
        "amount": amount, "currency": currency, "foreign_amount": foreign, "exchange": rate, "miles": miles, "paid_by": paid_by,
        "form_id": form_id,
    }  # fmt: skip
    if before:
        sets = ", ".join(f"{name} = %({name})s" for name in values)
        db.execute(f"UPDATE travel_expenses SET {sets} WHERE id = %(id)s", values | {"id": id})
        return id
    values["employee_id"] = employee_id
    names = ", ".join(values)
    marks = ", ".join(f"%({name})s" for name in values)
    return db.execute(f"INSERT INTO travel_expenses ({names}) VALUES ({marks}) RETURNING id", values).fetchone()["id"]
