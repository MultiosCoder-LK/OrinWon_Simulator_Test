"""Fills a visitor's copy with the sample company, dated around today, and gives two of its people a login."""

from datetime import date
from typing import Any

from sample.build import build
from sections.payroll.engine.federal import YEARS


def add(demo: Any, people: dict[str, tuple[str, str]]) -> None:
    for who, (email, username) in people.items():
        demo.accounts.register(email)
        id = demo.accounts.find_id(email)
        demo.accounts.set_admin(id, who == "admin")
        user = next(user for user in demo.accounts.everyone() if user.id == id)
        demo.accounts.set_username(user, username)
    # Nobody can be paid after the newest tax tables, so the company stops there.
    today = min(date.today(), date(max(YEARS), 12, 31))
    with demo.pool.connection() as db:
        build(db, demo.vault, demo.accounts.find_id(people["admin"][0]), today)
        for email, _ in people.values():
            db.execute("UPDATE pay_employees SET user_id = %s WHERE email = %s", (demo.accounts.find_id(email), email))
