"""Works out one paycheck. Nothing here reads or writes the database."""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from decimal import Decimal

from .federal import W4, ZERO, Year, cents, income_tax, supplemental_tax


@dataclass(frozen=True)
class Code:
    """A kind of pay."""

    name: str
    # The third digit of its ledger accounts, such as 601100 for regular wages of labor account 100.
    digit: int
    times: Decimal = Decimal(1)
    # Withheld at a flat rate instead of by Form W-4.
    supplemental: bool = False
    taxed: bool = True
    tip: bool = False


CODES = {
    "REG": Code("Regular", 1),
    "OT": Code("Overtime", 2, Decimal("1.5")),
    "DT": Code("Double time", 3, Decimal(2)),
    # What added pay, such as a night differential, adds to overtime. See paytypes.py.
    "+OT": Code("Overtime on added pay", 0),
    # The names of leave are in the database, where admins change them and add types.
    "PTO": Code("PTO", 4),
    "SICK": Code("Sick", 5),
    "HOL": Code("Holiday", 6),
    "SAL": Code("Salary", 7),
    "BONUS": Code("Bonus", 8, supplemental=True),
    "COMM": Code("Commission", 9, supplemental=True),
    # The difference that a raise makes to time that was paid already, or the other way round. The IRS counts the
    # first as supplemental wages (Publication 15, section 7). Both are posted when the pay changes.
    "RETRO": Code("Retro pay", 0, supplemental=True),
    "BACK": Code("Pay taken back", 0),
    # Tips that customers paid the company, by card for example, and tips that the employee already has.
    "TIPS": Code("Tips paid with the paycheck", 0, tip=True),
    "CTIPS": Code("Cash tips already received", 0, tip=True),
    "REIMB": Code("Expenses paid back", 0, taxed=False),
}
ON_ADDED = "+OT"
# The deduction that takes cash tips off again, because nobody has to pay them out.
TIPS_KEPT = "tips"
ADDITIONS = ("BONUS", "COMM", "TIPS", "CTIPS", "REIMB")
# A kind of leave that an admin added.
LEAVE = Code("Leave", 0)


def kind_of(code: str) -> Code:
    return CODES.get(code, LEAVE)


def adds_hours(code: str) -> bool:
    """Added pay is for hours that another line has already."""
    return not code.startswith("+")


def order_of(code: str) -> tuple[int, int, str]:
    """Where a kind of pay comes in a list. Pay types follow double time."""
    codes = list(CODES)
    if code in CODES:
        return codes.index(code), 1, code
    return (codes.index(ON_ADDED), 0, code) if code[0] in "+*" else (len(codes), 0, code)


# Which taxes a deduction lowers: those on income, and Social Security, Medicare and unemployment.
PLAN_KINDS = {
    "401k": ("401(k), before tax", True, False),
    "health": ("Medical, dental or vision, before tax", True, True),
    "fsa": ("Health FSA, before tax", True, True),
    "dcfsa": ("Dependent care FSA, before tax", True, True),
    "hsa": ("Health savings account, before tax", True, True),
    "roth": ("Roth 401(k)", False, False),
    "after_tax": ("After tax, such as life insurance or a garnishment", False, False),
}
RETIREMENT = ("401k", "roth")
# Before Social Security and Medicare too. For state taxes they all count as health plans, except the HSA.
CAFETERIA = ("health", "fsa", "dcfsa", "hsa")
# Limits of the law, by the name in Year. Those for dependent care and HSAs count what the employer puts in too.
YEAR_LIMITS = {"fsa": "fsa_limit", "dcfsa": "dependent_care_limit", "hsa": "hsa_family_limit"}

TAX_NAMES = {
    "fit": "Federal income tax",
    "ss": "Social Security",
    "medicare": "Medicare",
    "medicare_extra": "Additional Medicare",
    "futa": "Federal unemployment",
}


@dataclass(frozen=True)
class Line:
    part: str
    code: str
    name: str
    amount: Decimal
    base: Decimal | None = None
    labor_id: int | None = None
    minutes: int | None = None
    rate: Decimal | None = None
    accrued: bool = False
    memo: str = ""
    # The part that is qualified overtime compensation, and the occupation that tips were for.
    premium: Decimal = ZERO
    tip_code: str = ""


@dataclass(frozen=True)
class Enrollment:
    plan_id: int
    name: str
    kind: str
    employee_unit: str = "amount"
    employee_value: Decimal = ZERO
    employer_unit: str = "amount"
    employer_value: Decimal = ZERO
    match_cap: Decimal = ZERO
    annual_limit: Decimal | None = None

    @property
    def code(self) -> str:
        return f"plan:{self.plan_id}"


@dataclass(frozen=True)
class LocalTax:
    """A tax that an admin added, with one rate."""

    id: int
    name: str
    payer: str
    base: str
    percent: Decimal
    wage_cap: Decimal | None = None

    @property
    def code(self) -> str:
        return f"tax:{self.id}"


@dataclass
class Paycheck:
    lines: list[Line] = field(default_factory=list)
    # Something to know, and something that has to be fixed first.
    notes: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    # What concerns everyone in the same place, such as a rate that isn't published yet.
    warnings: list[str] = field(default_factory=list)

    def total(self, *parts: str) -> Decimal:
        return sum((line.amount for line in self.lines if line.part in parts), ZERO)

    @property
    def gross(self) -> Decimal:
        return self.total("pay")

    @property
    def net(self) -> Decimal:
        return self.gross - self.total("deduction", "tax")


# What earlier paychecks of the year add up to: (part, code) to the wages and the amount.
Before = Mapping[tuple[str, str], tuple[Decimal, Decimal]]


def work_out(
    year: Year,
    periods: int,
    w4: W4,
    pay: Iterable[Line],
    enrollments: Iterable[Enrollment],
    taxes: Iterable[LocalTax],
    before: Before,
    regular: bool = True,
    places: Callable[..., tuple[list[Line], list[str]]] | None = None,
) -> Paycheck:
    """places works out the state and local taxes. regular is False for a bonus run, which leaves out deductions of a fixed amount per paycheck."""
    check = Paycheck(list(pay))
    enrollments = list(enrollments)

    def base_before(part: str, code: str) -> Decimal:
        return before.get((part, code), (ZERO, ZERO))[0]

    def amount_before(part: str, code: str) -> Decimal:
        return before.get((part, code), (ZERO, ZERO))[1]

    taxed = sum((line.amount for line in check.lines if kind_of(line.code).taxed), ZERO)
    tips = sum((line.amount for line in check.lines if kind_of(line.code).tip), ZERO)
    kept = sum((line.amount for line in check.lines if line.code == "CTIPS"), ZERO)
    # What deductions can come from. Cash tips are taxed, but aren't here to pay with.
    money = taxed - kept
    supplemental = sum((line.amount for line in check.lines if kind_of(line.code).supplemental), ZERO)
    if taxed < 0 or money < 0:
        # A correction can take off more than the pay it comes with. There is nothing to work taxes out on then.
        check.problems.append(
            f"Corrected hours take off ${-money:,.2f} more than this pay. Add pay, or leave them out, "
            "and a later pay run takes it off."
        )
        return check
    if kept:
        check.lines.append(Line("deduction", TIPS_KEPT, "Cash tips already received", kept))
    retirement_left = max(
        year.retirement_limit
        - sum((amount_before("deduction", item.code) for item in enrollments if item.kind in RETIREMENT), ZERO),
        ZERO,
    )
    took: dict[int, Decimal] = {}

    def take(item: Enrollment, most: Decimal) -> Decimal:
        """Add what an employee puts into a plan, up to its limit for the year and what is left of the pay."""
        nonlocal retirement_left
        if item.employee_unit == "percent":
            wanted = cents(taxed * item.employee_value / 100)
        else:
            wanted = item.employee_value if regular else ZERO
        allowed = wanted
        if item.annual_limit is not None:
            allowed = min(allowed, max(item.annual_limit - amount_before("deduction", item.code), ZERO))
        elif item.kind in RETIREMENT:
            allowed = min(allowed, retirement_left)
        elif item.kind in YEAR_LIMITS:
            used = amount_before("deduction", item.code)
            if item.kind != "fsa":
                now = item.employer_value if item.employer_unit == "amount" and regular else ZERO
                used += amount_before("contribution", item.code) + now
            allowed = min(allowed, max(getattr(year, YEAR_LIMITS[item.kind]) - used, ZERO))
        if allowed < wanted:
            check.notes.append(f"{item.name} reached its limit for the year.")
        amount = max(min(allowed, most), ZERO)
        if amount < allowed:
            check.notes.append(f"{item.name} is ${allowed - amount:,.2f} short, because the pay doesn't cover it.")
        if item.kind in RETIREMENT:
            retirement_left -= amount
        took[item.plan_id] = amount
        if amount:
            check.lines.append(Line("deduction", item.code, item.name, amount))
        return amount

    # Before tax
    fica_wages = taxed
    put = {"health": ZERO, "hsa": ZERO, "401k": ZERO}
    for item in enrollments:
        if item.kind in CAFETERIA:
            amount = take(item, min(fica_wages, money))
            fica_wages -= amount
            money -= amount
            put["hsa" if item.kind == "hsa" else "health"] += amount
    income_wages = fica_wages
    for item in enrollments:
        if item.kind == "401k":
            amount = take(item, min(income_wages, money))
            income_wages -= amount
            money -= amount
            put["401k"] += amount

    # Taxes
    def add_tax(part: str, code: str, name: str, base: Decimal, percent: Decimal) -> None:
        if base > 0:
            check.lines.append(Line(part, code, name, cents(base * percent), base))

    def under(cap: Decimal | None, part: str, code: str, wages: Decimal) -> Decimal:
        return wages if cap is None else min(wages, max(cap - base_before(part, code), ZERO))

    ordinary_tax = tax_on_tips = ZERO
    if income_wages > 0:
        # Deductions come off ordinary pay first.
        flat = min(supplemental, income_wages)
        flat_before = sum((amount_before("pay", code) for code, kind in CODES.items() if kind.supplemental), ZERO)
        ordinary_tax = income_tax(year, w4, income_wages - flat, periods)
        if tips:
            tax_on_tips = ordinary_tax - income_tax(year, w4, max(income_wages - flat - tips, ZERO), periods)
        withheld = ordinary_tax + supplemental_tax(year, w4, flat, flat_before)
        check.lines.append(Line("tax", "fit", TAX_NAMES["fit"], withheld, income_wages))
    for part in ("tax", "employer_tax"):
        wages = under(year.social_security_cap, part, "ss", fica_wages)
        add_tax(part, "ss", TAX_NAMES["ss"], wages, year.social_security)
        add_tax(part, "medicare", TAX_NAMES["medicare"], fica_wages, year.medicare)
    over = base_before("tax", "medicare") + fica_wages - year.extra_medicare_from
    add_tax("tax", "medicare_extra", TAX_NAMES["medicare_extra"], min(max(over, ZERO), fica_wages), year.extra_medicare)
    wages = under(year.unemployment_cap, "employer_tax", "futa", fica_wages)
    add_tax("employer_tax", "futa", TAX_NAMES["futa"], wages, year.unemployment)
    if places and taxed > 0:
        lines, check.warnings = places(
            gross=taxed, health=put["health"], hsa=put["hsa"], retirement=put["401k"], supplemental=supplemental,
            federal_tax=max(ordinary_tax - w4.extra, ZERO),
        )  # fmt: skip
        check.lines += lines
    for tax in taxes:
        part = "tax" if tax.payer == "employee" else "employer_tax"
        wages = under(tax.wage_cap, part, tax.code, income_wages if tax.base == "income" else fica_wages)
        add_tax(part, tax.code, tax.name, wages, tax.percent / 100)

    if kept:
        _tax_from_what_is_there(check, check.net - (check.gross - taxed), tips, taxed, tax_on_tips)
    _collect_late(check, check.net - (check.gross - taxed), before)

    # After tax
    for item in enrollments:
        if item.kind in ("roth", "after_tax"):
            take(item, check.net - (check.gross - taxed))

    # What the employer adds
    for item in enrollments:
        if item.employer_unit == "amount":
            added = item.employer_value if regular else ZERO
        elif item.employer_unit == "percent":
            added = cents(taxed * item.employer_value / 100)
        else:
            matched = min(took[item.plan_id], taxed * item.match_cap / 100)
            added = cents(matched * item.employer_value / 100)
        if added:
            check.lines.append(Line("contribution", item.code, item.name, added))

    if check.net < 0:
        check.problems.append("Deductions and taxes are more than the pay.")
    return check


def _change(check: Paycheck, code: str, by: Decimal) -> None:
    for place, line in enumerate(check.lines):
        if line.part == "tax" and line.code == code:
            check.lines[place] = replace(line, amount=line.amount + by)


def _tax_from_what_is_there(check: Paycheck, left: Decimal, tips: Decimal, taxed: Decimal, tax_on_tips: Decimal) -> None:
    """Withhold less when the pay doesn't cover the taxes on cash tips.

    Taxes on wages come first, then Social Security and Medicare on tips, then income tax on tips.
    Social Security and Medicare that couldn't be withheld show as the difference to the employer's half.
    """
    share = tips / taxed
    lines = [line for line in check.lines if line.part == "tax"]
    most = [(line, tax_on_tips) for line in lines if line.code == "fit"]
    most += [(line, line.amount * share) for line in lines if line.code.endswith(":income") or line.code.startswith("local:")]
    for code in ("medicare", "ss"):
        on_wages = sum((line.base for line in lines if line.code == "medicare"), ZERO) - tips
        for line in lines:
            if line.code == code:
                on_tips = min(max(line.base - on_wages, ZERO), tips)
                most.append((line, line.amount * on_tips / line.base))
    owed = ZERO
    for line, part in most:
        less = min(-left, cents(part), line.amount)
        if less > 0:
            _change(check, line.code, -less)
            left += less
            owed += less if line.code in ("ss", "medicare") else ZERO
    if owed:
        check.notes.append(
            f"The pay doesn't cover ${owed:,.2f} of Social Security and Medicare on tips. Later paychecks of the year make up for it."
        )


def _collect_late(check: Paycheck, left: Decimal, before: Before) -> None:
    """Withhold the Social Security and Medicare on tips that earlier paychecks of the year couldn't."""
    for code in ("ss", "medicare"):
        paid = before.get(("tax", code), (ZERO, ZERO))[1]
        late = before.get(("employer_tax", code), (ZERO, ZERO))[1] - paid
        more = min(late, left)
        if more > 0 and any(line.part == "tax" and line.code == code for line in check.lines):
            _change(check, code, more)
            left -= more
            check.notes.append(f"Includes ${more:,.2f} of {TAX_NAMES[code]} on tips from earlier paychecks.")
