"""The small formula language of rules: + - * / ( ), numbers and [Account names].

Rules are stored with account ids, as {7}, so renaming an account doesn't break them.
"""

import re
from collections.abc import Callable
from decimal import Decimal, DivisionByZero, InvalidOperation
from functools import cache

from orinwon.pages import InputError

TOKEN = re.compile(r"\s*(?:(\d+(?:\.\d+)?|\.\d+)|\{(\d+)\}|([-+*/()]))")
OPERATIONS = {
    "+": lambda a, b: a + b,
    "-": lambda a, b: a - b,
    "*": lambda a, b: a * b,
    "/": lambda a, b: a / b,
}

# A number, an account's id, or an operation on two of these.
Tree = Decimal | int | tuple


def with_ids(text: str, ids: dict[str, int]) -> str | None:
    """Turn what someone typed into the stored form. `ids` has lowercase names."""

    def replace(match: re.Match) -> str:
        name = " ".join(match[1].split())
        if name.lower() not in ids:
            raise InputError(f"There's no account named “{name}”.")
        return f"{{{ids[name.lower()]}}}"

    if re.search(r"[{}]", text):
        raise InputError("Write account names in square brackets, such as [Salaries] * 0.05.")
    stored = re.sub(r"\[([^\[\]]*)\]", replace, text).strip()
    if stored:
        parse(stored)
    return stored or None


def with_names(stored: str | None, names: dict[int, str]) -> str:
    return re.sub(r"\{(\d+)\}", lambda match: f"[{names[int(match[1])]}]", stored or "")


def accounts_in(stored: str | None) -> set[int]:
    return {int(number) for number in re.findall(r"\{(\d+)\}", stored or "")}


@cache
def parse(stored: str) -> Tree:
    tokens: list[Tree | str] = []
    at = 0
    while at < len(stored.rstrip()):
        match = TOKEN.match(stored, at)
        if not match:
            raise InputError("Use account names in square brackets, numbers, and + - * / ( ).")
        number, account, sign = match.groups()
        tokens.append(Decimal(number) if number else int(account) if account else sign)
        at = match.end()
    if len(tokens) > 100:
        raise InputError("That formula is too long.")

    def take() -> Tree | str:
        if not tokens:
            raise InputError("That formula isn't finished.")
        return tokens.pop(0)

    def chain(part: Callable[[], Tree], signs: str) -> Tree:
        tree = part()
        while tokens and isinstance(tokens[0], str) and tokens[0] in signs:
            tree = (tokens.pop(0), tree, part())
        return tree

    def value() -> Tree:
        token = take()
        if token == "-":
            return ("-", Decimal(0), value())
        if token == "(":
            tree = chain(product, "+-")
            if take() != ")":
                raise InputError("A bracket in that formula isn't closed.")
            return tree
        if isinstance(token, str):
            raise InputError(f"That formula has a “{token}” in the wrong place.")
        return token

    def product() -> Tree:
        return chain(value, "*/")

    tree = chain(product, "+-")
    if tokens:
        raise InputError("That formula has something extra after it ends. Is a sign missing?")
    return tree


def work_out(tree: Tree, value_of: Callable[[int], Decimal]) -> Decimal | None:
    """The formula's result, or None when it divides by zero."""

    def visit(part: Tree) -> Decimal:
        if isinstance(part, tuple):
            sign, left, right = part
            return OPERATIONS[sign](visit(left), visit(right))
        return part if isinstance(part, Decimal) else value_of(part)

    try:
        return visit(tree)
    except (DivisionByZero, InvalidOperation):
        return None
