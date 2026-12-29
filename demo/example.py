"""Fills a visitor's copy with the sample company, dated around today, and gives two of its people a login."""

import json
from datetime import date
from typing import Any

from sample.build import build
from sections.payroll.engine.federal import YEARS

from . import trips

# What the demo's employee can open. An admin can change it under User groups.
EMPLOYEES = {"payroll": "own", "travel": "own", "hr": "own"}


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
        group = db.execute(
            "INSERT INTO user_groups (name, summary, access) VALUES (%s, %s, %s) RETURNING id",
            ("Employees", "See and enter what is their own: time, pay, leave, trips and expenses.", json.dumps(EMPLOYEES)),
        ).fetchone()["id"]
        employee = demo.accounts.find_id(people["employee"][0])
        db.execute("INSERT INTO user_group_members (group_id, user_id) VALUES (%s, %s)", (group, employee))
        admin = demo.accounts.find_id(people["admin"][0])
        trips.add(db, demo.vault, next(user for user in demo.accounts.everyone() if user.id == admin), today)
