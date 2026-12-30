"""Who may open what. Admins make groups, and each group says what its people can do.

A place is a section ("accounting"), an application in it ("accounting/accounting-system"), or a tab of
that application ("accounting/accounting-system/bills"). What a group doesn't say about a tab follows its
application, and then its section. Someone in more than one group gets the most that any of them allows,
and someone in no group can't open anything.
"""

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import IntEnum

from fastapi import HTTPException, Request
from psycopg import Connection
from psycopg.errors import ForeignKeyViolation, UniqueViolation
from psycopg_pool import ConnectionPool

from .accounts import User
from .pages import InputError, Page, Section


class Level(IntEnum):
    NONE = 0
    # Only what is about yourself, such as your own timecard and pay.
    OWN = 1
    READ = 2
    FULL = 3


NAMES = {level.name.lower(): level for level in Level}


@dataclass(frozen=True)
class Access:
    """What one person can do: the access of each group they are in, or everything for an admin."""

    is_admin: bool = False
    groups: tuple[Mapping[str, str], ...] = ()
    # The numbers of those groups.
    ids: frozenset[int] = frozenset()

    def level(self, place: str) -> Level:
        if self.is_admin:
            return Level.FULL
        return max((_granted(group, place) for group in self.groups), default=Level.NONE)

    def page(self, section: str, page: Page) -> "PageAccess":
        return PageAccess(self, f"{section}/{page.slug}", page)


def _granted(group: Mapping[str, str], place: str) -> Level:
    while place:
        if place in group:
            return NAMES.get(group[place], Level.NONE)
        place = place.rpartition("/")[0]
    return Level.NONE


@dataclass(frozen=True)
class PageAccess:
    """What one person can do in one application. Tabs are named as in the application's `areas`."""

    all: Access
    place: str
    page: Page

    def level(self, area: str = "") -> Level:
        """An area with a slash is one of another application."""
        return self.all.level(area if "/" in area else f"{self.place}/{area}" if area else self.place)

    def best(self) -> Level:
        """The most that they can do anywhere in it."""
        return max([self.level(), *map(self.level, self.page.areas)]) if self.page.areas else self.level()

    def may(self, level: Level, *areas: str) -> bool:
        """Whether they can do this in any of these tabs. Without a tab, anywhere in the application."""
        return (max(map(self.level, areas)) if areas else self.best()) >= level

    def need(self, level: Level, *areas: str) -> None:
        if not self.may(level, *areas):
            names = {area.rpartition("/")[2] for area in areas}
            names = [self.page.areas[name].name if name in self.page.areas else name for name in sorted(names)]
            what = f" {names[0]}" if len(names) == 1 else " this"
            if level == Level.FULL and self.may(Level.READ, *areas):
                raise HTTPException(403, f"You can see{what} but not change anything there. An admin can give you full access.")
            raise HTTPException(403, f"You don't have access to{what}. An admin can give it to you.")

    def check(self, method: str, path: str) -> None:
        """Whether they may call this address of the application."""
        for rule in self.page.rules:
            if rule.method in ("*", method) and re.fullmatch(rule.path, path):
                return self.need(rule.level, *rule.areas)
        # An address that nobody wrote a rule for is for admins, so that forgetting one opens nothing.
        if not self.all.is_admin:
            raise HTTPException(403, "Only admins can do this.")


def access_here(request: Request) -> PageAccess:
    """For the routes of an application that decide something themselves."""
    return request.state.access


def outline(sections: Mapping[str, Section]) -> list[dict]:
    """Everything that a group can say something about, for the admin page."""
    return [
        {
            "place": slug,
            "name": section.name,
            "own": bool(section.pages) and all(page.own for page in section.pages.values()),
            "pages": [
                {
                    "place": f"{slug}/{page.slug}",
                    "name": page.name,
                    "own": page.own,
                    "areas": [{"place": f"{slug}/{page.slug}/{key}", "name": area.name, "menu": area.menu} for key, area in page.areas.items()],
                }
                for page in section.pages.values()
            ],
        }
        for slug, section in sections.items()
    ]


class Groups:
    def __init__(self, pool: ConnectionPool, sections: Mapping[str, Section]) -> None:
        self._pool = pool
        self._sections = sections

    def access_of(self, user: User) -> Access:
        if user.is_admin:
            return Access(is_admin=True)
        with self._pool.connection() as db:
            rows = db.execute(
                """
                SELECT id, access FROM user_groups WHERE id IN (
                    SELECT group_id FROM user_group_members LEFT JOIN pay_employees ON pay_employees.id = employee_id
                    WHERE user_group_members.user_id = %(user)s OR pay_employees.user_id = %(user)s
                )
                """,
                {"user": user.id},
            ).fetchall()
        return Access(groups=tuple(row["access"] for row in rows), ids=frozenset(row["id"] for row in rows))

    def everything(self, logins: Iterable[User]) -> dict:
        """The groups, and everyone who can be in one. An employee and their login are one person."""
        with self._pool.connection() as db:
            groups = db.execute("SELECT id, name, summary, access FROM user_groups ORDER BY lower(name)").fetchall()
            members = db.execute("SELECT group_id, user_id, employee_id FROM user_group_members").fetchall()
            employees = db.execute(
                "SELECT id, name, number, user_id FROM pay_employees WHERE ended IS NULL OR ended >= current_date ORDER BY lower(name)"
            ).fetchall()
        logins = {login.id: login for login in logins}
        people = [
            {
                "key": f"employee-{row['id']}",
                "name": row["name"],
                "detail": logins[row["user_id"]].email if row["user_id"] in logins else f"Employee {row['number']}, no login yet",
                "has_login": row["user_id"] in logins,
                "is_admin": row["user_id"] in logins and logins[row["user_id"]].is_admin,
            }
            for row in employees
        ]
        by_login = {row["user_id"]: f"employee-{row['id']}" for row in employees if row["user_id"]}
        people += [
            {
                "key": f"user-{login.id}",
                "name": login.username or login.email,
                "detail": login.email if login.username else "",
                "has_login": True,
                "is_admin": login.is_admin,
            }
            for login in logins.values()
            if login.id not in by_login
        ]
        known = {person["key"] for person in people}

        def key(row: dict) -> str:
            return f"employee-{row['employee_id']}" if row["employee_id"] else by_login.get(row["user_id"], f"user-{row['user_id']}")

        return {
            "groups": [
                group | {"members": sorted({key(row) for row in members if row["group_id"] == group["id"]} & known)} for group in groups
            ],
            "people": people,
            "sections": outline(self._sections),
        }

    def save(self, id: int | None, name: str, summary: str, access: Mapping[str, str], members: Iterable[str]) -> int:
        name = " ".join(name.split())
        if not name or len(name) > 60:
            raise InputError("Give the group a name of up to 60 characters.")
        members = [_read_member(member) for member in dict.fromkeys(members)]
        try:
            with self._pool.connection() as db:
                access = json.dumps(self._checked(access, _access_now(db, id)))
                values = (name, summary.strip(), access)
                if id is None:
                    id = db.execute(
                        "INSERT INTO user_groups (name, summary, access) VALUES (%s, %s, %s) RETURNING id", values
                    ).fetchone()["id"]
                else:
                    db.execute("UPDATE user_groups SET name = %s, summary = %s, access = %s WHERE id = %s", (*values, id))
                db.execute(
                    # Someone who has left isn't in the list that was edited, and stays in the group.
                    """
                    DELETE FROM user_group_members WHERE group_id = %s AND (employee_id IS NULL OR employee_id NOT IN (
                        SELECT id FROM pay_employees WHERE ended < current_date
                    ))
                    """,
                    (id,),
                )
                for column, member in members:
                    db.execute(
                        f"INSERT INTO user_group_members (group_id, {column}) VALUES (%s, %s) ON CONFLICT DO NOTHING", (id, member)
                    )
        except UniqueViolation:
            raise InputError(f"There's already a group named {name}.") from None
        except ForeignKeyViolation:
            raise InputError("Someone you chose isn't here any more. Load the page again.") from None
        return id

    def delete(self, id: int) -> None:
        try:
            with self._pool.connection() as db:
                db.execute("DELETE FROM user_groups WHERE id = %s", (id,))
        except ForeignKeyViolation:
            raise InputError("This group approves expense reports. Choose another one in Travel & Expense, Setup first.") from None

    def _checked(self, access: Mapping[str, str], before: Mapping[str, str]) -> dict[str, str]:
        places = {}
        for section in outline(self._sections):
            places[section["place"]] = section["own"]
            for page in section["pages"]:
                places[page["place"]] = page["own"]
                places |= {area["place"]: False for area in page["areas"]}
        for place, level in access.items():
            if place not in places or level not in NAMES or (level == "own" and not places[place]):
                raise InputError("That isn't something a group can have. Load the page again.")
        # What a group says about a section that isn't here, such as one still being built, stays.
        return {place: level for place, level in before.items() if place not in places} | dict(access)


def _access_now(db: Connection, id: int | None) -> dict[str, str]:
    if id is None:
        return {}
    row = db.execute("SELECT access FROM user_groups WHERE id = %s FOR UPDATE", (id,)).fetchone()
    if not row:
        raise InputError("That group doesn't exist any more.")
    return row["access"]


def _read_member(key: str) -> tuple[str, int]:
    match = re.fullmatch(r"(user|employee)-(\d{1,9})", key)
    if not match:
        raise InputError("Choose people from the list.")
    return f"{match[1]}_id", int(match[2])
