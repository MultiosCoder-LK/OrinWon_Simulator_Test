"""Reads and writes plans in PostgreSQL. The plan_… tables are made by database/003, 004 and 005."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from psycopg import Connection
from psycopg.types.json import Jsonb

from orinwon.pages import InputError

from .cube import YEAR, ZERO, Account, Cells, Cube, Leaf, Model, Planner, Tree
from .templates import BLANK, TEMPLATES

Key = tuple[int, int, int, int]  # version, year, account, month


@dataclass(frozen=True)
class Version:
    id: int
    name: str
    kind: str
    base_id: int | None


def lock(db: Connection) -> None:
    """Make changes wait for each other, so none is worked out from old numbers."""
    db.execute("LOCK TABLE plan_cells IN SHARE ROW EXCLUSIVE MODE")


class Plan:
    """One plan: its accounts, versions, closed months and numbers. Nothing here reaches another plan."""

    def __init__(self, db: Connection, id: int) -> None:
        self.db = db
        self.id = id
        row = db.execute("SELECT name, template FROM plans WHERE id = %s", (id,)).fetchone()
        if not row:
            raise InputError("That plan doesn't exist any more. Reload the page.")
        self.name: str = row["name"]
        self.template = TEMPLATES.get(row["template"], BLANK)

    def load_model(self) -> Model:
        accounts = self.db.execute(
            """
            SELECT id, name, parent_id, weight, format, month_rule, total_rule, headline,
                   statement, carries_from
            FROM plan_accounts WHERE plan_id = %s ORDER BY position, id
            """,
            (self.id,),
        )
        return Model(Tree(Account(**row) for row in accounts))

    def load_versions(self) -> dict[int, Version]:
        rows = self.db.execute(
            "SELECT id, name, kind, base_id FROM plan_versions WHERE plan_id = %s ORDER BY id", (self.id,)
        )
        return {row["id"]: Version(**row) for row in rows}

    def find_version(self, version: int) -> Version:
        found = self.load_versions().get(version)
        if not found:
            raise InputError("That version doesn't exist any more.")
        return found

    def closed_months(self, year: int) -> int:
        row = self.db.execute(
            "SELECT closed_months FROM plan_years WHERE plan_id = %s AND year = %s", (self.id, year)
        ).fetchone()
        return row["closed_months"] if row else 0

    def years(self) -> list[int]:
        """The years to choose from: around today, and around the years in use."""
        row = self.db.execute(
            """
            SELECT min(year) AS first, max(year) AS last
            FROM (
                SELECT year FROM plan_cells JOIN plan_versions ON plan_versions.id = version_id
                WHERE plan_id = %(plan)s
                UNION SELECT year FROM plan_years WHERE plan_id = %(plan)s
            ) AS used
            """,
            {"plan": self.id},
        ).fetchone()
        now = date.today().year
        first = min(now - 3, (row["first"] or now) - 1)
        last = max(now + 1, (row["last"] or now) + 1)
        return list(range(max(first, 2000), min(last, 2100) + 1))

    def load_cells(self, version: int, year: int) -> Cells:
        rows = self.db.execute(
            "SELECT account_id, month, value FROM plan_cells WHERE version_id = %s AND year = %s",
            (version, year),
        )
        return {(row["account_id"], row["month"]): row["value"] for row in rows}

    def load_planner(self, model: Model, version: Version, year: int) -> Planner:
        """A version's numbers: its own over its base's, and actuals where a forecast's months are closed."""
        versions = self.load_versions()
        base = versions[version.base_id] if version.base_id else version
        cells = self.load_cells(base.id, year)
        if version is not base:
            cells |= self.load_cells(version.id, year)
        if base.kind == "actual":
            return Planner(Cube(model, cells, YEAR))
        closed = range(1, self.closed_months(year) + 1) if base.kind == "forecast" else ()
        if closed:
            actual = next(v for v in versions.values() if v.kind == "actual")
            cells = {leaf: value for leaf, value in cells.items() if leaf[1] not in closed}
            cells |= {leaf: value for leaf, value in self.load_cells(actual.id, year).items() if leaf[1] in closed}
        return Planner(Cube(model, cells, closed), frozenset(closed))

    def save(
        self, user_id: int, note: str, version: Version, year: int, cells: dict[Leaf, Decimal | None]
    ) -> int:
        """Store new numbers for a version. None brings back the number of a scenario's base."""
        return self.change(user_id, note, self.differences(version, year, cells))

    def differences(
        self, version: Version, year: int, cells: dict[Leaf, Decimal | None]
    ) -> dict[Key, Decimal | None]:
        """What to store for these numbers, where None is nothing."""
        base = self.load_cells(version.base_id, year) if version.base_id else {}
        # A scenario keeps only what differs from its base, and a version only what isn't zero.
        return {
            (version.id, year, *leaf): None if value == base.get(leaf, ZERO) else value
            for leaf, value in cells.items()
        }

    def change(self, user_id: int, note: str, wanted: dict[Key, Decimal | None]) -> int:
        """Write cells, where None removes one, and remember what was there. Returns how many changed."""
        before: dict[Key, Decimal] = {}
        for version, year in {key[:2] for key in wanted}:
            before |= {(version, year, *leaf): value for leaf, value in self.load_cells(version, year).items()}
        changed = [(key, before.get(key), value) for key, value in wanted.items() if before.get(key) != value]
        if not changed:
            return 0
        _write(self.db, ((key, after) for key, _, after in changed))
        record = [[*key, _text(old), _text(new)] for key, old, new in changed]
        self.db.execute(
            "INSERT INTO plan_changes (plan_id, user_id, note, cells) VALUES (%s, %s, %s, %s)",
            (self.id, user_id, note, Jsonb(record)),
        )
        return len(changed)

    def next_undo(self, user_id: int) -> dict | None:
        return self.db.execute(
            """
            SELECT id, note, cells FROM plan_changes
            WHERE plan_id = %s AND user_id = %s AND NOT undone ORDER BY id DESC LIMIT 1
            """,
            (self.id, user_id),
        ).fetchone()

    def undo(self, user_id: int) -> None:
        """Take back this person's latest change, except where someone has typed over it since."""
        latest = self.next_undo(user_id)
        if not latest:
            raise InputError("There's nothing to undo.")
        model, versions = self.load_model(), self.load_versions()
        entries = [(tuple(cell[:4]), _number(cell[4]), _number(cell[5])) for cell in latest["cells"]]
        now: dict[Key, Decimal] = {}
        for version, year in {key[:2] for key, _, _ in entries}:
            now |= {(version, year, *leaf): value for leaf, value in self.load_cells(version, year).items()}

        def still_there(key: Key) -> bool:
            version, _, account, _ = key
            return (
                version in versions
                and account in model.accounts.items
                and not model.accounts.children.get(account)
            )

        _write(self.db, ((key, old) for key, old, new in entries if now.get(key) == new and still_there(key)))
        self.db.execute("UPDATE plan_changes SET undone = true WHERE id = %s", (latest["id"],))
        if self.is_empty():
            self._open_months()

    def apply_scenario(self, user_id: int, scenario: Version) -> None:
        """Copy a scenario's changes into its base. The scenario stays, now without differences."""
        rows = self.db.execute(
            "SELECT year, account_id, month, value FROM plan_cells WHERE version_id = %s", (scenario.id,)
        )
        wanted: dict[Key, Decimal | None] = {}
        for row in rows:
            place = (row["year"], row["account_id"], row["month"])
            wanted[scenario.base_id, *place] = row["value"] or None
            wanted[scenario.id, *place] = None
        if not wanted:
            raise InputError("This scenario has no changes to apply.")
        self.change(user_id, f"Applied {scenario.name}", wanted)

    def clear(self, user_id: int) -> None:
        rows = self.db.execute(
            """
            SELECT version_id, year, account_id, month
            FROM plan_cells JOIN plan_versions ON plan_versions.id = version_id WHERE plan_id = %s
            """,
            (self.id,),
        )
        self.change(user_id, "Removed all numbers", dict.fromkeys((tuple(row.values()) for row in rows), None))
        self._open_months()

    def is_empty(self) -> bool:
        cell = self.db.execute(
            """
            SELECT 1 FROM plan_versions WHERE plan_id = %s
            AND EXISTS (SELECT FROM plan_cells WHERE version_id = plan_versions.id) LIMIT 1
            """,
            (self.id,),
        )
        return cell.fetchone() is None

    def close_months(self, year: int, months: int) -> None:
        self.db.execute(
            """
            INSERT INTO plan_years (plan_id, year, closed_months) VALUES (%s, %s, %s)
            ON CONFLICT (plan_id, year) DO UPDATE SET closed_months = excluded.closed_months
            """,
            (self.id, year, months),
        )

    def _open_months(self) -> None:
        self.db.execute("DELETE FROM plan_years WHERE plan_id = %s", (self.id,))


def _write(db: Connection, cells: Iterable[tuple[Key, Decimal | None]]) -> None:
    cells = list(cells)
    kept = [(*key, value) for key, value in cells if value is not None]
    removed = [key for key, value in cells if value is None]
    with db.cursor() as cursor:
        if kept:
            cursor.executemany(
                """
                INSERT INTO plan_cells (version_id, year, account_id, month, value)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (version_id, year, account_id, month) DO UPDATE SET value = excluded.value
                """,
                kept,
            )
        if removed:
            cursor.executemany(
                """
                DELETE FROM plan_cells
                WHERE version_id = %s AND year = %s AND account_id = %s AND month = %s
                """,
                removed,
            )


def _text(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def _number(value: str | None) -> Decimal | None:
    return None if value is None else Decimal(value)
