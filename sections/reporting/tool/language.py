"""Reads formulas, which are written as in DAX, into trees. Nothing is worked out here.

A formula is only ever read into the few kinds of nodes below, so nobody can run anything else with one.
"""

import re
from dataclasses import dataclass
from decimal import Decimal

from orinwon.pages import InputError

LONGEST = 5000
DEEPEST = 60


class FormulaError(InputError):
    """Something wrong with a formula, and where in its text."""

    def __init__(self, message: str, at: tuple[int, int] | None = None) -> None:
        super().__init__(message)
        self.at = at


@dataclass(frozen=True, slots=True)
class Node:
    at: tuple[int, int]


@dataclass(frozen=True, slots=True)
class Literal(Node):
    value: Decimal | str | bool


@dataclass(frozen=True, slots=True)
class Ref(Node):
    """Ledger[Amount]"""

    table: str
    column: str


@dataclass(frozen=True, slots=True)
class Bracket(Node):
    """[Revenue], a measure, or a column of the table that a calculated column is in."""

    name: str


@dataclass(frozen=True, slots=True)
class Name(Node):
    """A table, a variable or an input of a function."""

    name: str
    quoted: bool = False


@dataclass(frozen=True, slots=True)
class Call(Node):
    name: str
    args: tuple[Node, ...]


@dataclass(frozen=True, slots=True)
class Op(Node):
    sign: str
    left: Node
    right: Node


@dataclass(frozen=True, slots=True)
class Unary(Node):
    sign: str
    value: Node


@dataclass(frozen=True, slots=True)
class In(Node):
    left: Node
    right: Node


@dataclass(frozen=True, slots=True)
class Values(Node):
    """{1, 2, 3}"""

    items: tuple[Node, ...]


@dataclass(frozen=True, slots=True)
class Let(Node):
    """VAR a = … RETURN …"""

    names: tuple[tuple[str, Node], ...]
    result: Node


TOKEN = re.compile(
    r"""
    (?P<space>\s+|//[^\n]*|--[^\n]*|/\*.*?\*/)
    |(?P<number>\d+(?:\.\d+)?|\.\d+)
    |(?P<text>"(?:[^"]|"")*")
    |(?P<quoted>'(?:[^']|'')+')
    |(?P<bracket>\[[^\[\]]+\])
    |(?P<name>[^\W\d][\w.]*)
    |(?P<sign>&&|\|\||==|<>|<=|>=|[-+*/^&=<>(){},;])
    """,
    re.X | re.S,
)
# Which signs bind tighter, loosest first.
LEVELS = (("||",), ("&&",), ("=", "==", "<>", "<", ">", "<=", ">="), ("&",), ("+", "-"), ("*", "/"), ("^",))
COMPARING = 2


@dataclass(frozen=True, slots=True)
class Token:
    kind: str
    text: str
    start: int
    end: int

    @property
    def at(self) -> tuple[int, int]:
        return self.start, self.end


def split(text: str) -> list[Token]:
    if len(text) > LONGEST:
        raise FormulaError(f"A formula can have up to {LONGEST:,} characters.")
    found, place = [], 0
    while place < len(text):
        match = TOKEN.match(text, place)
        if not match:
            what = {'"': 'This text has no closing ".', "'": "This table name has no closing '.", "[": "This name has no closing ]."}
            raise FormulaError(what.get(text[place], f"“{text[place]}” doesn't belong in a formula."), (place, place + 1))
        if match.lastgroup != "space":
            found.append(Token(match.lastgroup, match[0], place, match.end()))
        place = match.end()
    return found


class Reader:
    def __init__(self, text: str) -> None:
        self.tokens = split(text)
        self.place = 0
        self.depth = 0
        self.end = (len(text), len(text))

    def read(self) -> Node:
        if not self.tokens:
            raise FormulaError("Write a formula, such as SUM(Ledger[Amount]).", self.end)
        found = self.expression()
        if extra := self.peek():
            raise FormulaError(f"The formula should end before “{extra.text}”. Is a sign or a comma missing?", extra.at)
        return found

    def peek(self, ahead: int = 0) -> Token | None:
        place = self.place + ahead
        return self.tokens[place] if place < len(self.tokens) else None

    def take(self) -> Token:
        token = self.peek()
        if not token:
            raise FormulaError("The formula isn't finished.", self.end)
        self.place += 1
        return token

    def is_next(self, *signs: str) -> bool:
        token = self.peek()
        return token is not None and token.kind == "sign" and token.text in signs

    def is_word(self, *words: str) -> bool:
        token = self.peek()
        return token is not None and token.kind == "name" and token.text.upper() in words

    def expect(self, sign: str, opened: Token) -> Token:
        token = self.peek()
        if not token or token.kind != "sign" or token.text != sign:
            where = token.at if token else self.end
            raise FormulaError(f"A “{sign}” or a comma is missing here." if token else f"The “{opened.text}” isn't closed.", where)
        return self.take()

    def expression(self) -> Node:
        self.depth += 1
        if self.depth > DEEPEST:
            raise FormulaError("Too many brackets inside each other.", self.end)
        found = self.let() if self.is_word("VAR") else self.chain(0)
        self.depth -= 1
        return found

    def let(self) -> Node:
        start, names = self.peek().start, []
        while self.is_word("VAR"):
            self.take()
            name = self.take()
            if name.kind != "name" or name.text.upper() in ("VAR", "RETURN"):
                raise FormulaError("VAR needs a name after it, such as VAR total = …", name.at)
            sign = self.take()
            if sign.text != "=":
                raise FormulaError("The name after VAR needs an = after it.", sign.at)
            names.append((name.text, self.expression()))
        if not self.is_word("RETURN"):
            token = self.peek()
            raise FormulaError("After VAR, the result has to follow RETURN.", token.at if token else self.end)
        self.take()
        result = self.expression()
        return Let((start, result.at[1]), tuple(names), result)

    def chain(self, level: int) -> Node:
        if level == len(LEVELS):
            return self.single()
        if level == COMPARING and self.is_word("NOT") and not self._calls():
            token = self.take()
            value = self.chain(level)
            return Unary((token.start, value.at[1]), "NOT", value)
        left = self.chain(level + 1)
        while True:
            if self.is_next(*LEVELS[level]):
                sign = self.take().text
                right = self.chain(level + 1)
                left = Op((left.at[0], right.at[1]), sign, left, right)
            elif level == COMPARING and self.is_word("IN"):
                self.take()
                right = self.chain(level + 1)
                left = In((left.at[0], right.at[1]), left, right)
            else:
                return left

    def _calls(self) -> bool:
        after = self.peek(1)
        return after is not None and after.text == "("

    def single(self) -> Node:
        token = self.take()
        at = token.at
        match token.kind:
            case "number":
                return Literal(at, Decimal(token.text))
            case "text":
                return Literal(at, token.text[1:-1].replace('""', '"'))
            case "bracket":
                return Bracket(at, token.text[1:-1].strip())
            case "quoted":
                return self.table(token, token.text[1:-1].replace("''", "'").strip(), True)
            case "name":
                if self.is_next("("):
                    return self.call(token)
                if token.text.upper() in ("TRUE", "FALSE"):
                    return Literal(at, token.text.upper() == "TRUE")
                if token.text.upper() in ("VAR", "RETURN", "IN"):
                    raise FormulaError(f"{token.text.upper()} is in the wrong place.", at)
                return self.table(token, token.text, False)
        if token.text in "+-":
            self.depth += 1
            if self.depth > DEEPEST:
                raise FormulaError("Too many signs after each other.", at)
            value = self.chain(len(LEVELS) - 1)
            self.depth -= 1
            return Unary((token.start, value.at[1]), token.text, value) if token.text == "-" else value
        if token.text == "(":
            found = self.expression()
            self.expect(")", token)
            return found
        if token.text == "{":
            items = self.items("}", token)
            return Values((token.start, self.tokens[self.place - 1].end), items)
        raise FormulaError(f"“{token.text}” is in the wrong place.", at)

    def table(self, token: Token, name: str, quoted: bool) -> Node:
        after = self.peek()
        if after and after.kind == "bracket":
            self.take()
            return Ref((token.start, after.end), name, after.text[1:-1].strip())
        return Name(token.at, name, quoted)

    def call(self, token: Token) -> Node:
        opened = self.take()
        args = self.items(")", opened)
        return Call((token.start, self.tokens[self.place - 1].end), token.text.upper(), args)

    def items(self, closing: str, opened: Token) -> tuple[Node, ...]:
        found: list[Node] = []
        if self.is_next(closing):
            self.take()
            return ()
        while True:
            found.append(self.expression())
            if self.is_next(",", ";"):
                self.take()
                continue
            self.expect(closing, opened)
            return tuple(found)


def read(text: str) -> Node:
    try:
        return Reader(text).read()
    except RecursionError:
        raise FormulaError("This formula has too much inside each other.") from None


def rename(text: str, old: str, new: str, kind: str, table: str | None, inside: str | None) -> str:
    """The formula with another name for a measure, function or column. `inside` is the table that the formula is a column of."""
    tokens, result, place = split(text), [], 0
    for number, token in enumerate(tokens):
        before = tokens[number - 1] if number else None
        after = tokens[number + 1] if number + 1 < len(tokens) else None
        replaced = None
        if token.kind == "bracket" and token.text[1:-1].strip().lower() == old.lower():
            owner = None
            if before and before.end == token.start or (before and not text[before.end : token.start].strip()):
                if before.kind == "quoted":
                    owner = before.text[1:-1].replace("''", "'").strip()
                elif before.kind == "name" and before.text.upper() not in ("RETURN", "IN", "NOT"):
                    owner = before.text
            if kind == "measure" and owner is None:
                replaced = f"[{new}]"
            elif kind == "column" and (owner or inside or "").lower() == (table or "").lower():
                replaced = f"[{new}]"
        elif kind == "function" and token.kind == "name" and token.text.lower() == old.lower() and after and after.text == "(":
            replaced = new
        if replaced:
            result += [text[place : token.start], replaced]
            place = token.end
    return "".join(result) + text[place:]
