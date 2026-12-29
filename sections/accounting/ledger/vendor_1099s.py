"""Vendors' 1099s: who gets one, what is in each box, and the forms as they were issued.

What counts is what was paid during the year, by the day of each bill payment. A payment is spread
over the lines of the bills it paid, and each line goes in a box by its account or its vendor.
Payments by credit card don't count, because the card company reports those on Form 1099-K.
"""

import re
from collections import defaultdict
from datetime import date
from decimal import Decimal

from psycopg import Connection
from psycopg.types.json import Jsonb

from orinwon.addresses import STATES, split_address
from orinwon.pages import InputError
from orinwon.vault import Vault

from . import parties
from .books import ZERO, cents, label
from .rules_1099 import (
    CLASSES, CORPORATIONS, FIRST, FOR_CORPORATIONS, GENERAL, LAST, MISC, NAMES, NEC, PAID_FOR, WITHHOLDING, YEARS,
    Box, boxes, due, notes, online_from,
)  # fmt: skip

# Never on a 1099.
NONE = "none"
# Accounts whose bills are pay for something, unless Setup says otherwise. Others are things bought to keep or to sell.
COSTS = ("expense", "cost_of_sales", "other_expense")
PLACE = ("street", "room", "city", "state", "zip")
TIPS = {NEC: "tips", MISC: "misc_tips"}
NO_TAX = {
    "box": "", "name": "", "class": "", "attorney": False, "tin_kind": "ein", "tin_last4": "", "has_tin": False,
    "street": "", "room": "", "city": "", "state": "", "zip": "", "tip_code": "", "w9_day": None,
}  # fmt: skip


def check_year(year: int) -> None:
    if year not in YEARS:
        raise InputError(f"There are 1099 rules here for {FIRST} to {LAST}.")


# Taxpayer numbers


def masked(kind: str, last4: str) -> str:
    """As the IRS allows it on the copy for the vendor."""
    if not last4:
        return ""
    return f"XXX-XX-{last4}" if kind == "ssn" else f"XX-XXX{last4}"


def shown(kind: str, digits: str) -> str:
    return f"{digits[:3]}-{digits[3:5]}-{digits[5:]}" if kind == "ssn" else f"{digits[:2]}-{digits[2:]}"


def read_tin(kind: str, typed: str) -> str:
    digits = re.sub(r"[\s-]", "", typed)
    if not re.fullmatch(r"[0-9]{9}", digits):
        raise InputError("Enter all nine digits of the taxpayer number.")
    # An individual's number can start with 9, as taxpayer numbers for people without a Social Security number do.
    if len(set(digits)) == 1 or (kind == "ssn" and (digits[:3] in ("000", "666") or digits[5:] == "0000")):
        raise InputError("That isn't a valid taxpayer number. Check it against the W-9.")
    return digits


def full_numbers(db: Connection, vault: Vault) -> dict[int, str]:
    rows = db.execute("SELECT party_id, tin_kind, tin_encrypted FROM ledger_vendor_tax WHERE tin_encrypted IS NOT NULL")
    return {row["party_id"]: shown(row["tin_kind"], vault.decrypt(row["tin_encrypted"])) for row in rows}


# What is known about each vendor, and about the payer


def _check_place(place: dict[str, str]) -> None:
    if place["state"] and place["state"] not in STATES:
        raise InputError("Choose a state.")
    if place["zip"] and not re.fullmatch(r"[0-9]{5}(-[0-9]{4})?", place["zip"]):
        raise InputError("Enter the ZIP code as 12345 or 12345-6789.")


def _taxes(db: Connection, party_id: int | None = None) -> dict[int, dict]:
    rows = db.execute(
        """
        SELECT party.id, party.name AS party, party.address, tax.*, tax.tin_encrypted IS NOT NULL AS has_tin
        FROM ledger_parties AS party LEFT JOIN ledger_vendor_tax AS tax ON tax.party_id = party.id
        WHERE kind = 'vendor' AND (%(id)s::int IS NULL OR party.id = %(id)s)
        """,
        {"id": party_id},
    )
    found = {}
    for row in rows:
        kept = {key: row[key] if row["party_id"] else value for key, value in NO_TAX.items()}
        if not kept["street"]:
            # The address on the vendor is good enough when it can be told apart.
            kept |= split_address(row["address"]) or {}
        kept["tin"] = masked(kept["tin_kind"], kept.pop("tin_last4"))
        found[row["id"]] = kept | {"name": kept["name"] or row["party"]}
    return found


def tax_of(db: Connection, party_id: int) -> dict:
    parties.find(db, party_id, "vendor")
    return _taxes(db, party_id)[party_id]


def save_tax(db: Connection, vault: Vault, party_id: int, tin: str, **typed: object) -> None:
    """No number typed keeps the one that is there."""
    parties.find(db, party_id, "vendor")
    values = {key: value.strip() if isinstance(value, str) else value for key, value in typed.items()}
    if values["box"] not in ("", NONE, *PAID_FOR):
        raise InputError("Choose what you pay them for.")
    if values["class"] and values["class"] not in CLASSES:
        raise InputError("Choose what the W-9 says they are.")
    if values["tip_code"] and not re.fullmatch(r"[0-9]{3}", values["tip_code"]):
        raise InputError("A tipped occupation code has three digits.")
    _check_place(values)
    before = db.execute("SELECT tin_kind FROM ledger_vendor_tax WHERE party_id = %s", (party_id,)).fetchone()
    columns = ("party_id", *values)
    db.execute(
        f"INSERT INTO ledger_vendor_tax ({', '.join(columns)}) VALUES ({', '.join(['%s'] * len(columns))}) "
        f"ON CONFLICT (party_id) DO UPDATE SET {', '.join(f'{name} = excluded.{name}' for name in values)}",
        (party_id, *values.values()),
    )
    if tin.strip():
        digits = read_tin(values["tin_kind"], tin)
        db.execute(
            "UPDATE ledger_vendor_tax SET tin_last4 = %s, tin_encrypted = %s WHERE party_id = %s",
            (digits[-4:], vault.encrypt(digits), party_id),
        )
    elif before and before["tin_kind"] != values["tin_kind"]:
        # The same digits aren't a number of the other kind.
        db.execute("UPDATE ledger_vendor_tax SET tin_last4 = '', tin_encrypted = NULL WHERE party_id = %s", (party_id,))


def payer(db: Connection) -> dict:
    """Who the forms are from. The employer details in Payroll fill in what is empty."""
    row = db.execute("SELECT name, ein, street, room, city, state, zip, phone, states FROM ledger_1099_payer").fetchone()
    employer = db.execute("SELECT name, ein, address FROM pay_employer").fetchone() or {"name": "", "ein": "", "address": ""}
    company = db.execute("SELECT company FROM ledger_settings").fetchone()["company"]
    row |= {"name": row["name"] or employer["name"] or company, "ein": row["ein"] or employer["ein"]}
    return row if row["street"] else row | (split_address(employer["address"]) or {})


def save_payer(db: Connection, states: dict[str, str], **typed: str) -> None:
    values = {key: " ".join(value.split()) for key, value in typed.items()}
    ein = re.sub(r"[\s-]", "", values["ein"])
    if ein and not re.fullmatch(r"[0-9]{9}", ein):
        raise InputError("Enter the employer identification number as 12-3456789.")
    values["ein"] = shown("ein", ein) if ein else ""
    _check_place(values)
    if any(state not in STATES for state in states):
        raise InputError("Choose a state.")
    values["states"] = Jsonb({state: " ".join(number.split()) for state, number in sorted(states.items()) if number.strip()})
    db.execute(f"UPDATE ledger_1099_payer SET {', '.join(f'{name} = %s' for name in values)}", tuple(values.values()))


def accounts(db: Connection) -> dict[int, str]:
    return {row["account_id"]: row["box"] for row in db.execute("SELECT account_id, box FROM ledger_1099_accounts")}


def save_accounts(db: Connection, chosen: dict[int, str]) -> None:
    known = {row["id"] for row in db.execute("SELECT id FROM ledger_accounts")}
    if any(id not in known or box not in ("", NONE, *PAID_FOR) for id, box in chosen.items()):
        raise InputError("Choose an account and a box.")
    db.execute("DELETE FROM ledger_1099_accounts")
    for id, box in chosen.items():
        if box:
            db.execute("INSERT INTO ledger_1099_accounts (account_id, box) VALUES (%s, %s)", (id, box))


# What was paid


def _share(lines: list[dict], total: Decimal, paid: Decimal) -> list[Decimal]:
    """What each line of a bill got when `paid` of its total is paid. A bill paid in full comes out to the cent."""
    shares, so_far, given = [], ZERO, ZERO
    for line in lines:
        so_far += line["amount"]
        upto = cents(so_far * paid / total)
        shares.append(upto - given)
        given = upto
    return shares


def _payments(db: Connection, year: int, party_id: int | None = None) -> dict[int, list[dict]]:
    """Every line that a bill payment of the year paid, by vendor."""
    paid = db.execute(
        """
        SELECT payment.party_id, payment.id, payment.number, payment.day, document_id, ledger_applications.amount,
               account.type = 'credit_card' AS by_card
        FROM ledger_applications
        JOIN ledger_transactions AS payment ON payment.id = payment_id AND payment.kind = 'bill_payment' AND NOT voided
        JOIN ledger_lines AS line ON line.transaction_id = payment.id AND line.part = 'main'
        JOIN ledger_accounts AS account ON account.id = line.account_id
        WHERE (%(party)s::int IS NULL OR payment.party_id = %(party)s) AND payment.day <= %(last)s
          AND document_id IN (
              SELECT document_id FROM ledger_applications
              JOIN ledger_transactions ON ledger_transactions.id = payment_id AND NOT voided
              WHERE day BETWEEN %(first)s AND %(last)s
          )
        ORDER BY payment.day, payment.id
        """,
        {"party": party_id, "first": date(year, 1, 1), "last": date(year, 12, 31)},
    ).fetchall()
    bills: dict[int, dict] = {}
    rows = db.execute(
        """
        SELECT entry.id, entry.number, entry.total, line.account_id, line.amount, line.memo,
               account.number || ' ' || account.name AS account, account.type
        FROM ledger_transactions AS entry
        JOIN ledger_lines AS line ON line.transaction_id = entry.id AND line.part = 'line'
        JOIN ledger_accounts AS account ON account.id = line.account_id
        WHERE entry.id = ANY(%s) ORDER BY line.id
        """,
        ([row["document_id"] for row in paid],),
    )
    for row in rows:
        bill = bills.setdefault(row["id"], {"number": row["number"], "total": row["total"], "paid": ZERO, "lines": []})
        bill["lines"].append(row)
    found: dict[int, list[dict]] = defaultdict(list)
    for row in paid:
        bill = bills[row["document_id"]]
        before = _share(bill["lines"], bill["total"], bill["paid"])
        bill["paid"] += row["amount"]
        after = _share(bill["lines"], bill["total"], bill["paid"])
        if row["day"].year != year:
            continue
        for line, one, other in zip(bill["lines"], before, after, strict=True):
            if other != one:
                found[row["party_id"]].append({
                    "id": row["id"], "label": label("bill_payment", row["number"]), "day": row["day"],
                    "bill_id": row["document_id"], "bill": label("bill", bill["number"]), "by_card": row["by_card"],
                    "account_id": line["account_id"], "account": line["account"], "type": line["type"],
                    "memo": line["memo"], "amount": other - one,
                })  # fmt: skip
    return found


def _entries(db: Connection, year: int, party_id: int | None = None) -> dict[int, list[dict]]:
    found: dict[int, list[dict]] = defaultdict(list)
    rows = db.execute(
        """
        SELECT id, party_id, box, amount, note FROM ledger_1099_entries
        WHERE year = %(year)s AND (%(party)s::int IS NULL OR party_id = %(party)s) ORDER BY id
        """,
        {"year": year, "party": party_id},
    )
    for row in rows:
        found[row.pop("party_id")].append(row)
    return found


def _box_of(line: dict, usual: str, by_account: dict[int, str]) -> str:
    """The box that a paid line goes in, or none."""
    if line["by_card"] or usual == NONE:
        return NONE
    mapped = by_account.get(line["account_id"])
    if mapped:
        return mapped
    return (usual or "services") if line["type"] in COSTS else NONE


def _reported(box: Box, tax: dict) -> bool:
    """Whether this vendor gets a 1099 for this box at all."""
    if box.kind == "withheld":
        return True
    if tax["class"] in ("exempt", "foreign"):
        return False
    if tax["class"] not in CORPORATIONS or box.key in FOR_CORPORATIONS:
        return True
    return tax["attorney"] and box.key in ("services", "tips", "overtime")


# The forms


def _forms(year: int, party_id: int, tax: dict, sums: dict[str, Decimal], company: dict) -> dict[str, dict]:
    """What the 1099s of a vendor say as things are now. There can be one of each kind."""
    known, found = boxes(year), {}
    for kind in (NEC, MISC):
        here = {box.key: box for box in known.values() if box.form == kind and sums.get(box.key, ZERO) > 0}
        withheld = any(box.kind == "withheld" for box in here.values())
        kept = {
            key: sums[key]
            for key, box in here.items()
            # Once tax was withheld, everything is reported, however little it is.
            if _reported(box, tax) and (withheld or box.limit is None or sums[key] >= box.limit)
        }
        if not any(known[key].kind != "part" for key in kept):
            continue
        income = sum((amount for key, amount in kept.items() if known[key].kind == "income"), ZERO)
        number = company["states"].get(tax["state"], "")
        found[kind] = {
            "year": year,
            "kind": kind,
            "payer": {key: company[key] for key in ("name", "ein", *PLACE, "phone")},
            "vendor": {"id": party_id, "name": tax["name"], "tin": tax["tin"], **{key: tax[key] for key in PLACE}},
            "boxes": {key: float(amount) for key, amount in kept.items()},
            "tip_code": tax["tip_code"] if TIPS[kind] in kept else "",
            "state": {"state": tax["state"], "number": number, "income": float(income)} if number and income else None,
        }
    return found


def _issued(db: Connection, year: int, party_id: int | None = None) -> dict[int, dict[str, dict]]:
    """The newest form of each kind that every vendor was given."""
    rows = db.execute(
        """
        SELECT DISTINCT ON (party_id, kind) * FROM ledger_1099s
        WHERE year = %(year)s AND (%(party)s::int IS NULL OR party_id = %(party)s) ORDER BY party_id, kind, id DESC
        """,
        {"year": year, "party": party_id},
    )
    found: dict[int, dict[str, dict]] = defaultdict(dict)
    for row in rows:
        found[row["party_id"]][row["kind"]] = row
    return found


def _emptied(form: dict) -> dict:
    """A form that was issued for something that turned out not to be reported."""
    return form | {"boxes": {}, "tip_code": "", "state": None}


def _status(now: dict[str, dict], issued: dict[str, dict]) -> str:
    given = {kind: row["form"] for kind, row in issued.items() if not row["withdrawn"]}
    # One that was corrected down to nothing is done.
    asked = {kind: now.get(kind) or _emptied(form) for kind, form in given.items()} | now
    if not asked:
        return ""
    if not given:
        return "draft"
    return "issued" if all(given.get(kind) == form for kind, form in asked.items()) else "changed"


def _payer_problems(company: dict) -> list[str]:
    missing = {
        "name": "The payer's name is missing.",
        "ein": "The payer's employer identification number is missing.",
        "street": "The payer's address is missing.",
        "phone": "The payer's phone number is missing. The IRS wants one on every form, for questions.",
    }
    return [problem for key, problem in missing.items() if not company[key]]


def _why_not(tax: dict, total: Decimal, sums: dict[str, Decimal], year: int) -> str:
    """Why a vendor who was paid gets no 1099."""
    if tax["box"] == NONE:
        return "Marked as never on a 1099"
    if tax["class"] == "foreign":
        return "Foreign, so Form 1042-S may apply instead"
    if tax["class"] in (*CORPORATIONS, "exempt") and sums:
        return "A corporation" if tax["class"] in CORPORATIONS else "Tax-exempt or government"
    if total and not sums:
        return "Paid by card, or for things that aren't reported"
    return "Below the limit"


def _row(year: int, id: int, tax: dict, lines: list[dict], entries: list[dict], issued: dict, company: dict, by_account: dict) -> dict:
    sums: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for line in lines:
        line["box"] = _box_of(line, tax["box"], by_account)
        if line["box"] != NONE:
            sums[line["box"]] += line["amount"]
    for entry in entries:
        sums[entry["box"]] += entry["amount"]
    forms = _forms(year, id, tax, sums, company)
    total = sum((line["amount"] for line in lines), ZERO)
    status = _status(forms, issued)
    problems, warnings, why = [], [], ""
    if forms:
        if not tax["box"]:
            problems.append("Say what you pay them for.")
        if not (tax["street"] and tax["city"] and tax["state"] and tax["zip"]):
            problems.append("The address with city, state and ZIP code is missing.")
        if not tax["has_tin"]:
            warnings.append(
                f"There is no taxpayer number. Ask for a W-9. Until you have it, the IRS wants {WITHHOLDING:.0%} withheld from payments."
            )
        if any(box in form["boxes"] for box in TIPS.values() for form in forms.values()) and not tax["tip_code"]:
            problems.append("Cash tips need the Treasury code of the occupation.")
    elif not status:
        why = _why_not(tax, total, sums, year)
        status = "none"
    return {
        "party_id": id, "name": tax["name"], "total": total, "status": status, "why": why, "forms": forms,
        "problems": problems, "warnings": warnings, "has_tin": tax["has_tin"],
        "issued": {kind: row for kind, row in issued.items() if not row["withdrawn"]},
    }  # fmt: skip


def _rows(db: Connection, year: int, party_id: int | None = None) -> list[dict]:
    taxes, company, by_account = _taxes(db, party_id), payer(db), accounts(db)
    paid, entries, issued = _payments(db, year, party_id), _entries(db, year, party_id), _issued(db, year, party_id)
    ids = {party_id} if party_id else paid.keys() | entries.keys() | issued.keys()
    rows = [
        _row(year, id, taxes[id], paid.get(id, []), entries.get(id, []), issued.get(id, {}), company, by_account)
        for id in ids
        if id in taxes
    ]
    return sorted(rows, key=lambda row: (row["name"].lower(), row["party_id"]))


def years(db: Connection, today: date) -> list[int]:
    rows = db.execute("SELECT DISTINCT extract(year FROM day)::int AS year FROM ledger_transactions WHERE kind = 'bill_payment'")
    return sorted(({row["year"] for row in rows} | {today.year, today.year - 1}) & set(YEARS), reverse=True)


def overview(db: Connection, year: int, today: date) -> dict:
    check_year(year)
    rows, company = _rows(db, year), payer(db)
    totals: dict[str, float] = defaultdict(float)
    count = 0
    for row in rows:
        for form in row["forms"].values():
            count += 1
            for key, amount in form["boxes"].items():
                totals[key] = round(totals[key] + amount, 2)
    return {
        "year": year, "years": years(db, today), "rows": [{**row, "issued": bool(row["issued"])} for row in rows],
        "payer": company, "payer_problems": _payer_problems(company), "accounts": accounts(db),
        "boxes": _shown_boxes(year), "classes": CLASSES, "totals": totals, "count": count,
        "limit": GENERAL[year], "due": due(year), "online_from": online_from(year), "notes": notes(year),
        "is_over": today.year > year, "states": sorted(STATES),
    }  # fmt: skip


def _shown_boxes(year: int) -> list[dict]:
    return [
        {"key": box.key, "form": box.form, "number": box.number, "name": box.name, "limit": box.limit, "kind": box.kind}
        for box in boxes(year).values()
    ]


def details(db: Connection, year: int, party_id: int, names: dict[int, str]) -> dict:
    check_year(year)
    parties.find(db, party_id, "vendor")
    [row] = _rows(db, year, party_id)
    lines, by_account, tax = _payments(db, year, party_id).get(party_id, []), accounts(db), tax_of(db, party_id)
    for line in lines:
        line["box"] = _box_of(line, tax["box"], by_account)
    by_journal = db.execute(
        """
        SELECT count(DISTINCT entry.id) AS count FROM ledger_transactions AS entry
        JOIN ledger_lines AS line ON line.transaction_id = entry.id
        WHERE entry.kind = 'journal' AND NOT voided AND line.party_id = %s AND line.amount > 0
          AND day BETWEEN %s AND %s
        """,
        (party_id, date(year, 1, 1), date(year, 12, 31)),
    ).fetchone()["count"]
    row["issued"] = {
        kind: {"form": given["form"], "corrected": given["corrected"], "at": given["at"], "who": names.get(given["user_id"], "Someone")}
        for kind, given in row["issued"].items()
    }
    return row | {
        "year": year, "years": years(db, date.today()), "tax": tax, "lines": lines, "boxes": _shown_boxes(year),
        "entries": _entries(db, year, party_id).get(party_id, []), "by_journal": by_journal,
        "payer_problems": _payer_problems(payer(db)), "replaces": bool(_issued(db, year, party_id).get(party_id)),
    }  # fmt: skip


def issue(db: Connection, user_id: int, year: int, party_ids: list[int]) -> int:
    check_year(year)
    if problems := _payer_problems(payer(db)):
        raise InputError(problems[0])
    rows, before, count = {row["party_id"]: row for row in _rows(db, year)}, _issued(db, year), 0
    for id in dict.fromkeys(party_ids):
        row = rows.get(id)
        if not row or row["status"] == "none":
            raise InputError("One of these vendors has nothing to report any more. Reload the page.")
        if row["problems"]:
            raise InputError(f"{row['name']}: {row['problems'][0]}")
        asked = {kind: _emptied(given["form"]) for kind, given in row["issued"].items()} | row["forms"]
        for kind, form in asked.items():
            last = before[id].get(kind) if id in before else None
            if last and not last["withdrawn"] and last["form"] == form:
                continue
            db.execute(
                "INSERT INTO ledger_1099s (party_id, year, kind, form, corrected, user_id) VALUES (%s, %s, %s, %s, %s, %s)",
                # One that was taken back was never sent, so the next one isn't a correction of it.
                (id, year, kind, Jsonb(form), bool(last and not last["withdrawn"]), user_id),
            )
            count += 1
    return count


def withdraw(db: Connection, year: int, party_id: int) -> None:
    """Take back what was issued but not sent yet. The record of it stays."""
    given = [row["id"] for row in _issued(db, year, party_id).get(party_id, {}).values() if not row["withdrawn"]]
    if not given:
        raise InputError("Nothing is issued to them.")
    db.execute("UPDATE ledger_1099s SET withdrawn = true WHERE id = ANY(%s)", (given,))


def add_entry(db: Connection, user_id: int, year: int, party_id: int, box: str, amount: Decimal, note: str) -> None:
    check_year(year)
    parties.find(db, party_id, "vendor")
    if box not in boxes(year):
        raise InputError("Choose a box.")
    if not amount:
        raise InputError("Enter an amount.")
    db.execute(
        "INSERT INTO ledger_1099_entries (party_id, year, box, amount, note, user_id) VALUES (%s, %s, %s, %s, %s, %s)",
        (party_id, year, box, amount, note.strip(), user_id),
    )


def delete_entry(db: Connection, year: int, party_id: int, id: int) -> None:
    db.execute("DELETE FROM ledger_1099_entries WHERE id = %s AND party_id = %s AND year = %s", (id, party_id, year))


def issued_forms(db: Connection, year: int, party_id: int | None = None) -> list[dict]:
    """Every form that is out, with whether it corrects an earlier one."""
    found = [
        {**row["form"], "corrected": row["corrected"]}
        for kinds in _issued(db, year, party_id).values()
        for row in kinds.values()
        if not row["withdrawn"]
    ]
    return sorted(found, key=lambda form: (form["vendor"]["name"].lower(), form["vendor"]["id"], form["kind"] != NEC))


def table(db: Connection, year: int, numbers: dict[int, str]) -> tuple[list[str], list[tuple[list, int, bool]]]:
    """What was issued, one form a row, to type or copy into the IRS's own website."""
    known = boxes(year)
    header = [
        "Form", "Year", "Corrected", "Payer", "Payer EIN", "Vendor", "Taxpayer number", "Street", "Room or suite", "City",
        "State", "ZIP code", *(f"{'NEC' if box.form == NEC else 'MISC'} {box.number} {box.name}" for box in known.values()),
        "Tipped occupation code", "State income", "Payer's state number",
    ]  # fmt: skip
    rows = []
    for form in issued_forms(db, year):
        vendor, state = form["vendor"], form["state"] or {}
        amounts = [Decimal(str(form["boxes"][key])) if key in form["boxes"] else None for key in known]
        rows.append(([
            NAMES[form["kind"]], str(year), "Yes" if form["corrected"] else "", form["payer"]["name"], form["payer"]["ein"],
            vendor["name"], numbers.get(vendor["id"], vendor["tin"]), *(vendor[key] for key in PLACE), *amounts,
            form["tip_code"], Decimal(str(state["income"])) if state else None, state.get("number", ""),
        ], 0, False))  # fmt: skip
    return header, rows
