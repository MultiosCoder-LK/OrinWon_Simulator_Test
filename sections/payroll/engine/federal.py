"""Federal payroll taxes: the tables of each year, and what to withhold from a paycheck.

Withholding follows the percentage method for automated payroll systems of IRS Publication
15-T. Its tables are the yearly brackets moved by the standard deduction, which gives the
printed tables of 2026 and 2027 to the cent. Other amounts are from Publication 15 and the
Social Security Administration. Later years come from the Taxes page, where places.py reads them.
"""

import json
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

ZERO = Decimal(0)
CENT = Decimal("0.01")
PERCENTS = [Decimal(percent) / 100 for percent in (0, 10, 12, 22, 24, 32, 35, 37)]
FILINGS = {"single": "Single or married filing separately", "joint": "Married filing jointly", "head": "Head of household"}

# Each row: the wages it starts at, and the tax on everything below that.
Table = list[tuple[Decimal, Decimal]]


@dataclass(frozen=True)
class Year:
    social_security_cap: Decimal
    # The most someone may put into 401(k) plans. More is allowed from age 50.
    retirement_limit: Decimal
    # The most for a health FSA, dependent care, and an HSA with self-only or family coverage.
    fsa_limit: Decimal
    dependent_care_limit: Decimal
    hsa_self_limit: Decimal
    hsa_family_limit: Decimal
    standard: dict[str, Table]
    # For Form W-4 with the box in step 2 checked.
    two_jobs: dict[str, Table]

    social_security: Decimal = Decimal("0.062")
    medicare: Decimal = Decimal("0.0145")
    extra_medicare: Decimal = Decimal("0.009")
    extra_medicare_from: Decimal = Decimal(200_000)
    # After the full credit for state unemployment tax.
    unemployment: Decimal = Decimal("0.006")
    unemployment_cap: Decimal = Decimal(7_000)
    supplemental: Decimal = Decimal("0.22")
    supplemental_high: Decimal = Decimal("0.37")
    supplemental_high_from: Decimal = Decimal(1_000_000)
    # Taken off a year's wages when the box in step 2 isn't checked.
    allowance_joint: Decimal = Decimal(12_900)
    allowance: Decimal = Decimal(8_600)


# The wage base of Social Security, the 401(k) limit, and the standard deduction in the withholding tables.
AMOUNTS = {
    2020: (137_700, 19_500, (12_400, 24_800, 18_650)),
    2021: (142_800, 19_500, (12_550, 25_100, 18_800)),
    2022: (147_000, 20_500, (12_950, 25_900, 19_400)),
    2023: (160_200, 22_500, (13_850, 27_700, 20_800)),
    2024: (168_600, 23_000, (14_600, 29_200, 21_900)),
    # A law of July 2025 raised the deduction, but the tables of that year stayed as they were.
    2025: (176_100, 23_500, (15_000, 30_000, 22_500)),
    2026: (184_500, 24_500, (16_100, 32_200, 24_150)),
    2027: (192_300, 25_500, (16_600, 33_200, 24_925)),
}

# Health FSA, dependent care, HSA for one person and for a family. From the IRS's yearly revenue procedures,
# Notice 2021-26 for dependent care in 2021, and Publication 15-B for it from 2026.
BENEFITS = {
    2020: (2_750, 5_000, 3_550, 7_100),
    2021: (2_750, 10_500, 3_600, 7_200),
    2022: (2_850, 5_000, 3_650, 7_300),
    2023: (3_050, 5_000, 3_850, 7_750),
    2024: (3_200, 5_000, 4_150, 8_300),
    2025: (3_300, 5_000, 4_300, 8_550),
    2026: (3_400, 7_500, 4_400, 8_750),
    2027: (3_500, 7_500, 4_500, 9_000),
}


def _withholding(brackets: list, shift: Decimal, share: int = 1) -> Table:
    """A table of Publication 15-T: the brackets of the yearly tax, after the deduction."""
    rows = [(ZERO, ZERO)]
    tax, before = ZERO, None
    for (start, _), percent in zip(brackets, [ZERO, *PERCENTS[1:]]):
        start = (start + shift) / share
        if before is not None:
            tax += (start - before) * percent
        rows.append((start.quantize(Decimal(1), ROUND_HALF_UP), tax.quantize(CENT, ROUND_HALF_UP)))
        before = start
    return rows


# Figures in percent on the Taxes page, which are parts of one here.
IN_PERCENT = ("social_security", "medicare", "extra_medicare", "unemployment", "supplemental", "supplemental_high")
IN_DOLLARS = (
    "social_security_cap", "retirement_limit", "fsa_limit", "dependent_care_limit", "hsa_self_limit", "hsa_family_limit",
    "extra_medicare_from", "unemployment_cap", "supplemental_high_from",
)  # fmt: skip


def _figures_of(number: int) -> dict:
    """A built-in year in the form that the Taxes page shows and changes."""
    cap, limit, deductions = AMOUNTS[number]
    fsa, care, hsa_self, hsa_family = BENEFITS[number]
    own = {
        "social_security_cap": cap, "retirement_limit": limit, "fsa_limit": fsa, "dependent_care_limit": care,
        "hsa_self_limit": hsa_self, "hsa_family_limit": hsa_family,
        "table_deduction": dict(zip(("single", "joint", "head"), deductions)),
        "table_allowance": {"single": Year.allowance, "joint": Year.allowance_joint, "head": Year.allowance},
    }  # fmt: skip
    own |= {name: getattr(Year, name) * (100 if name in IN_PERCENT else 1) for name in (*IN_PERCENT, *IN_DOLLARS) if name not in own}
    return {name: value if isinstance(value, dict) else Decimal(value) for name, value in own.items()}


FIGURES = {number: _figures_of(number) for number in AMOUNTS}


def build(own: dict, rates: dict) -> Year:
    """A year's tables, from its figures and the brackets of its income tax."""
    deductions, allowances = own["table_deduction"], own["table_allowance"]
    filings = ("single", "joint", "head")
    return Year(
        standard={one: _withholding(rates[one], Decimal(deductions[one]) - allowances[one]) for one in filings},
        two_jobs={one: _withholding(rates[one], Decimal(deductions[one]), 2) for one in filings},
        allowance=allowances["single"], allowance_joint=allowances["joint"],
        **{name: own[name] for name in IN_DOLLARS}, **{name: own[name] / 100 for name in IN_PERCENT},
    )  # fmt: skip


def _load() -> dict[int, Year]:
    # The brackets are with those of the states, where they can be looked up.
    file = Path(__file__).parent.parent / "taxes" / "law.json"
    laws = json.loads(file.read_text(), parse_float=Decimal, parse_int=Decimal)["us"]["years"]
    return {number: build(own, laws[str(number)]["rates"]) for number, own in FIGURES.items()}


# What is built in. places.load_years adds what was entered on the Taxes page.
YEARS = _load()

# States that borrowed for their unemployment funds and didn't pay it back. Their employers
# owe this much more federal unemployment tax for the year, in percent, with the return in January.
CREDIT_REDUCTIONS = {
    2020: {"VI": "3.0"},
    2021: {"VI": "3.3"},
    2022: {"CA": "0.3", "CT": "0.3", "IL": "0.3", "NY": "0.3", "VI": "3.6"},
    2023: {"CA": "0.6", "NY": "0.6", "VI": "3.9"},
    2024: {"CA": "0.9", "NY": "0.9", "VI": "4.2"},
    2025: {"CA": "1.2", "VI": "4.5"},
    2026: {"CA": "1.5"},
}


@dataclass(frozen=True)
class W4:
    filing: str = "single"
    two_jobs: bool = False
    credits: Decimal = ZERO
    other_income: Decimal = ZERO
    deductions: Decimal = ZERO
    extra: Decimal = ZERO
    exempt: bool = False


def cents(value: Decimal) -> Decimal:
    return value.quantize(CENT, ROUND_HALF_UP)


def income_tax(year: Year, w4: W4, wages: Decimal, periods: int) -> Decimal:
    """Withholding on one paycheck's ordinary wages, by Worksheet 1A of Publication 15-T."""
    if w4.exempt or wages <= 0:
        return ZERO
    allowance = ZERO if w4.two_jobs else year.allowance_joint if w4.filing == "joint" else year.allowance
    annual = max(wages * periods + w4.other_income - w4.deductions - allowance, ZERO)
    table = (year.two_jobs if w4.two_jobs else year.standard)[w4.filing]
    start, tax, percent = next(
        (start, tax, percent) for (start, tax), percent in reversed(list(zip(table, PERCENTS))) if annual >= start
    )
    tentative = (tax + (annual - start) * percent) / periods
    return cents(max(tentative - w4.credits / periods, ZERO) + w4.extra)


def supplemental_tax(year: Year, w4: W4, wages: Decimal, before: Decimal) -> Decimal:
    """Withholding on bonuses and commissions at the flat rate, which is higher past a million in a year."""
    if w4.exempt or wages <= 0:
        return ZERO
    high = min(max(before + wages - year.supplemental_high_from, ZERO), wages)
    return cents((wages - high) * year.supplemental + high * year.supplemental_high)
