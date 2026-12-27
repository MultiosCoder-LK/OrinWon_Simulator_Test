"""Python values to PostgreSQL text and back, with the types that psycopg picks."""

import json
import re
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from .types.json import Json, Jsonb

BOOL, BYTEA, INT8, INT2, INT4, TEXT, JSON = 16, 17, 20, 21, 23, 25, 114
FLOAT4, FLOAT8, DATE, TIME, TIMESTAMP, TIMESTAMPTZ, INTERVAL = 700, 701, 1082, 1083, 1114, 1184, 1186
NUMERIC, JSONB, OID, UNKNOWN = 1700, 3802, 26, 0
# The type of a list, by the type of what is in it.
ARRAYS = {
    BOOL: 1000, BYTEA: 1001, INT2: 1005, INT4: 1007, TEXT: 1009, INT8: 1016, FLOAT8: 1022, TIMESTAMP: 1115,
    DATE: 1182, TIME: 1183, TIMESTAMPTZ: 1185, INTERVAL: 1187, NUMERIC: 1231, JSONB: 3807,
}  # fmt: skip
ELEMENTS = {array: element for element, array in ARRAYS.items()} | {1015: TEXT, 1002: TEXT, 1003: TEXT}


def dump(value: Any) -> tuple[int, bytes | None]:
    if value is None:
        return UNKNOWN, None
    if isinstance(value, (list, tuple, set)):
        return _dump_list(list(value))
    oid, text = _dump_one(value)
    return oid, text.encode()


def _dump_one(value: Any) -> tuple[int, str]:
    if isinstance(value, str):
        # PostgreSQL works out the type from where the value is used.
        return UNKNOWN, value
    if isinstance(value, bool):
        return BOOL, "t" if value else "f"
    if isinstance(value, int):
        for oid, bits in ((INT2, 15), (INT4, 31), (INT8, 63)):
            if -(1 << bits) <= value < 1 << bits:
                return oid, str(value)
        return NUMERIC, str(value)
    if isinstance(value, Decimal):
        return NUMERIC, str(value)
    if isinstance(value, float):
        return FLOAT8, repr(value)
    if isinstance(value, datetime):
        return TIMESTAMPTZ if value.tzinfo else TIMESTAMP, value.isoformat(" ")
    if isinstance(value, date):
        return DATE, value.isoformat()
    if isinstance(value, time):
        return TIME, value.isoformat()
    if isinstance(value, timedelta):
        return INTERVAL, f"{value.days} days {value.seconds}.{value.microseconds:06} seconds"
    if isinstance(value, (bytes, bytearray, memoryview)):
        return BYTEA, "\\x" + bytes(value).hex()
    if isinstance(value, Json):
        return JSONB if isinstance(value, Jsonb) else JSON, value.text()
    raise TypeError(f"A {type(value).__name__} can't be stored in the database.")


def _dump_list(values: list) -> tuple[int, bytes]:
    dumped = [None if value is None else _dump_one(value) for value in values]
    kinds = {item[0] for item in dumped if item}
    if not kinds:
        return UNKNOWN, ("{" + ",".join("NULL" for _ in values) + "}").encode()
    if kinds <= {INT2, INT4, INT8}:
        kind = max(kinds, key=[INT2, INT4, INT8].index)
    elif len(kinds) == 1:
        kind = kinds.pop() or TEXT
    else:
        raise TypeError("Everything in a list has to be of the same type.")
    quoted = ("NULL" if item is None else '"' + re.sub(r'(["\\])', r"\\\1", item[1]) + '"' for item in dumped)
    return ARRAYS[kind], ("{" + ",".join(quoted) + "}").encode()


def load(oid: int, text: str) -> Any:
    reader = _READERS.get(oid)
    if reader:
        return reader(text)
    if oid in ELEMENTS:
        return _load_list(ELEMENTS[oid], text)
    return text


def _load_list(oid: int, text: str) -> list:
    """An array of one dimension, such as {1,NULL,"a, b"}."""
    found = []
    for quoted, plain in re.findall(r'"((?:[^"\\]|\\.)*)"|([^,{}"]+)', text[text.index("{") :]):
        if plain == "NULL":
            found.append(None)
        else:
            found.append(load(oid, plain or re.sub(r"\\(.)", r"\1", quoted)))
    return found


def _interval(text: str) -> timedelta:
    total = timedelta()
    for number, unit in re.findall(r"(-?\d+) (year|mon|day)", text):
        total += timedelta(days=int(number) * {"year": 365, "mon": 30, "day": 1}[unit])
    if clock := re.search(r"([+-]?)(\d+):(\d+):(\d+(?:\.\d+)?)", text):
        sign, hours, minutes, seconds = clock.groups()
        part = timedelta(hours=int(hours), minutes=int(minutes), seconds=float(seconds))
        total += -part if sign == "-" else part
    return total


_READERS = {
    BOOL: lambda text: text == "t",
    BYTEA: lambda text: bytes.fromhex(text[2:]),
    INT2: int, INT4: int, INT8: int, OID: int,
    FLOAT4: float, FLOAT8: float,
    NUMERIC: Decimal,
    DATE: date.fromisoformat,
    TIME: time.fromisoformat,
    TIMESTAMP: datetime.fromisoformat,
    TIMESTAMPTZ: datetime.fromisoformat,
    INTERVAL: _interval,
    JSON: json.loads, JSONB: json.loads,
}  # fmt: skip
