"""What the IRS asks for on Forms 1099-NEC and 1099-MISC, for 2020 to 2027.

From the instructions for both forms of each revision (irs.gov/pub/irs-prior/i1099mec--2026.pdf and
the ones before it), and Publication 1099. The One Big Beautiful Bill Act (Public Law 119-21, section 70433)
raised the general limit from $600 to $2,000 for payments from 2026, to follow prices from 2027.
Revenue Procedure 2026-35 set $2,100 for 2027. The same law added the boxes for cash tips and overtime.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

FIRST, LAST = 2020, 2027
YEARS = range(FIRST, LAST + 1)
# The revision of the forms that each year uses. A revision stays in use until the next one.
REVISIONS = {2020: 2020, 2021: 2021, 2022: 2022, 2023: 2022, 2024: 2024, 2025: 2025, 2026: 2026, 2027: 2026}
GENERAL = {year: Decimal(600) for year in range(2020, 2026)} | {2026: Decimal(2000), 2027: Decimal(2100)}
WITHHOLDING = Decimal("0.24")
NEC, MISC = "nec", "misc"
NAMES = {NEC: "Form 1099-NEC", MISC: "Form 1099-MISC"}


@dataclass(frozen=True)
class Box:
    key: str
    form: str
    number: str
    name: str
    # The least that has to be reported. Nothing means any amount.
    limit: Decimal | None = None
    # income counts as pay, part is included in another box already, and withheld is tax.
    kind: str = "income"


# What bills can be for. Tax, tips and overtime are only entered by hand.
PAID_FOR = ("services", "rents", "royalties", "other", "medical", "attorney", "fish", "crop")
# Payments that are reported for corporations too. Fees of a law firm are as well.
FOR_CORPORATIONS = {"medical", "attorney", "fish", "substitute"}
CLASSES = {
    "individual": "Individual, sole proprietor or single-member LLC",
    "partnership": "Partnership, or LLC taxed as one",
    "trust": "Trust or estate",
    "c_corporation": "C corporation, or LLC taxed as one",
    "s_corporation": "S corporation, or LLC taxed as one",
    "exempt": "Tax-exempt organization or government",
    "foreign": "Foreign person or company, with a Form W-8",
}
CORPORATIONS = {"c_corporation", "s_corporation"}


def boxes(year: int) -> dict[str, Box]:
    """The boxes of both forms, in the order that they are printed."""
    general = GENERAL[year]
    split = year >= 2026
    found = [Box("services", NEC, "1a" if split else "1", "Nonemployee compensation", general)]
    if split:
        found += [Box("tips", NEC, "1b", "Cash tips", kind="part"), Box("overtime", NEC, "1d", "Overtime compensation", kind="part")]
    if year >= 2025:
        found.append(Box("parachute", NEC, "3", "Excess golden parachute payments"))
    found += [
        Box("withheld", NEC, "4", "Federal income tax withheld", kind="withheld"),
        Box("rents", MISC, "1", "Rents", general),
        Box("royalties", MISC, "2", "Royalties", Decimal(10)),
        Box("other", MISC, "3", "Other income", general),
        Box("misc_withheld", MISC, "4", "Federal income tax withheld", kind="withheld"),
        Box("boat", MISC, "5", "Fishing boat proceeds"),
        Box("medical", MISC, "6", "Medical and health care payments", general),
        Box("sales", MISC, "7", "Direct sales of $5,000 or more for resale", Decimal(5000), kind="check"),
        Box("substitute", MISC, "8", "Substitute payments in lieu of dividends or interest", Decimal(10)),
        Box("crop", MISC, "9", "Crop insurance proceeds", general),
        Box("attorney", MISC, "10", "Gross proceeds paid to an attorney", Decimal(600)),
    ]
    if year >= 2021:
        found.append(Box("fish", MISC, "11", "Fish purchased for resale", Decimal(600)))
    found.append(Box("deferrals", MISC, "12", "Section 409A deferrals", general, kind="part"))
    if split:
        found += [
            Box("misc_tips", MISC, "13a", "Cash tips", kind="part"),
            Box("misc_overtime", MISC, "14", "Overtime compensation", kind="part"),
        ]
    elif year < 2025:
        found.append(Box("parachute", MISC, "13" if year < 2022 else "14", "Excess golden parachute payments"))
    found.append(Box("deferred", MISC, "14" if year < 2022 else "15", "Nonqualified deferred compensation", general))
    return {box.key: box for box in found}


def due(year: int) -> dict[str, date]:
    """When the forms of a year have to be out. A weekend or a holiday moves them to the next business day."""
    after = year + 1
    return {
        "nec": _business(date(after, 1, 31)),
        "misc": _business(date(after, 1, 31)),
        # A 1099-MISC with an amount in box 8 or 10 has more time.
        "misc_attorney": _business(date(after, 2, 15)),
        "misc_paper": _business(date(after, 2, 28)),
        "misc_online": _business(date(after, 3, 31)),
    }


def _business(day: date) -> date:
    # Of the federal holidays, only Presidents' Day, the third Monday of February, can be on one of these.
    while day.weekday() > 4 or (day.month == 2 and day.weekday() == 0 and 15 <= day.day <= 21):
        day += timedelta(days=1)
    return day


def online_from(year: int) -> int:
    """How many returns of all kinds, W-2s included, make filing online a must."""
    return 10 if year >= 2023 else 250


def notes(year: int) -> list[str]:
    general = f"${GENERAL[year]:,.0f}"
    if year < 2026:
        found = [f"For {year}, services, rent and most other payments are reported from {general} a year."]
        if year == 2025:
            found.append("The One Big Beautiful Bill Act raised that to $2,000, but only for payments from 2026.")
        return found
    since = (
        "The One Big Beautiful Bill Act raised it from $600."
        if year == 2026
        else "The One Big Beautiful Bill Act raised it from $600 to $2,000 for 2026, and it follows prices from 2027."
    )
    return [
        f"For {year}, services, rent and most other payments are reported from {general} a year. {since}",
        "Royalties are still reported from $10, and settlements paid to an attorney from $600.",
        "Cash tips and overtime that are part of the pay have their own boxes since 2026. Add them by hand on the vendor's 1099.",
        "Some states kept a lower limit than the IRS. Check yours.",
    ]
