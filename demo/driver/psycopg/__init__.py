"""Stands in for psycopg in the browser, where the real one can't run.

It has only what OrinWon uses, with the same behavior: how values become SQL types, nested
transactions, and errors by their SQL code. The database is PGlite, which is PostgreSQL itself,
in the same thread. `pglite_bridge` is given by web/src/demo/worker.ts.
"""

import re
import struct
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from typing import Any

from pglite_bridge import send as _send
from pyodide.ffi import to_js

from . import errors, sql
from .convert import dump, load
from .errors import Error, IntegrityError
from .rows import dict_row, tuple_row

__all__ = ["Connection", "Cursor", "Error", "IntegrityError"]

_PLACE = re.compile(r"%(?:%|s|\((\w+)\)s)")


def _message(kind: bytes, body: bytes) -> bytes:
    return kind + struct.pack("!i", len(body) + 4) + body


def _numbered(query: str, values: Any) -> tuple[str, list]:
    """Turn %s and %(name)s into $1, $2 and so on."""
    given: list = []
    names: dict[str, int] = {}

    def replace(match: re.Match) -> str:
        if match.group() == "%%":
            return "%"
        name = match.group(1)
        if name is None:
            given.append(values[len(given)])
            return f"${len(given)}"
        if name not in names:
            given.append(values[name])
            names[name] = len(given)
        return f"${names[name]}"

    query = _PLACE.sub(replace, query)
    # Values with names can be left over, as with the real one.
    if not isinstance(values, Mapping) and len(given) != len(values):
        raise errors.ProgrammingError(f"The query has {len(given)} placeholders but {len(values)} values were passed.")
    return query, given


def _bound(query: str, values: Any) -> bytes:
    """One statement with its values, as the messages that run it."""
    text, given = _numbered(query, values)
    dumped = [dump(value) for value in given]
    types = b"".join(struct.pack("!I", oid) for oid, _ in dumped)
    parts = b"".join(b"\xff\xff\xff\xff" if data is None else struct.pack("!i", len(data)) + data for _, data in dumped)
    count = struct.pack("!H", len(dumped))
    return (
        _message(b"P", b"\0" + text.encode() + b"\0" + count + types)
        + _message(b"B", b"\0\0" + b"\0\0" + count + parts + b"\0\0")
        + _message(b"D", b"P\0")
        + _message(b"E", b"\0" + b"\0\0\0\0")
        + _message(b"S", b"")
    )


class _Answer:
    def __init__(self) -> None:
        self.columns: list[tuple[str, int]] = []
        self.rows: list[tuple] = []
        self.count = -1


def _run(messages: bytes) -> _Answer:
    """Send messages and read the answer. Of several statements, the last one counts."""
    data = _send(to_js(messages)).to_bytes()
    answer, failed, at = _Answer(), None, 0
    while at < len(data):
        kind = data[at : at + 1]
        (length,) = struct.unpack_from("!i", data, at + 1)
        body = data[at + 5 : at + 1 + length]
        at += 1 + length
        if kind == b"T":
            answer = _Answer()
            answer.columns = _columns(body)
        elif kind == b"D":
            answer.rows.append(_row(answer.columns, body))
        elif kind == b"C":
            last = body[:-1].decode().split(" ")[-1]
            answer.count = int(last) if last.isdigit() else -1
        elif kind == b"E" and failed is None:
            failed = {part[:1].decode(): part[1:].decode() for part in body.split(b"\0") if part}
    if failed is not None:
        raise errors.lookup(failed.get("C", ""))(failed.get("M", ""), failed)
    return answer


def _columns(body: bytes) -> list[tuple[str, int]]:
    (count,) = struct.unpack_from("!H", body)
    at, found = 2, []
    for _ in range(count):
        end = body.index(b"\0", at)
        _, _, oid = struct.unpack_from("!IHI", body, end + 1)
        found.append((body[at:end].decode(), oid))
        at = end + 19
    return found


def _row(columns: list[tuple[str, int]], body: bytes) -> tuple:
    at, row = 2, []
    for _, oid in columns:
        (length,) = struct.unpack_from("!i", body, at)
        at += 4
        if length < 0:
            row.append(None)
        else:
            row.append(load(oid, body[at : at + length].decode()))
            at += length
    return tuple(row)


class Cursor:
    """Rows are dictionaries, as OrinWon asks of the real one with dict_row, unless it asks for tuples."""

    def __init__(self, row_factory: Any = dict_row) -> None:
        self._as_tuples = row_factory is tuple_row
        self._rows: Iterator = iter(())
        self.rowcount = -1

    def execute(self, query: str | sql.Composable, values: Any = None) -> "Cursor":
        if isinstance(query, sql.Composable):
            query = query.as_string()
        messages = _message(b"Q", query.encode() + b"\0") if values is None else _bound(query, values)
        answer = _run(messages)
        names = [name for name, _ in answer.columns]
        self._rows = iter(answer.rows) if self._as_tuples else (dict(zip(names, row, strict=True)) for row in answer.rows)
        self.rowcount = answer.count
        return self

    def executemany(self, query: str, many: Iterable) -> None:
        self.rowcount = 0
        for values in many:
            self.rowcount += max(_run(_bound(query, values)).count, 0)

    def fetchone(self) -> Any:
        return next(self._rows, None)

    def fetchall(self) -> list:
        return list(self._rows)

    def __iter__(self) -> Iterator:
        return self._rows

    def __enter__(self) -> "Cursor":
        return self

    def __exit__(self, *_: object) -> None:
        pass


class Connection:
    def __init__(self) -> None:
        self._depth = 0

    def cursor(self, row_factory: Any = dict_row) -> Cursor:
        return Cursor(row_factory)

    def execute(self, query: str, values: Any = None) -> Cursor:
        if self._depth > 1 and isinstance(query, str) and query.startswith("SET TRANSACTION"):
            # On the real website this is a connection of its own. Here it is part of another one's transaction,
            # which can't change anymore, and nothing else can write in the meantime anyway.
            return Cursor()
        return Cursor().execute(query, values)

    @contextmanager
    def transaction(self, force_rollback: bool = False) -> Iterator[None]:
        """The outermost one is a transaction, and those inside it are savepoints."""
        name = f"level_{self._depth}"
        self.execute(f"SAVEPOINT {name}" if self._depth else "BEGIN")
        undo = f"ROLLBACK TO {name}; RELEASE {name}" if self._depth else "ROLLBACK"
        keep = f"RELEASE {name}" if self._depth else "COMMIT"
        self._depth += 1
        try:
            yield
        except BaseException:
            self._depth -= 1
            self.execute(undo)
            raise
        self._depth -= 1
        self.execute(undo if force_rollback else keep)
