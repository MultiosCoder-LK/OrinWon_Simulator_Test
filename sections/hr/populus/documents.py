"""Tax forms and other files on someone's record, kept encrypted and given back exactly as they were uploaded."""

import re
from datetime import date
from pathlib import PurePath

from psycopg import Connection

from orinwon.pages import InputError
from orinwon.vault import Vault
from sections.payroll.engine import people

LARGEST = 10_000_000
# What they are called, and whether they are tax forms, which employees can submit themselves.
KINDS = {
    "w4": ("Form W-4", True),
    "state_tax": ("State withholding form", True),
    "other_tax": ("Other tax form", True),
    "i9": ("Form I-9", False),
    "offer": ("Offer or contract", False),
    "credential": ("License or certificate", False),
    "review": ("Performance review", False),
    "other": ("Other document", False),
}
MEDIA = {
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "heic": "image/heic",
    "tif": "image/tiff",
    "tiff": "image/tiff",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "doc": "application/msword",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "txt": "text/plain",
}
FIELDS = "id, employee_id, kind, file_name, size, signed, shared, user_id, at"


def _ending(name: str) -> str:
    return PurePath(name).suffix.lower().lstrip(".")


def _file_name(typed: str) -> str:
    # Some browsers send a whole path. Control characters would break the download's header.
    name = re.sub(r"[\x00-\x1f\x7f]", "", re.split(r"[/\\]", typed)[-1]).strip()
    if _ending(name) not in MEDIA:
        raise InputError("Upload a PDF, a picture, or a Word, Excel or text file.")
    if len(name) > 200:
        raise InputError("Give the file a shorter name.")
    return name


def of_person(db: Connection, employee_id: int, names: dict[int, str], only_shared: bool = False) -> list[dict]:
    where = "AND shared" if only_shared else ""
    rows = db.execute(f"SELECT {FIELDS} FROM hr_documents WHERE employee_id = %s {where} ORDER BY at DESC, id DESC", (employee_id,))
    return [row | {"name": KINDS[row["kind"]][0], "is_tax": KINDS[row["kind"]][1], "who": names.get(row.pop("user_id"), "Someone who has left")} for row in rows]


def add(
    db: Connection, vault: Vault, user_id: int | None, employee_id: int, kind: str, file_name: str, content: bytes,
    signed: date | None, shared: bool, today: date,
) -> int:  # fmt: skip
    people.find_employee(db, employee_id)
    if kind not in KINDS:
        raise InputError("Choose what kind of document it is.")
    name = _file_name(file_name)
    if not content:
        raise InputError("That file is empty.")
    if signed and signed > today:
        raise InputError("The day it was signed can't be later than today.")
    id = db.execute(
        """
        INSERT INTO hr_documents (employee_id, kind, file_name, size, content, signed, shared, user_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id
        """,
        (employee_id, kind, name, len(content), vault.encrypt_file(content), signed, shared, user_id),
    ).fetchone()["id"]
    people.note(db, user_id, employee_id, "document", today, [[KINDS[kind][0], "", name]], "Uploaded")
    return id


def _find(db: Connection, employee_id: int, id: int, only_shared: bool = False) -> dict:
    where = "AND shared" if only_shared else ""
    row = db.execute(
        f"SELECT {FIELDS}, content FROM hr_documents WHERE employee_id = %s AND id = %s {where}", (employee_id, id)
    ).fetchone()
    if not row:
        raise InputError("That document doesn't exist any more. Reload the page.")
    return row


def open_file(
    db: Connection, vault: Vault, user_id: int, employee_id: int, id: int, today: date, only_shared: bool = False
) -> tuple[str, str, bytes]:  # fmt: skip
    """The file's name, its type and its content. Who downloaded it goes into the history."""
    row = _find(db, employee_id, id, only_shared)
    people.note(db, user_id, employee_id, "opened", today, [[KINDS[row["kind"]][0], "", row["file_name"]]], "Downloaded")
    return row["file_name"], MEDIA[_ending(row["file_name"])], vault.decrypt_file(row["content"])


def delete(db: Connection, user_id: int, employee_id: int, id: int, reason: str, today: date) -> None:
    if not reason.strip():
        raise InputError("Enter why the document is deleted.")
    row = _find(db, employee_id, id)
    db.execute("DELETE FROM hr_documents WHERE id = %s", (id,))
    people.note(db, user_id, employee_id, "document", today, [[KINDS[row["kind"]][0], row["file_name"], ""]], f"Deleted: {reason}")
