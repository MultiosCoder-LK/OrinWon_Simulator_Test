"""Queries put together from parts, as psycopg.sql does: names of tables and columns are quoted, text is used as it is."""

import re
from collections.abc import Iterable

_PLACE = re.compile(r"\{\{|\}\}|\{(\d*)\}")


class Composable:
    def as_string(self) -> str:
        raise NotImplementedError

    def __add__(self, other: "Composable") -> "Composed":
        return Composed([self, other])


class Composed(Composable):
    def __init__(self, parts: Iterable[Composable]) -> None:
        self._parts = list(parts)

    def as_string(self) -> str:
        return "".join(part.as_string() for part in self._parts)


class Identifier(Composable):
    def __init__(self, *names: str) -> None:
        self._names = names

    def as_string(self) -> str:
        return ".".join('"' + name.replace('"', '""') + '"' for name in self._names)


class SQL(Composable):
    def __init__(self, text: str) -> None:
        self._text = text

    def as_string(self) -> str:
        return self._text

    def format(self, *parts: Composable) -> Composed:
        """Fill {} in order, or {0}, {1} and so on by their place. {{ and }} are single braces."""
        made: list[Composable] = []
        at, turn = 0, 0
        for match in _PLACE.finditer(self._text):
            made.append(SQL(self._text[at : match.start()]))
            at = match.end()
            if match.group(1) is None:
                made.append(SQL(match.group()[0]))
            elif match.group(1):
                made.append(parts[int(match.group(1))])
            else:
                made.append(parts[turn])
                turn += 1
        return Composed([*made, SQL(self._text[at:])])

    def join(self, parts: Iterable[Composable]) -> Composed:
        made: list[Composable] = []
        for part in parts:
            made += [self, part] if made else [part]
        return Composed(made)
