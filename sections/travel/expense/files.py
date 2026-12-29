"""Receipts of expenses and quotes of trips. Both are stored encrypted."""

from typing import Literal

from psycopg import Connection

from orinwon.pages import InputError
from orinwon.vault import Vault

MOST = 10
Owner = Literal["expense", "cost"]


def listed(owner: Owner) -> str:
    """SQL for the files of a row, without their content."""
    return f"""
        (SELECT coalesce(json_agg(json_build_object('id', id, 'file_name', file_name, 'size', size) ORDER BY id), '[]')
         FROM travel_files WHERE {owner}_id = travel_{owner}s.id)
    """


def add(db: Connection, vault: Vault, owner: Owner, id: int, name: str, content: bytes) -> int:
    if not content:
        raise InputError("That file is empty.")
    if db.execute(f"SELECT count(*) AS found FROM travel_files WHERE {owner}_id = %s", (id,)).fetchone()["found"] >= MOST:
        raise InputError(f"This already has {MOST} files. Remove one first.")
    return db.execute(
        f"INSERT INTO travel_files ({owner}_id, file_name, size, content) VALUES (%s, %s, %s, %s) RETURNING id",
        (id, name, len(content), vault.encrypt_file(content)),
    ).fetchone()["id"]


def find(db: Connection, id: int) -> dict:
    row = db.execute("SELECT * FROM travel_files WHERE id = %s", (id,)).fetchone()
    if not row:
        raise missing()
    return row


def missing() -> InputError:
    return InputError("That file doesn't exist, or you don't have access to it.")
