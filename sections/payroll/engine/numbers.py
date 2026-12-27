"""Social Security numbers: masked everywhere, unless an admin asks for the full ones.

The database has only the last four digits and the full number encrypted. The key is in .env.
Never put a full number in a message, an address or a stored form.
"""

import re

from psycopg import Connection

from orinwon.pages import InputError
from orinwon.vault import Vault


def masked(last4: str) -> str:
    return f"XXX-XX-{last4}" if last4 else ""


def read(typed: str) -> str:
    """Nine digits, or only the last four."""
    typed = typed.strip()
    if re.fullmatch(r"[0-9]{4}", typed):
        return typed
    if not re.fullmatch(r"[0-9]{3}([- ]?)[0-9]{2}\1[0-9]{4}", typed):
        raise InputError("Enter the Social Security number as 123-45-6789, or only its last four digits.")
    digits = re.sub("[^0-9]", "", typed)
    # Numbers that are never given out. Those that start with 9 are taxpayer numbers, which a W-2 can't have.
    if digits[:3] in ("000", "666") or digits[0] == "9" or digits[3:5] == "00" or digits[5:] == "0000":
        raise InputError("That isn't a valid Social Security number. Check it against the card.")
    return digits


def save(db: Connection, vault: Vault, employee_id: int, typed: str) -> None:
    """Nothing typed keeps what is there. Only four digits take the place of a full number too."""
    if not typed.strip():
        return
    digits = read(typed)
    db.execute(
        "UPDATE pay_employees SET ssn_last4 = %s, ssn_encrypted = %s WHERE id = %s",
        (digits[-4:], vault.encrypt(digits) if len(digits) == 9 else None, employee_id),
    )


def full(db: Connection, vault: Vault, employee_ids: list[int]) -> dict[int, str]:
    """The full numbers of those that have one on file."""
    rows = db.execute(
        "SELECT id, ssn_encrypted FROM pay_employees WHERE id = ANY(%s) AND ssn_encrypted IS NOT NULL", (employee_ids,)
    )
    found = {row["id"]: vault.decrypt(row["ssn_encrypted"]) for row in rows}
    return {id: f"{digits[:3]}-{digits[3:5]}-{digits[5:]}" for id, digits in found.items()}


def without_full(db: Connection, employee_ids: list[int]) -> list[str]:
    """The names of those whose full number is missing."""
    rows = db.execute(
        "SELECT name FROM pay_employees WHERE id = ANY(%s) AND ssn_encrypted IS NULL ORDER BY name", (employee_ids,)
    )
    return [row["name"] for row in rows]
