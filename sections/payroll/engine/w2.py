"""Form W-2, worked out from the finished paychecks of a year.

The form is worked out again each time an admin looks at it, until it is issued. Then the
employee sees it as it was issued, also when a pay run changes later. An admin sees that it
differs and can issue it again.

Rules: https://www.irs.gov/instructions/iw2w3, and Publication 1141 for copies that an
employer prints itself.
"""

import re
from datetime import date
from decimal import Decimal

from psycopg import Connection
from psycopg.types.json import Jsonb

from orinwon.pages import InputError
from sections.accounting.ledger.routes import tidy

from . import numbers
from .federal import YEARS, find_year
from .paycheck import RETIREMENT, kind_of
from .people import NOT_LISTED, STATES, find_employee, load_employees
from .places import built_in, state_name, tax_name

ZERO = Decimal(0)
# From 2026, tips and the overtime premium have codes in box 12, and box 14 has two parts.
SPLIT_BOX_14 = 2026
# The deductions for tips and overtime are for these years.
DEDUCTIBLE = range(2025, 2029)
BOXES = {
    "1": "Wages, tips, other compensation", "2": "Federal income tax withheld",
    "3": "Social security wages", "4": "Social security tax withheld",
    "5": "Medicare wages and tips", "6": "Medicare tax withheld",
    "7": "Social security tips", "8": "Allocated tips",
    "10": "Dependent care benefits", "11": "Nonqualified plans",
}  # fmt: skip
# What an admin can add by hand, because it isn't on paychecks. None of it changes boxes 1 to 6.
ENTRIES = {
    "8": "8, allocated tips",
    "10": "10, dependent care benefits",
    "11": "11, nonqualified plans",
    "12DD": "12 DD, cost of employer-sponsored health coverage",
    "12FF": "12 FF, small employer health reimbursement",
    "12J": "12 J, nontaxable sick pay",
    "12TA": "12 TA, employer contributions to a Trump account",
    "14": "14, other",
}


# The employer


def employer(db: Connection) -> dict:
    row = db.execute("SELECT name, ein, address, full_ssn FROM pay_employer").fetchone()
    company = db.execute("SELECT company FROM ledger_settings").fetchone()["company"]
    states = {row["state"]: row["number"] for row in db.execute("SELECT * FROM pay_state_ids ORDER BY state")}
    return row | {"name": row["name"] or company, "states": states}


def save_employer(db: Connection, name: str, ein: str, address: str, states: dict[str, str], full_ssn: bool) -> None:
    ein = ein.strip()
    if re.fullmatch(r"[0-9]{9}", ein):
        ein = f"{ein[:2]}-{ein[2:]}"
    if ein and not re.fullmatch(r"[0-9]{2}-[0-9]{7}", ein):
        raise InputError("Enter the employer identification number as 12-3456789.")
    if any(state not in STATES for state in states):
        raise InputError("Choose a state.")
    db.execute(
        "UPDATE pay_employer SET name = %s, ein = %s, address = %s, full_ssn = %s",
        (" ".join(name.split()), ein, address.strip(), full_ssn),
    )
    db.execute("DELETE FROM pay_state_ids")
    for state, number in states.items():
        if number.strip():
            db.execute("INSERT INTO pay_state_ids (state, number) VALUES (%s, %s)", (state, " ".join(number.split())))


# Working it out


def years(db: Connection) -> list[int]:
    """Those with finished pay runs, newest first."""
    rows = db.execute("SELECT DISTINCT extract(year FROM pay_day)::int AS year FROM pay_runs WHERE status = 'final'")
    return sorted((row["year"] for row in rows), reverse=True)


class Sums:
    """What one person's paychecks of a year add up to."""

    def __init__(self) -> None:
        self.base: dict[tuple[str, str], Decimal] = {}
        self.amount: dict[tuple[str, str], Decimal] = {}
        self.plans: dict[str, Decimal] = {}
        self.names: dict[str, tuple[str, str, str]] = {}
        self.tips: dict[str, Decimal] = {}
        self.social_security_tips = self.premium = self.coverage = ZERO

    def add_check(self, lines: list[dict]) -> None:
        tips, base = ZERO, {"ss": ZERO, "medicare": ZERO}
        for line in lines:
            key = (line["part"], line["code"])
            self.base[key] = self.base.get(key, ZERO) + (line["base"] or ZERO)
            self.amount[key] = self.amount.get(key, ZERO) + line["amount"]
            if line["part"] == "pay":
                self.premium += line["premium"]
                if kind_of(line["code"]).tip:
                    tips += line["amount"]
                    self.tips[line["tip_code"]] = self.tips.get(line["tip_code"], ZERO) + line["amount"]
            if line["part"] == "tax" and line["code"] in base:
                base[line["code"]] += line["base"]
            if line["kind"]:
                own = line["part"] == "deduction"
                kind = line["kind"] if own else f"{line['kind']}+"
                self.plans[kind] = self.plans.get(kind, ZERO) + line["amount"]
                self.coverage += line["amount"] if line["on_w2"] else ZERO
            if line["tax_base"]:
                self.names[line["code"]] = (line["tax_name"], line["tax_state"], line["tax_base"])
        # Where the limit for the year is reached halfway, wages come before tips.
        self.social_security_tips += min(tips, max(base["ss"] - (base["medicare"] - tips), ZERO))

    def tax(self, *codes: str) -> Decimal:
        return sum((self.amount.get(("tax", code), ZERO) for code in codes), ZERO)

    def uncollected(self, code: str) -> Decimal:
        return self.amount.get(("employer_tax", code), ZERO) - self.tax(code)


def _load(db: Connection, year: int) -> dict[int, Sums]:
    checks: dict[tuple[int, int], list[dict]] = {}
    for row in db.execute(
        """
        SELECT employee_id, check_id, part, code, pay_check_lines.base, amount, premium, tip_code, pay_plans.kind, on_w2,
               pay_taxes.name AS tax_name, pay_taxes.state AS tax_state, pay_taxes.base AS tax_base
        FROM pay_check_lines
        JOIN pay_checks ON pay_checks.id = check_id
        JOIN pay_runs ON pay_runs.id = run_id
        LEFT JOIN pay_plans ON code = 'plan:' || pay_plans.id
        LEFT JOIN pay_taxes ON code = 'tax:' || pay_taxes.id
        WHERE status = 'final' AND extract(year FROM pay_day) = %s ORDER BY pay_check_lines.id
        """,
        (year,),
    ):
        checks.setdefault((row["employee_id"], row["check_id"]), []).append(row)
    found: dict[int, Sums] = {}
    for (employee_id, _), lines in checks.items():
        found.setdefault(employee_id, Sums()).add_check(lines)
    return found


def _tip_codes(tips: dict[str, Decimal]) -> list[str]:
    """Up to two. Tips in an occupation that isn't on the list always have to show."""
    codes = sorted((code for code in tips if code and code != NOT_LISTED), key=lambda code: -tips[code])
    if NOT_LISTED in tips:
        return [*codes[:1], NOT_LISTED]
    return codes[:2]


def _form(year: int, employee: dict, sums: Sums, company: dict, entries: list[dict]) -> dict:
    boxes = {
        "1": sums.base.get(("tax", "fit"), ZERO), "2": sums.tax("fit"),
        "3": sums.base.get(("tax", "ss"), ZERO) - sums.social_security_tips, "4": sums.tax("ss"),
        "5": sums.base.get(("tax", "medicare"), ZERO), "6": sums.tax("medicare", "medicare_extra"),
        "7": sums.social_security_tips, "10": sums.plans.get("dcfsa", ZERO) + sums.plans.get("dcfsa+", ZERO),
    }  # fmt: skip
    plans, tips = sums.plans, sum(sums.tips.values(), ZERO)
    coded = {
        "A": sums.uncollected("ss"), "B": sums.uncollected("medicare"),
        "D": plans.get("401k", ZERO), "W": plans.get("hsa", ZERO) + plans.get("hsa+", ZERO), "AA": plans.get("roth", ZERO),
        "DD": sums.coverage,
    }  # fmt: skip
    other = []
    if year >= SPLIT_BOX_14 and year in DEDUCTIBLE:
        coded |= {"TP": tips, "TT": sums.premium}
    elif year in DEDUCTIBLE:
        # 2025 has no codes yet, but employees need the amounts for the same deductions.
        other += [("Qualified overtime", sums.premium), ("Cash tips reported", tips)]
    states, places = {}, []
    for (part, code), amount in sums.amount.items():
        kind, _, rest = code.partition(":")
        if part != "tax" or not rest:
            continue
        base = sums.base[part, code]
        if kind == "state":
            state, what = rest.split(":")
            if what == "income":
                states[state.upper()] = (base, amount)
            else:
                other.append((tax_name(code), amount))
        elif kind == "local":
            about = built_in("local")[rest]
            places.append((about["state"].upper(), about["name"], base, amount))
        else:
            name, state, on = sums.names.get(code, ("Tax", "", "fica"))
            # A tax on income that an admin added is one of a city, and one on Social Security wages is a state program.
            if on == "income":
                places.append((state, name, base, amount))
            else:
                other.append((name, amount))
    for entry in entries:
        box, amount = entry["box"], entry["amount"]
        if box.startswith("12"):
            coded[box[2:]] = coded.get(box[2:], ZERO) + amount
        elif box == "14":
            other.append((entry["label"], amount))
        else:
            boxes[box] = boxes.get(box, ZERO) + amount
    rows = []
    for state in sorted(states.keys() | {state for state, *_ in places}):
        wages, tax = states.get(state, (None, None))
        cities = [city for city in places if city[0] == state] or [None]
        for number, city in enumerate(cities):
            row = {"state": state, "id": company["states"].get(state, "")} if number == 0 else {"state": "", "id": ""}
            row |= {"wages": wages if number == 0 else None, "tax": tax if number == 0 else None}
            row |= {"local_wages": city[2], "local_tax": city[3], "locality": city[1]} if city else {}
            rows.append(row)
    return tidy({
        "year": year,
        "employer": {name: company[name] for name in ("name", "ein", "address")},
        "employee": {
            "id": employee["id"], "number": employee["number"], "name": employee["name"],
            "ssn": numbers.masked(employee["ssn_last4"]), "address": employee["address"],
        },
        "boxes": {box: amount for box, amount in boxes.items() if amount},
        "box12": [{"code": code, "amount": amount} for code, amount in coded.items() if amount > 0],
        "retirement": any(plans.get(f"{kind}{by}", ZERO) for kind in RETIREMENT for by in ("", "+")),
        "box14": [{"label": label, "amount": amount} for label, amount in other if amount],
        "tip_codes": _tip_codes(sums.tips) if year >= SPLIT_BOX_14 and tips else [],
        "states": rows,
    })  # fmt: skip


def _entries(db: Connection, year: int) -> dict[int, list[dict]]:
    found: dict[int, list[dict]] = {}
    for row in db.execute("SELECT id, employee_id, box, label, amount FROM pay_w2_entries WHERE year = %s ORDER BY id", (year,)):
        found.setdefault(row.pop("employee_id"), []).append(row)
    return found


def _forms(db: Connection, year: int) -> dict[int, dict]:
    employees, company, entries = load_employees(db), employer(db), _entries(db, year)
    return {
        id: _form(year, employees[id], sums, company, entries.get(id, []))
        for id, sums in sorted(_load(db, year).items(), key=lambda item: employees[item[0]]["name"])
    }


def problems_of(form: dict) -> list[str]:
    """What an admin has to fill in before a W-2 can be issued."""
    problems = []
    if not form["employer"]["ein"]:
        problems.append("The employer identification number is missing.")
    if not form["employer"]["address"]:
        problems.append("The employer's address is missing.")
    if not form["employee"]["ssn"]:
        problems.append("The Social Security number is missing.")
    if not form["employee"]["address"]:
        problems.append("The employee's address is missing.")
    for row in form["states"]:
        if row["state"] and row["wages"] is not None and not row["id"]:
            problems.append(f"The employer's state ID number for {state_name(row['state'])} is missing.")
    return problems


# Issuing it


def _issued(db: Connection, year: int, employee_id: int | None = None) -> dict[int, dict]:
    """The newest W-2 that each employee was given."""
    rows = db.execute(
        """
        SELECT DISTINCT ON (employee_id) * FROM pay_w2s
        WHERE year = %(year)s AND (%(employee)s::int IS NULL OR employee_id = %(employee)s) ORDER BY employee_id, id DESC
        """,
        {"year": year, "employee": employee_id},
    )
    return {row["employee_id"]: row for row in rows}


def _mark(before: dict | None, form: dict) -> str:
    """What has to be on a W-2 that takes the place of an earlier one."""
    if not before:
        return ""
    if before["form"] == form:
        return before["mark"]
    moved = before["form"] | {"employee": before["form"]["employee"] | {"address": form["employee"]["address"]}}
    return "REISSUED STATEMENT" if moved == form else "CORRECTED"


def _status(before: dict | None, form: dict) -> str:
    if not before or before["withdrawn"]:
        return "draft"
    return "issued" if before["form"] == form else "changed"


def issue(db: Connection, user_id: int, year: int, employee_ids: list[int]) -> int:
    find_year(year)
    forms, before = _forms(db, year), _issued(db, year)
    count = 0
    for id in employee_ids:
        form = forms.get(id)
        if not form:
            raise InputError(f"Nobody paid them in {year}. Reload the page.")
        if problems := problems_of(form):
            raise InputError(f"{form['employee']['name']}: {problems[0]}")
        if _status(before.get(id), form) == "issued":
            continue
        db.execute(
            "INSERT INTO pay_w2s (employee_id, year, form, mark, user_id) VALUES (%s, %s, %s, %s, %s)",
            (id, year, Jsonb(form), _mark(before.get(id), form), user_id),
        )
        count += 1
    return count


def withdraw(db: Connection, year: int, employee_id: int) -> None:
    """Hide it from the employee again. The record of it stays."""
    before = _issued(db, year, employee_id).get(employee_id)
    if not before or before["withdrawn"]:
        raise InputError("That W-2 isn't issued.")
    db.execute("UPDATE pay_w2s SET withdrawn = true WHERE id = %s", (before["id"],))


def add_entry(db: Connection, user_id: int, year: int, employee_id: int, box: str, label: str, amount: Decimal) -> None:
    find_employee(db, employee_id)
    label = " ".join(label.split())
    if box not in ENTRIES:
        raise InputError("Choose a box.")
    if box == "12TA" and year < 2026:
        raise InputError("Trump accounts start in 2026.")
    if not 0 < amount <= 10_000_000:
        raise InputError("Enter an amount above zero.")
    if box == "14" and not label:
        raise InputError("Say what the amount in box 14 is, such as Union dues.")
    db.execute(
        "INSERT INTO pay_w2_entries (employee_id, year, box, label, amount, user_id) VALUES (%s, %s, %s, %s, %s, %s)",
        (employee_id, year, box, label if box == "14" else "", amount, user_id),
    )


def delete_entry(db: Connection, year: int, employee_id: int, id: int) -> None:
    db.execute("DELETE FROM pay_w2_entries WHERE id = %s AND employee_id = %s AND year = %s", (id, employee_id, year))


def choose(db: Connection, employee_id: int, online: bool) -> None:
    """Whether someone agrees to get their W-2 here instead of on paper."""
    db.execute("UPDATE pay_employees SET w2_online = %s, w2_chosen = now() WHERE id = %s", (online, employee_id))


# What the screens show


def overview(db: Connection, year: int, today: date) -> dict:
    forms, before, employees = _forms(db, year), _issued(db, year), load_employees(db)
    rows = [
        {
            "employee_id": id, "form": form, "status": _status(before.get(id), form), "problems": problems_of(form),
            "at": before[id]["at"] if id in before else None, "online": employees[id]["w2_online"],
        }
        for id, form in forms.items()
    ]  # fmt: skip
    warnings = []
    if today <= date(year, 12, 31):
        warnings.append(f"{year} isn't over yet. Pay runs that are finished later still change these forms.")
    drafts = db.execute(
        "SELECT number FROM pay_runs WHERE status = 'draft' AND extract(year FROM pay_day) = %s ORDER BY number", (year,)
    ).fetchall()
    if drafts:
        one = len(drafts) == 1
        names = " and ".join(f"PR{row['number']}" for row in drafts)
        warnings.append(f"{names} {'is' if one else 'are'} still a draft with a pay day in {year}, so {'it isn' if one else 'they aren'}'t counted.")
    unknown = {row["employee_id"] for row in db.execute(
        """
        SELECT DISTINCT employee_id FROM pay_check_lines JOIN pay_checks ON pay_checks.id = check_id
        JOIN pay_runs ON pay_runs.id = run_id
        WHERE status = 'final' AND part = 'pay' AND code IN ('OT', 'DT') AND extract(year FROM pay_day) = %s
        GROUP BY employee_id HAVING sum(premium) = 0
        """,
        (year,),
    )}  # fmt: skip
    for id in unknown & forms.keys():
        if year in DEDUCTIBLE:
            warnings.append(
                f"{employees[id]['name']} has overtime, but none that federal law requires. "
                "That is right for daily overtime in weeks of up to 40 hours, or for someone exempt."
            )
    if names := numbers.without_full(db, list(forms)):
        warnings.append(f"Copy A needs full Social Security numbers. Only the last four digits, or none, are on file for {', '.join(names)}.")
    used = {row["state"] for form in forms.values() for row in form["states"] if row["state"] and row["wages"] is not None}
    company = employer(db)
    return {
        "year": year, "years": years(db), "rows": rows, "warnings": warnings, "employer": company,
        "states": [{"state": state, "name": state_name(state)} for state in sorted(used | company["states"].keys())],
        "totals": totals(list(forms.values())),
        "due": date(year + 1, 1, 31) if date(year + 1, 1, 31).weekday() < 5 else _next_monday(date(year + 1, 1, 31)),
    }  # fmt: skip


def _next_monday(day: date) -> date:
    return date.fromordinal(day.toordinal() + 7 - day.weekday())


def totals(forms: list[dict]) -> dict:
    """What Form W-3 adds up. Amounts are rounded, because they are sums of JSON numbers."""
    def add(numbers) -> float:
        return round(sum(numbers), 2)

    codes = list(dict.fromkeys(item["code"] for form in forms for item in form["box12"]))
    return {
        "count": len(forms),
        "boxes": {box: add(form["boxes"].get(box, 0) for form in forms) for box in BOXES},
        "box12": [
            {"code": code, "amount": add(item["amount"] for form in forms for item in form["box12"] if item["code"] == code)}
            for code in codes
        ],
        "state_tax": add(row["tax"] or 0 for form in forms for row in form["states"]),
        "local_tax": add(row.get("local_tax") or 0 for form in forms for row in form["states"]),
    }


def details(db: Connection, year: int, employee_id: int, names: dict[int, str]) -> dict | None:
    """One W-2 for an admin: the form as it is now, and the one that was issued."""
    form = _forms(db, year).get(employee_id)
    before = _issued(db, year, employee_id).get(employee_id)
    if not form and not before:
        return None
    given = before and not before["withdrawn"]
    return _limits(year) | {
        "form": form or before["form"],
        "status": _status(before, form) if form else "changed" if given else "draft",
        "mark": _mark(before, form) if form else before["mark"],
        "issued": {"form": before["form"], "mark": before["mark"], "at": before["at"],
                   "who": names.get(before["user_id"], "Someone who has left")} if given else None,
        "problems": problems_of(form) if form else [f"Nothing in {year} is paid any more. Take the W-2 back."],
        "entries": _entries(db, year).get(employee_id, []),
        "boxes": {
            key: "14a, other" if key == "14" and year >= SPLIT_BOX_14 else name
            for key, name in ENTRIES.items()
            if key != "12TA" or year >= 2026
        },
    }  # fmt: skip


def _limits(year: int) -> dict:
    """Numbers of the year that the notices for employees name."""
    about = YEARS[year]
    return {
        "most_social_security": (about.social_security_cap * about.social_security).quantize(Decimal("0.01")),
        "extra_medicare_from": about.extra_medicare_from,
        "deferral_limit": about.retirement_limit,
        "tip_names": tip_names(),
    }


def tip_names() -> dict[str, str]:
    return built_in("tipped")["codes"]


def mine(db: Connection, employee_id: int) -> dict:
    rows = db.execute(
        """
        SELECT DISTINCT ON (year) year, at, mark, withdrawn FROM pay_w2s WHERE employee_id = %s ORDER BY year DESC, id DESC
        """,
        (employee_id,),
    ).fetchall()
    chosen = db.execute("SELECT w2_online, w2_chosen FROM pay_employees WHERE id = %s", (employee_id,)).fetchone()
    return {
        "online": chosen["w2_online"], "chosen": chosen["w2_chosen"],
        "rows": [{name: row[name] for name in ("year", "at", "mark")} for row in rows if not row["withdrawn"]],
    }  # fmt: skip


def given(db: Connection, year: int, employee_id: int) -> dict | None:
    """What the employee sees: only a W-2 that was issued to them."""
    before = _issued(db, year, employee_id).get(employee_id)
    if not before or before["withdrawn"] or year not in YEARS:
        return None
    return _limits(year) | {"issued": {name: before[name] for name in ("form", "mark", "at")}}


def table(db: Connection, year: int, full: dict[int, str]) -> tuple[list[str], list[tuple[list, int, bool]]]:
    """Every W-2 as one row, to enter them with the Social Security Administration. full has numbers to show unmasked."""
    forms = list(_forms(db, year).values())
    codes = sorted({item["code"] for form in forms for item in form["box12"]}, key=lambda code: (len(code), code))
    boxes = [box for box in BOXES if box not in ("8", "10", "11") or any(box in form["boxes"] for form in forms)]
    most = max((len(form["states"]) for form in forms), default=0)
    fourteen = "14a" if year >= SPLIT_BOX_14 else "14"
    header = ["Employee", "Number", "Social Security number", "Address", *(f"{box} {BOXES[box]}" for box in boxes)]
    header += [*(f"12 {code}" for code in codes), "13 Retirement plan", f"{fourteen} Other"]
    header += ["14b Occupation codes"] if year >= SPLIT_BOX_14 else []
    for number in range(1, most + 1):
        names = ("15 State", "15 State ID", "16 State wages", "17 State tax", "18 Local wages", "19 Local tax", "20 Locality")
        header += [f"{name}{f' ({number})' if most > 1 else ''}" for name in names]

    def money(value: float | None) -> Decimal | None:
        return None if value is None else Decimal(str(value))

    rows = []
    for form in forms:
        person, coded = form["employee"], {item["code"]: item["amount"] for item in form["box12"]}
        row = [person["name"], str(person["number"]), full.get(person["id"], person["ssn"]), person["address"]]
        row += [money(form["boxes"].get(box, 0)) for box in boxes]
        row += [money(coded.get(code)) for code in codes]
        row += ["Yes" if form["retirement"] else "", "; ".join(f"{item['label']} {item['amount']:.2f}" for item in form["box14"])]
        row += [" ".join(form["tip_codes"])] if year >= SPLIT_BOX_14 else []
        for state in form["states"]:
            row += [state["state"], state["id"], money(state["wages"]), money(state["tax"]), money(state.get("local_wages")),
                    money(state.get("local_tax")), state.get("locality", "")]  # fmt: skip
        rows.append((row + [None] * (len(header) - len(row)), 0, False))
    return header, rows
