"""The sample data can be made on any day. In a file of its own, because the tests of a file share a database."""

from datetime import date

import pytest

from orinwon.database import connect
from orinwon.vault import Vault
from sample.build import build


@pytest.mark.parametrize("today", [date(2027, 1, 3), date(2027, 2, 10), date(2026, 5, 1), date(2027, 12, 31)])
def test_it_can_be_made_on_other_days(today):
    with connect("") as pool, pool.connection() as db, db.transaction(force_rollback=True):
        build(db, Vault("s" * 40), None, today)
        assert db.execute("SELECT count(*) AS n FROM pay_runs WHERE status = 'final'").fetchone()["n"] > 6
