"""State and local payroll taxes: the figures of each place and year, and what they come to on a paycheck.

The figures are in ../taxes, one line per place, each with the document it is from. An
admin's correction in pay_tax_figures counts instead of them. See docs/payroll.md.

    law           brackets, deductions and exemptions of the yearly income tax, to look up
    withholding   the state's formula for employers, from 2026
    unemployment  the wage base, the range of rates and the rate for new employers
    programs      disability, family leave and other taxes that a state collects from pay
    local         cities, counties and transit districts
    federal       what employers withhold and pay everywhere, for the place us
    reductions    states whose employers owe more federal unemployment tax

A year without figures of its own uses the latest earlier year, and the pay run says so.
"""

import json
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_CEILING, Decimal
from functools import cache, cached_property
from pathlib import Path

from psycopg import Connection
from psycopg.types.json import Jsonb

from orinwon.pages import InputError

from . import federal
from .federal import ZERO, cents
from .paycheck import Line

FOLDER = Path(__file__).parent.parent / "taxes"
FIRST_YEAR, LAST_YEAR = 2020, 2027
# What payroll works with, and an admin can correct. A program's topic is program:sdi.
TOPICS = ("law", "federal", "reductions", "withholding", "unemployment", "program", "local")
# Places whose wage taxes don't leave out what goes into a 401(k), or into health plans.
TAXES_401K = {"pa", "mo", "de"}
TAXES_ALL = {"ky"}


@cache
def built_in(name: str) -> dict:
    return json.loads((FOLDER / f"{name}.json").read_text(), parse_float=Decimal, parse_int=Decimal)


@dataclass(frozen=True)
class Person:
    """What decides an employee's state and local taxes."""

    state: str = ""
    filing: str = "single"
    allowances: int = 0
    extra: Decimal = ZERO
    percent: Decimal | None = None
    exempt: bool = False
    # Each place's code, and whether they live there.
    places: tuple[tuple[str, bool], ...] = ()
    # A year's pay as it usually is, for a bonus on its own.
    usual: Decimal = ZERO


@dataclass
class Month:
    """What was paid in the month before this paycheck."""

    wages: Decimal = ZERO
    codes: set[str] = field(default_factory=set)


@dataclass(frozen=True)
class Wages:
    """The wages of one paycheck, before and after what isn't taxed."""

    gross: Decimal
    health: Decimal
    hsa: Decimal
    retirement: Decimal
    supplemental: Decimal
    federal_tax: Decimal

    @property
    def fica(self) -> Decimal:
        return self.gross - self.health - self.hsa

    def income_in(self, state: str) -> Decimal:
        """The wages that a state taxes. A few don't leave out what the federal government does."""
        wages = self.gross
        if state != "nj":
            wages -= self.health
        if state not in ("ca", "nj"):
            wages -= self.hsa
        if state != "pa":
            wages -= self.retirement
        return max(wages, ZERO)

    def local_in(self, state: str) -> Decimal:
        if state in TAXES_ALL:
            return self.gross
        return self.fica if state in TAXES_401K else self.income_in(state)


# Figures


class Figures:
    """Everything built in, with the corrections of this site, for one pay day."""

    def __init__(self, db: Connection, day: date, headcount: int = 0) -> None:
        self.day, self.headcount = day, headcount
        self.changed = load_changes(db)
        self.rates = {
            (row["state"].lower(), row["year"]): row["percent"] for row in db.execute("SELECT * FROM pay_state_rates")
        }

    def years(self, place: str, topic: str) -> dict[int, dict]:
        """The figures of each year that has any."""
        found = {int(year): own for year, own in _source(place, topic).items() if is_known(topic, own)}
        found |= {year: row["figures"] for (at, what, year), row in self.changed.items() if (at, what) == (place, topic)}
        return dict(sorted(found.items()))

    def find(self, place: str, topic: str) -> tuple[dict | None, int | None]:
        """The figures on the pay day, and the year they are from."""
        years = self.years(place, topic)
        year = max((year for year in years if year <= self.day.year), default=None)
        if year is None:
            return None, None
        own = years[year]
        # Rates that change during a year. One from an earlier year has had all of its changes.
        for start, later in sorted(own.get("later", {}).items()):
            if year < self.day.year or f"{self.day:%m-%d}" >= start:
                own = own | later
        return own, year

    @cached_property
    def federal(self) -> federal.Year:
        return _year_of(self.changed, self.day.year)

    def law(self, state: str) -> dict:
        """The yearly income tax, which may lack what isn't published."""
        if change := self.changed.get((state, "law", self.day.year)):
            return change["figures"]
        return built_in("law")[state].get("years", {}).get(str(self.day.year), {})

    def employer_rate(self, state: str) -> tuple[Decimal | None, int | None]:
        year = max((year for at, year in self.rates if at == state and year <= self.day.year), default=None)
        return (self.rates[state, year], year) if year else (None, None)


def _source(place: str, topic: str) -> dict:
    kind, _, code = topic.partition(":")
    if kind in ("federal", "reductions"):
        years = federal.FIGURES if kind == "federal" else federal.CREDIT_REDUCTIONS
        return {str(year): own for year, own in years.items()} if place == "us" else {}
    if kind == "law":
        return built_in("law").get(place, {}).get("years", {})
    if kind == "program":
        return built_in("programs").get(place, {}).get(code, {}).get("years", {})
    if kind == "local":
        return built_in("local").get(place, {}).get("years", {})
    return built_in(kind).get(place, {})


def is_known(topic: str, figures: dict) -> bool:
    if topic == "unemployment":
        return figures.get("base") is not None
    return topic == "reductions" or (bool(figures) and not figures.get("missing"))


def load_changes(db: Connection, place: str | None = None) -> dict[tuple[str, str, int], dict]:
    return {
        (row["place"], row["topic"], row["year"]): row | {"figures": _decimals(row["figures"])}
        for row in db.execute("SELECT * FROM pay_tax_figures WHERE place = coalesce(%s, place)", (place,))
    }


def _decimals(value):
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, dict):
        return {key: _decimals(each) for key, each in value.items()}
    if isinstance(value, list):
        return [_decimals(each) for each in value]
    return Decimal(str(value))


# Federal years


def _year_of(changed: dict, year: int) -> federal.Year:
    own, law = changed.get(("us", "federal", year)), changed.get(("us", "law", year))
    if year in federal.YEARS and not own and not law:
        return federal.YEARS[year]
    figures = own["figures"] if own else federal.FIGURES.get(year)
    laws = law["figures"] if law else built_in("law")["us"]["years"].get(str(year))
    if not figures or not laws:
        raise InputError(
            f"There are federal tax tables for {min(federal.YEARS)} to {max(federal.YEARS)}, so the pay day can't be in {year}. "
            "Update Tax Data on the Taxes page adds later years."
        )
    return federal.build(figures, laws["rates"])


def find_year(db: Connection, year: int) -> federal.Year:
    return _year_of(load_changes(db, "us"), year)


def load_years(db: Connection) -> dict[int, federal.Year]:
    """Every year with federal tables, built in or entered."""
    changed = load_changes(db, "us")
    entered = {year for _, topic, year in changed if topic == "federal" and ("us", "law", year) in changed}
    return {year: _year_of(changed, year) for year in sorted(entered | set(federal.YEARS))}


def credit_reductions(db: Connection) -> dict[int, dict]:
    changed = {year: row["figures"] for (_, topic, year), row in load_changes(db, "us").items() if topic == "reductions"}
    return dict(sorted((federal.CREDIT_REDUCTIONS | changed).items()))


def state_name(state: str) -> str:
    return built_in("law")[state.lower()]["name"]


def tax_name(code: str) -> str:
    """The name of a line with a code such as state:ca:sdi or local:pa-philadelphia."""
    kind, place, *rest = code.split(":")
    if kind == "local":
        return f"{built_in('local')[place]['name']} tax"
    if rest[0] == "income":
        return f"{state_name(place)} income tax"
    if rest[0] == "unemployment":
        return f"{state_name(place)} unemployment"
    return built_in("programs")[place][rest[0]]["name"]


# Income tax for a year


def _pick(value, filing: str):
    return value.get(filing, value.get("single")) if isinstance(value, dict) else value


def _step(rows: list, wages: Decimal):
    """The second column of the last row that starts below these wages."""
    return next((row[1] for row in reversed(rows) if wages > row[0]), rows[0][1])


def bracket_tax(rows: list, taxable: Decimal) -> Decimal:
    """Rows are where a rate starts, the rate, and in some tables the tax up to there."""
    total = ZERO
    for index, (start, percent, *add) in enumerate(rows):
        if taxable <= start:
            break
        if add:
            total = add[0] + (taxable - start) * percent / 100
            continue
        end = rows[index + 1][0] if index + 1 < len(rows) else taxable
        total += (min(taxable, end) - start) * percent / 100
    return total


def yearly_tax(
    own: dict, filing: str, allowances: int, wages: Decimal, federal: Decimal = ZERO, fica: Decimal = ZERO
) -> tuple[Decimal, Decimal]:
    """The tax on a year's wages by a state's withholding formula, and the wages left after deductions."""
    if wages <= 0:
        return ZERO, ZERO
    table = filing
    if own.get("three_rule") and filing == "single" and allowances >= 3:
        table = "joint"
    deduction = table
    if own.get("two_rule") and filing == "joint" and allowances < 2:
        deduction = "single"
    if own.get("low_income") and wages <= _pick(own["low_income"], deduction):
        return ZERO, ZERO

    # Deductions
    standard = _pick(own.get("std", ZERO), deduction)
    if steps := own.get("std_steps"):
        over = ((wages - steps["start"]) / steps["per"]).quantize(Decimal(1), ROUND_CEILING)
        standard = max(standard - max(over, ZERO) * _pick(steps["less"], filing), _pick(steps["min"], filing))
    if slide := own.get("std_slide"):
        standard -= max(wages - _pick(slide["start"], filing), ZERO) * _pick(slide["rate"], filing) / 100
    if (share := own.get("std_percent")) and allowances:
        standard += min(wages * share["percent"] / 100, share["max"])
    left = wages - max(standard, ZERO) - _pick(own.get("base", ZERO), filing)
    if "federal" in own:
        cap = _pick(own["federal"]["cap"], filing)
        if isinstance(cap, list):
            cap = next(row[1] for row in reversed(cap) if wages >= row[0])
        left -= federal if cap is None else min(federal, cap)
    if "fica_cap" in own:
        left -= min(fica, own["fica_cap"])
    if steps := own.get("steps"):
        return _connecticut(own, steps, filing, wages)
    count = allowances
    if "allow_limit" in own and wages > _pick(own["allow_limit"], filing):
        count = 0
    if "allow_none_over" in own and wages > own["allow_none_over"]:
        count = 0
    each = own.get("allow", ZERO)
    if by_wages := own.get("allow_by_wages"):
        each = next(row[1] for row in reversed(by_wages) if wages >= row[0])
    left = max(left - each * count, ZERO)

    top = _pick(own.get("whole_top", []), filing)
    whole = next((percent for start, percent in reversed(top) if left >= start), None)
    tax = bracket_tax(_pick(own["rates"], table), left) if whole is None else left * whole / 100

    if "add_under" in own and wages < own["add_under"][0]:
        tax += own["add_under"][1]

    # Credits
    credit = own.get("allow_credit", ZERO) * count
    if "default_credit" in own and not count:
        credit = _pick(own["default_credit"], filing)
    more = _pick(own.get("credit", ZERO), filing)
    if slide := own.get("credit_slide"):
        more = max(more - max(wages - _pick(slide["start"], filing), ZERO) * slide["rate"] / 100, ZERO)
    return max(tax - credit - more, ZERO), left


def _connecticut(own: dict, steps: dict, filing: str, wages: Decimal) -> tuple[Decimal, Decimal]:
    left = max(wages - _step(steps["exemption"][filing], wages), ZERO)
    if not left:
        return ZERO, ZERO
    tax = bracket_tax(own["rates"][filing], left)
    tax += _step(steps["phase"][filing], wages) + _step(steps["recapture"][filing], wages)
    lowest = steps["credit"][filing][0][0]
    share = _step(steps["credit"][filing], wages) if wages > lowest else ZERO
    return tax * (1 - share), left


def from_law(own: dict) -> dict:
    """The yearly law as a formula, for years without the state's own one."""
    kind = "allow_credit" if own.get("exemption_is_credit") else "allow"
    made = {"rates": own["rates"], "std": own.get("standard") or ZERO}
    if own.get("personal"):
        made["credit" if own.get("exemption_is_credit") else "base"] = own["personal"]
    if own.get("dependent"):
        made[kind] = own["dependent"]
    return made


# One paycheck


def work_out(
    figures: Figures, person: Person, periods: int, wages: Wages, before, month: Month, regular: bool = True
) -> tuple[list[Line], list[str]]:
    """The state and local tax lines of a paycheck, and what an admin should know about them."""
    state = person.state.lower()
    lines: list[Line] = []
    warnings: list[str] = []
    day = figures.day

    def so_far(part: str, code: str) -> tuple[Decimal, Decimal]:
        return before.get((part, code), (ZERO, ZERO))

    def under(cap: Decimal | None, part: str, code: str, base: Decimal) -> Decimal:
        return base if cap is None else min(base, max(cap - so_far(part, code)[0], ZERO))

    def stale(what: str, year: int | None) -> None:
        if year is not None and year < day.year:
            warnings.append(f"{what} for {day.year} has no published figures here yet, so those of {year} were used.")

    def add(part: str, code: str, amount: Decimal, base: Decimal, always: bool = False) -> None:
        amount = cents(amount)
        if amount or (always and base > 0):
            lines.append(Line(part, code, tax_name(code), amount, base))

    def for_year(amount: Decimal) -> Decimal:
        """A year's worth of the ordinary pay of this paycheck."""
        return amount * periods

    # State income tax
    state_tax = state_left = ZERO
    ordinary_share = ZERO
    if state and state not in built_in("law"):
        raise InputError(f"There is no tax data for {person.state}.")
    has_income_tax = bool(state) and not built_in("law")[state].get("none")
    own = formula_year = None
    if has_income_tax:
        own, formula_year = figures.find(state, "withholding")
        if own is None:
            law = figures.law(state)
            if law.get("rates"):
                own = from_law(law)
                warnings.append(
                    f"{state_name(state)}'s withholding formula of {day.year} isn't built in, "
                    "so the brackets of its yearly tax were used."
                )
            else:
                warnings.append(f"{state_name(state)} income tax was left out, because there are no figures for {day.year}.")
        else:
            stale(f"{state_name(state)} income tax", formula_year)

    def tax_on(formula: dict, taxed: Decimal) -> tuple[Decimal, Decimal, Decimal]:
        """This paycheck's tax, the year's tax on ordinary pay and the year's wages after deductions."""
        flat = min(wages.supplemental, taxed)
        year = for_year(taxed - flat) if regular else person.usual
        federal, fica = for_year(wages.federal_tax), for_year(wages.fica - flat) * Decimal("0.0765")
        ordinary, left = yearly_tax(formula, person.filing, person.allowances, year, federal, fica)
        amount = ordinary / periods if regular else ZERO
        if flat:
            # A bonus is taxed as what it adds to a year's tax.
            amount += yearly_tax(formula, person.filing, person.allowances, year + flat, federal, fica)[0] - ordinary
        return amount, ordinary, left

    taxed = wages.income_in(state)
    if own and taxed > 0 and not person.exempt:
        if "elected" in own:
            percent = person.percent if person.percent is not None else own["elected"]["default"]
            state_tax = taxed * percent / 100
        else:
            state_tax, _, state_left = tax_on(own, taxed)
        add("tax", f"state:{state}:income", state_tax + (person.extra if regular else ZERO), taxed, always=True)

    # State programs
    for code in built_in("programs").get(state, {}):
        rates, year = figures.find(state, f"program:{code}")
        if not rates:
            continue
        key = f"state:{state}:{code}"
        stale(tax_name(key), year)
        for part, who in (("tax", "employee"), ("employer_tax", "employer")):
            percent = rates.get(who)
            if not percent or figures.headcount < rates.get(f"{who}_from", 0):
                continue
            base = under(rates.get(f"{who}_cap", rates.get("cap")), part, key, wages.fica)
            if "week_cap" in rates:
                base = min(base, cents(rates["week_cap"] * 52 / periods))
            amount = base * percent / 100
            if "week_max" in rates:
                amount = min(amount, rates["week_max"] * 52 / periods)
            if "year_max" in rates:
                amount = min(amount, max(rates["year_max"] - so_far(part, key)[1], ZERO))
            add(part, key, amount, base)

    # State unemployment, at the rate that the state gave this employer
    if state:
        rates, year = figures.find(state, "unemployment")
        percent, rate_year = figures.employer_rate(state)
        name = state_name(state)
        if percent is None:
            warnings.append(f"{name} unemployment was left out. Enter the rate that the state gave you under Taxes.")
        elif rates:
            stale(f"{name}'s unemployment wage base", year)
            if rate_year != day.year:
                warnings.append(f"Your {name} unemployment rate is the one of {rate_year}. Enter the one for {day.year} under Taxes.")
            key = f"state:{state}:unemployment"
            base = under(rates["base"], "employer_tax", key, wages.fica)
            add("employer_tax", key, base * percent / 100, base)

    # Cities, counties and transit districts
    for place, lives_there in person.places:
        about = built_in("local").get(place)
        if not about:
            continue
        rates, year = figures.find(place, "local")
        key = f"local:{place}"
        if not rates and (yearly := about.get("law", {}).get(str(day.year))):
            # The city's yearly tax, with the state's standard deduction.
            standard = figures.law(about["state"]).get("standard") or ZERO
            rates, year = {"brackets": yearly, "std": standard}, day.year
            warnings.append(f"{about['name']}'s withholding table of {day.year} isn't built in, so its yearly brackets were used.")
        if not rates:
            warnings.append(f"{about['name']} tax was left out, because there are no figures for {day.year}.")
            continue
        stale(tax_name(key), year)
        local_wages = wages.local_in(about["state"])
        if employer := rates.get("employer"):
            add("employer_tax", key, wages.fica * employer / 100, wages.fica)
        if "month_from" in rates:
            if month.wages + wages.gross >= rates["month_from"] and key not in month.codes:
                add("tax", key, rates["month_employee"], wages.gross)
                add("employer_tax", key, rates["month_employer"], wages.gross)
            continue
        if person.exempt or local_wages <= 0:
            continue
        if about.get("on_state_base") and own and "elected" not in own:
            # A share of the same taxable wages as the state's tax.
            rate = _local_formula(rates, lives_there)
            if rate:
                formula = {name: own[name] for name in own if name not in ("credit", "allow_credit", "default_credit")} | rate
                add("tax", key, tax_on(formula, local_wages)[0], local_wages)
        elif "resident_of_state_tax" in rates and lives_there:
            add("tax", key, state_tax * rates["resident_of_state_tax"] / 100, local_wages)
        elif "brackets" in rates:
            if about.get("residents_only") and not lives_there:
                continue
            if "year_from" in rates and (for_year(local_wages) if regular else person.usual) < rates["year_from"]:
                continue
            formula = {"rates": rates["brackets"], "std": rates.get("std", ZERO), "allow": rates.get("allow", ZERO)}
            add("tax", key, tax_on(formula, local_wages)[0], local_wages)
        else:
            percent = rates.get("resident" if lives_there else "nonresident") or ZERO
            exempt = rates.get("allow", ZERO) * person.allowances / periods if regular else ZERO
            add("tax", key, max(local_wages - exempt, ZERO) * percent / 100, local_wages)
    return lines, warnings


def _local_formula(rates: dict, lives_there: bool) -> dict | None:
    if "brackets" in rates:
        if not rates.get("whole"):
            return {"rates": rates["brackets"]}
        # The rate of the highest bracket reached is on all of it.
        return {"rates": {filing: [[ZERO, ZERO]] for filing in rates["brackets"]}, "whole_top": rates["brackets"]}
    percent = rates.get("resident" if lives_there else "nonresident")
    return {"rates": [[ZERO, percent]]} if percent else None


# Changing them


# Figures that can be left empty, for no limit or because nothing is published.
HIDDEN = {"note", "new_note", "missing", "source", "sources"}
OPTIONAL = {"cap", "min", "max", "new"}


def _numbers(value, where: str = "", optional: bool = False) -> None:
    """Refuse anything that the calculation can't use."""
    if isinstance(value, dict):
        for name, each in value.items():
            if name not in HIDDEN:
                _numbers(each, name, optional)
    elif isinstance(value, list):
        if isinstance(value[0] if value else None, list) and len({len(row) for row in value}) > 1:
            raise InputError("Fill in every figure.")
        for each in value:
            _numbers(each)
    elif value is None:
        if where not in OPTIONAL and not optional:
            raise InputError("Fill in every figure.")
    elif isinstance(value, bool):
        return
    elif isinstance(value, (int, float, Decimal)):
        if not 0 <= value <= 100_000_000:
            raise InputError("Enter amounts and rates that aren't negative.")
    elif isinstance(value, str):
        raise InputError("Enter numbers only.")


def _shape(value):
    """Which names figures have, to tell whether changed ones still fit."""
    if isinstance(value, dict):
        return {name: _shape(each) for name, each in value.items() if name not in HIDDEN}
    return "rows" if isinstance(value, list) else "value"


def check_rows(rows: list) -> None:
    starts = [row[0] for row in rows]
    if not rows or starts[0] != 0 or starts != sorted(set(starts)):
        raise InputError("Brackets have to start at 0 and go up.")


def check_figures(place: str, topic: str, year: int, figures: dict) -> dict:
    """The figures without their notes, if payroll can work with them."""
    known = {int(each): own for each, own in _source(place, topic).items() if is_known(topic, own)}
    if not known:
        raise InputError("Payroll doesn't have that tax.")
    if not FIRST_YEAR <= year <= 2100:
        raise InputError(f"Enter a year from {FIRST_YEAR}.")
    figures = {name: each for name, each in figures.items() if name not in HIDDEN}
    if topic == "reductions":
        for state, percent in figures.items():
            if state.lower() not in built_in("law") | {"vi": {}, "pr": {}} or not isinstance(percent, (int, float, Decimal)) or not 0 < percent < 6:
                raise InputError("Enter states and how many percent more their employers owe.")
        return figures
    _numbers(figures, optional=topic == "law")
    if _shape(figures) not in [_shape(own) for own in known.values()]:
        raise InputError("These figures don't fit this tax. Reload the page and start from another year.")
    for name in ("rates", "brackets"):
        for rows in figures.get(name, {}).values():
            check_rows(rows)
    if place == "us" and topic == "law":
        # The withholding tables are worked out with these rates.
        for rows in figures["rates"].values():
            if [Decimal(str(row[1])) / 100 for row in rows] != federal.PERCENTS[1:]:
                raise InputError("The federal tax has other rates than 10, 12, 22, 24, 32, 35 and 37%, which payroll can't work with yet.")
    return figures


def save_figures(db: Connection, user_id: int, place: str, topic: str, year: int, figures: dict, source: str) -> None:
    figures = check_figures(place, topic, year, figures)
    source = " ".join(source.split())
    if not source:
        raise InputError("Say where the figures are from, such as the link to the state's publication.")
    db.execute(
        """
        INSERT INTO pay_tax_figures (place, topic, year, figures, source, user_id) VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (place, topic, year) DO UPDATE
        SET figures = EXCLUDED.figures, source = EXCLUDED.source, user_id = EXCLUDED.user_id, at = now()
        """,
        (place, topic, year, Jsonb(figures, dumps=lambda value: json.dumps(value, default=float)), source[:500], user_id),
    )


def reset_figures(db: Connection, place: str, topic: str, year: int) -> None:
    db.execute("DELETE FROM pay_tax_figures WHERE (place, topic, year) = (%s, %s, %s)", (place, topic, year))


def save_employer_rate(db: Connection, state: str, year: int, percent: Decimal | None) -> None:
    if state.lower() not in built_in("unemployment"):
        raise InputError("Choose a state.")
    if percent is None:
        db.execute("DELETE FROM pay_state_rates WHERE state = %s AND year = %s", (state, year))
        return
    if not FIRST_YEAR <= year <= 2100 or not 0 <= percent <= 100:
        raise InputError("Enter a rate from 0 to 100% and the year it is for.")
    db.execute(
        """
        INSERT INTO pay_state_rates (state, year, percent) VALUES (%s, %s, %s)
        ON CONFLICT (state, year) DO UPDATE SET percent = EXCLUDED.percent
        """,
        (state, year, percent),
    )


# What the Taxes screen shows


def places() -> list[dict]:
    """The federal government, every state, and the local places of each."""
    local: dict[str, list[dict]] = {}
    for code, about in built_in("local").items():
        local.setdefault(about["state"], []).append({"code": code, "name": about["name"]})
    return [
        {
            "code": code, "name": about["name"], "income_tax": not about.get("none"),
            "local": sorted(local.get(code, []), key=lambda place: place["name"]),
        }
        for code, about in sorted(built_in("law").items(), key=lambda item: (item[0] != "us", item[1]["name"]))
    ]  # fmt: skip


FEDERAL_SOURCES = [
    ["IRS Publication 15-T", "https://www.irs.gov/publications/p15t"],
    ["IRS Publication 15", "https://www.irs.gov/publications/p15"],
    ["Social Security Administration", "https://www.ssa.gov/oact/cola/cbb.html"],
]


def _law(place: str, year: int, changed: dict) -> dict | None:
    if not (change := changed.get((place, "law", year))):
        return built_in("law")[place].get("years", {}).get(str(year))
    return change["figures"] | {"changed": {name: change[name] for name in ("source", "at", "user_id")}}


def describe(db: Connection, place: str, year: int) -> dict:
    """Everything known about one place in one year."""
    if place not in built_in("law") and place not in built_in("local"):
        raise InputError("There is no such place.")
    changed = load_changes(db)

    def topic(name: str, title: str, note: str = "", sources: list | None = None) -> dict:
        source = _source(place, name)
        own = source.get(str(year), {})
        change = changed.get((place, name, year))
        known = {int(each) for each, figures in source.items() if is_known(name, figures)}
        known |= {each for at, what, each in changed if (at, what) == (place, name)}
        earlier = max((each for each in known if each <= year), default=None)
        start = None
        if earlier is not None:
            start = changed[place, name, earlier]["figures"] if (place, name, earlier) in changed else source[str(earlier)]
        links = sources or own.get("sources") or ([own["source"]] if own.get("source") else [])
        return {
            "topic": name, "title": title, "note": own.get("note") or note, "missing": own.get("missing", []),
            "figures": change["figures"] if change else own if own and is_known(name, own) else None,
            "sources": [] if change else links,
            "changed": change and {"source": change["source"], "at": change["at"], "user_id": change["user_id"]},
            "used": earlier, "start": start,
        }  # fmt: skip

    if place in built_in("local"):
        about = built_in("local")[place]
        yearly = about.get("law", {}).get(str(year))
        return {
            "place": place, "name": about["name"], "state": about["state"], "year": year,
            "law": yearly and {"rates": yearly},
            "topics": [topic("local", f"{about['name']} tax", about.get("note", ""), about["sources"])],
        }  # fmt: skip
    about = built_in("law")[place]
    topics = []
    if place == "us":
        topics.append(topic("federal", "What employers withhold and pay", "", FEDERAL_SOURCES))
        if ("us", "reductions", year) in changed:
            topics.append(topic("reductions", "More federal unemployment tax with Form 940") | {"start": None})
    else:
        if not about.get("none"):
            topics.append(topic("withholding", "What to withhold from pay"))
        topics.append(topic("unemployment", "State unemployment, paid by the employer"))
        for code, program in built_in("programs").get(place, {}).items():
            topics.append(topic(f"program:{code}", program["name"], program.get("note", ""), program["sources"]))
    return {
        "place": place, "name": about["name"], "state": place, "year": year, "none": about.get("none", False),
        "law": _law(place, year, changed), "topics": topics,
    }  # fmt: skip
