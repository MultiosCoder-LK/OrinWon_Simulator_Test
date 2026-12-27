"""The connection to PostgreSQL. SQL is written out where it is used."""

from pathlib import Path

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

CHANGES = Path(__file__).resolve().parents[1] / "database"


def connect(address: str) -> ConnectionPool:
    pool = ConnectionPool(address, min_size=1, max_size=10, open=False, kwargs={"row_factory": dict_row})
    pool.open(wait=True, timeout=10)
    _apply_changes(pool)
    return pool


def _apply_changes(pool: ConnectionPool) -> None:
    """Run each numbered .sql file in the database folder once, in order."""
    with pool.connection() as db:
        db.execute("CREATE TABLE IF NOT EXISTS applied_changes (name text PRIMARY KEY, at timestamptz DEFAULT now())")
        done = {row["name"] for row in db.execute("SELECT name FROM applied_changes")}
        for path in sorted(CHANGES.glob("*.sql")):
            if path.name not in done:
                db.execute(path.read_text("utf-8"))
                db.execute("INSERT INTO applied_changes (name) VALUES (%s)", (path.name,))
