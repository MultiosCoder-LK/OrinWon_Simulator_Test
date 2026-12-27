"""Stands in for psycopg_pool. There is one connection, because PGlite has room for one."""

from collections.abc import Iterator
from contextlib import contextmanager

from psycopg import Connection


class ConnectionPool:
    def __init__(self, *_: object, **__: object) -> None:
        self._connection = Connection()

    def open(self, **_: object) -> None:
        pass

    @contextmanager
    def connection(self) -> Iterator[Connection]:
        """Saves at the end, or undoes everything after an error. Requests run one at a time, and a
        connection asked for inside another becomes part of it."""
        with self._connection.transaction():
            yield self._connection

    def __enter__(self) -> "ConnectionPool":
        return self

    def __exit__(self, *_: object) -> None:
        pass
