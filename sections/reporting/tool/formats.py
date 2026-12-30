"""Writes numbers and dates as text, by the format codes that Excel and DAX use."""

import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from .language import FormulaError

NAMED = {
    "general number": "General", "currency": "$#,##0.00;($#,##0.00)", "fixed": "0.00", "standard": "#,##0.00", "percent": "0.00%",
    "short date": "M/d/yyyy", "long date": "dddd, MMMM d, yyyy",
}  # fmt: skip
DATE_PARTS = re.compile(r"\"[^\"]*\"|\\.|yyyy|yy|MMMM|MMM|MM|M|dddd|ddd|dd|d|q", re.I)
NUMBER_PART = re.compile(r"([#0][#0,]*|(?=\.[#0]))(?:\.([#0]+))?(,*)")
QUOTED = re.compile(r"\"([^\"]*)\"|\\(.)")


def shown(value: object, code: str) -> str:
    code = NAMED.get(code.strip().lower(), code)
    if isinstance(value, date):
        return _date(value, code)
    if isinstance(value, bool) or not isinstance(value, int | Decimal):
        return str(value).upper() if isinstance(value, bool) else str(value)
    return _number(Decimal(value), code)


def _date(day: date, code: str) -> str:
    if code == "General":
        code = NAMED["short date"]
    parts = {
        "yyyy": f"{day:%Y}", "yy": f"{day:%y}", "mmmm": f"{day:%B}", "mmm": f"{day:%b}", "mm": f"{day:%m}", "m": str(day.month),
        "dddd": f"{day:%A}", "ddd": f"{day:%a}", "dd": f"{day:%d}", "d": str(day.day), "q": str((day.month + 2) // 3),
    }  # fmt: skip

    def replace(match: re.Match) -> str:
        text = match[0]
        return text[1:-1] if text[0] == '"' else text[1:] if text[0] == "\\" else parts[text.lower()]

    return DATE_PARTS.sub(replace, code)


def _number(value: Decimal, code: str) -> str:
    if code == "General" or not code.strip():
        text = f"{value:f}"
        return text.rstrip("0").rstrip(".") if "." in text else text
    parts = code.split(";")
    part = parts[2] if len(parts) > 2 and not value else parts[1] if len(parts) > 1 and value < 0 else parts[0]
    sign = "-" if value < 0 and part is parts[0] else ""
    kept: list[str] = []

    def keep(match: re.Match) -> str:
        kept.append(match[1] if match[1] is not None else match[2])
        return f"\x00{len(kept) - 1}\x00"

    plain = QUOTED.sub(keep, part)
    found = NUMBER_PART.search(plain)
    if found:
        digits, after = found[1] + found[3], found[2] or ""
        value = abs(value) * 100 ** plain.count("%")
        # Commas right after the last digit show thousands or millions.
        while digits.endswith(","):
            digits, value = digits[:-1], value / 1000
        if len(after) > 15 or value.adjusted() > 40:
            raise FormulaError("This number is too long to show.")
        rounded = value.quantize(Decimal(1).scaleb(-len(after)), ROUND_HALF_UP)
        whole, _, rest = f"{rounded:f}".partition(".")
        while rest and after[len(rest) - 1] == "#" and rest[-1] == "0":
            rest = rest[:-1]
        whole = ("" if whole == "0" else whole).rjust(digits.replace(",", "").count("0"), "0")
        if "," in digits:
            whole = re.sub(r"(?<=\d)(?=(\d{3})+$)", ",", whole)
        if not rounded:
            sign = ""
        plain = plain[: found.start()] + whole + ("." + rest if rest else "") + plain[found.end() :]
    plain = re.sub(r"\x00(\d+)\x00", lambda match: kept[int(match[1])], plain) if kept else plain
    return sign + plain
