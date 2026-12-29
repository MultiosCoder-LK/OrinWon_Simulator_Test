"""What you use to write a page in Python.

A page is a function. Its fields are drawn as a form, and whatever it returns is
drawn as the result. The browser runs it again each time a field changes.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any


class InputError(ValueError):
    """Raise this from a page to show the person a message."""


@dataclass(frozen=True, kw_only=True)
class Field:
    label: str
    start: Any = ""
    hint: str = ""

    kind = "text"

    def describe(self) -> dict:
        return {"kind": self.kind, "label": self.label, "start": str(self.start), "hint": self.hint}

    def read(self, typed: str) -> Any:
        """Turn what was typed into the value the page receives."""
        return typed.strip()


@dataclass(frozen=True, kw_only=True)
class Number(Field):
    """Received as a Decimal, or an int when `whole` is set."""

    smallest: float = 0
    largest: float = 1e12
    whole: bool = False
    prefix: str = ""
    suffix: str = ""

    kind = "number"

    def describe(self) -> dict:
        return super().describe() | {"prefix": self.prefix, "suffix": self.suffix}

    def read(self, typed: str) -> Decimal | int:
        try:
            value = Decimal(typed.replace(",", "").strip())
        except InvalidOperation:
            raise InputError(f"{self.label}: enter a number.") from None
        if not value.is_finite() or not self.smallest <= value <= self.largest:
            raise InputError(f"{self.label}: enter a number from {self.smallest:,.10g} to {self.largest:,.10g}.")
        if not self.whole:
            return value
        if value != int(value):
            raise InputError(f"{self.label}: enter a whole number.")
        return int(value)


@dataclass(frozen=True, kw_only=True)
class Choice(Field):
    """Received as the option's text."""

    options: list[str]

    kind = "choice"

    def describe(self) -> dict:
        return super().describe() | {"options": self.options, "start": str(self.start or self.options[0])}

    def read(self, typed: str) -> str:
        if typed not in self.options:
            raise InputError(f"{self.label}: choose one of the options.")
        return typed


@dataclass(frozen=True, kw_only=True)
class Day(Field):
    """Received as a date."""

    kind = "day"

    def read(self, typed: str) -> date:
        try:
            return date.fromisoformat(typed)
        except ValueError:
            raise InputError(f"{self.label}: choose a date.") from None


@dataclass(frozen=True)
class Text:
    text: str

    def describe(self) -> dict:
        return {"kind": "text", "text": self.text}


@dataclass(frozen=True)
class Figures:
    """Key numbers. The first one is shown largest."""

    values: dict[str, str]

    def describe(self) -> dict:
        return {"kind": "figures", "values": [{"label": k, "value": v} for k, v in self.values.items()]}


@dataclass(frozen=True)
class Table:
    """Rows of text. Every column but the first is aligned as numbers."""

    title: str
    columns: list[str]
    rows: list[list[str]]

    def describe(self) -> dict:
        return {"kind": "table", "title": self.title, "columns": self.columns, "rows": self.rows}


Block = Text | Figures | Table


@dataclass(frozen=True)
class Area:
    """A tab of an application, which a user group can be given access to by itself."""

    name: str
    # The menu it is in, if any.
    menu: str = ""


@dataclass(frozen=True)
class Rule:
    """What someone needs to call an address of an application. The first rule that fits counts.

    `path` is a regular expression for what comes after the application's address. Having the level in
    any one of `areas` is enough, and without areas, anywhere in the application. An area with slashes
    is one of another application, such as "payroll/payroll/runs".
    """

    method: str
    path: str
    level: int
    areas: tuple[str, ...] = ()


def money(amount: Decimal) -> str:
    return f"-${-amount:,.2f}" if amount < 0 else f"${amount:,.2f}"


@dataclass(frozen=True)
class Page:
    slug: str
    name: str
    summary: str
    tags: list[str]
    fields: dict[str, Field]
    run: Callable[..., list[Block]] | None
    screen: str = ""
    routes: Callable | None = None
    areas: dict[str, Area] = field(default_factory=dict)
    rules: tuple[Rule, ...] = ()
    # Whether a group can have only what is about each person themselves, such as their own timecard.
    own: bool = False

    @property
    def ready(self) -> bool:
        return bool(self.run or self.screen)

    def answer(self, typed: dict[str, str]) -> list[dict]:
        assert self.run
        values = {name: item.read(typed.get(name, "")) for name, item in self.fields.items()}
        return [block.describe() for block in self.run(**values)]


@dataclass
class Section:
    """One tab of the website."""

    name: str
    summary: str
    icon: str
    pages: dict[str, Page] = field(default_factory=dict)

    def page(self, name: str, summary: str, tags: list[str] | None = None, **fields: Field) -> Callable:
        """Put this above a function to make it a page of the section."""

        def add(run: Callable[..., list[Block]]) -> Callable[..., list[Block]]:
            self._add(name, summary, tags, fields, run)
            return run

        return add

    def planned(self, name: str, summary: str, tags: list[str] | None = None) -> None:
        """List a page that hasn't been built yet."""
        self._add(name, summary, tags, {}, None)

    def screen(
        self,
        name: str,
        summary: str,
        *,
        tags: list[str] | None = None,
        screen: str,
        routes: Callable,
        rules: list[Rule],
        areas: dict[str, Area] | None = None,
        own: bool = False,
    ) -> None:
        """A page with its own screen in web/src/ToolPage.tsx, for when a form and a result aren't enough.

        `routes` gets the database pool and the login check, and returns the APIRouter the screen calls.
        `rules` say who may call which of its addresses, and `areas` are the tabs that a user group can
        be given one by one.
        """
        self._add(name, summary, tags, {}, None, screen, routes, areas or {}, tuple(rules), own)

    def _add(
        self,
        name: str,
        summary: str,
        tags: list[str] | None,
        fields: dict[str, Field],
        run: Callable | None,
        screen: str = "",
        routes: Callable | None = None,
        areas: dict[str, Area] | None = None,
        rules: tuple[Rule, ...] = (),
        own: bool = False,
    ) -> None:
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        if slug in self.pages:
            raise ValueError(f"{self.name} has two pages named {name}")
        self.pages[slug] = Page(slug, name, summary, tags or [], fields, run, screen, routes, areas or {}, rules, own)
