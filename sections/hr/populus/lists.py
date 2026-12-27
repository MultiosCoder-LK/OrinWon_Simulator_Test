"""What admins set up once and choose for people: work locations, pay grades, union and SCA agreements."""

from psycopg import Connection
from psycopg.errors import ForeignKeyViolation, UniqueViolation

from orinwon.pages import InputError
from sections.payroll.engine.people import STATES

# The table, its fields, how it is sorted, what one is called and the column of hr_people that has it.
LISTS = {
    "locations": ("hr_locations", ("name", "address", "state", "active"), "name", "location", ("location_id",)),
    "grades": ("hr_grades", ("code", "name", "least", "most", "active"), "least, code", "pay grade", ("grade_id",)),
    "agreements": ("hr_agreements", ("kind", "name", "number", "ends", "welfare", "active"), "kind DESC, name", "agreement", ("union_id", "sca_id")),
}  # fmt: skip


def load(db: Connection, which: str) -> dict[int, dict]:
    """Everything in a list by id, each with how many people have it now."""
    table, _, order, _, columns = LISTS[which]
    used = " OR ".join(f"{column} = {table}.id" for column in columns)
    rows = db.execute(
        f"""
        SELECT *, (SELECT count(*) FROM hr_people JOIN pay_employees ON pay_employees.id = employee_id
                   WHERE ({used}) AND (ended IS NULL OR ended >= current_date)) AS people
        FROM {table} ORDER BY {order}
        """
    )
    return {row["id"]: row for row in rows}


def save(db: Connection, which: str, id: int | None, details: dict) -> int:
    table, fields, _, what, columns = LISTS[which]
    before = load(db, which).get(id) if id else None
    if id and not before:
        raise InputError(f"That {what} doesn't exist any more. Reload the page.")
    details = {key: " ".join(value.split()) if isinstance(value, str) and key != "address" else value for key, value in details.items()}
    name = details["code"] if which == "grades" else details["name"]
    if not name:
        raise InputError("Enter a code, such as G5." if which == "grades" else "Enter a name.")
    if details.get("state") and details["state"] not in STATES:
        raise InputError("Choose a state.")
    if which == "grades" and not 0 < details["least"] <= details["most"]:
        raise InputError("Enter the lowest and the highest pay for a year of full-time work.")
    if which == "agreements" and details["kind"] != "sca":
        details["welfare"] = None
    if before and which == "locations" and before["state"] != details["state"] and _is_used(db, columns, id):
        raise InputError("People work here, and the state decides their taxes. Add a new location and move them to it instead.")
    if before and which == "agreements" and before["kind"] != details["kind"] and _is_used(db, columns, id):
        raise InputError("People have this agreement, so its kind can't change. Add another one instead.")
    try:
        with db.transaction():
            if id:
                sets = ", ".join(f"{field} = %({field})s" for field in fields)
                db.execute(f"UPDATE {table} SET {sets} WHERE id = %(id)s", details | {"id": id})
                return id
            return db.execute(
                f"INSERT INTO {table} ({', '.join(fields)}) VALUES ({', '.join(f'%({field})s' for field in fields)}) RETURNING id", details
            ).fetchone()["id"]
    except UniqueViolation:
        raise InputError(f"There's already a {what} named {name}.") from None


def _is_used(db: Connection, columns: tuple[str, ...], id: int) -> bool:
    where = " OR ".join(f"{column} = %(id)s" for column in columns)
    return db.execute(f"SELECT 1 FROM hr_people WHERE {where} LIMIT 1", {"id": id}).fetchone() is not None


def delete(db: Connection, which: str, id: int) -> None:
    table, _, _, what, _ = LISTS[which]
    try:
        with db.transaction():
            db.execute(f"DELETE FROM {table} WHERE id = %s", (id,))
    except ForeignKeyViolation:
        raise InputError(f"People or pay types have this {what} on their record. Make it inactive instead.") from None
