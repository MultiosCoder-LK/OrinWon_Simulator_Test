"""Addresses in the United States."""

import re

STATES = frozenset(
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA "
    "RI SC SD TN TX UT VT VA WA WV WI WY".split()
)


def split_address(typed: str) -> dict[str, str] | None:
    """Street, city, state and ZIP code of an address in two lines or with commas."""
    parts = [part.strip() for part in re.split(r"[\n,]+", typed) if part.strip()]
    if len(parts) < 2:
        return None
    end = re.fullmatch(r"(?:(.+?)\s+)?([A-Za-z]{2})\s+(\d{5}(?:-\d{4})?)", parts[-1])
    if not end or end[2].upper() not in STATES:
        return None
    street = parts[:-1]
    city = end[1] or (street.pop() if len(street) > 1 else "")
    return {"street": ", ".join(street), "city": city, "state": end[2].upper(), "zip": end[3]} if city else None
