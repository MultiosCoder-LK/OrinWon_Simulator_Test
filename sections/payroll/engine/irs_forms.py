"""Fills in the IRS's own PDF forms, so that they can be printed, signed and mailed.

The forms are in sections/payroll/forms, as the IRS publishes them. Fields go by the
names that the IRS gave them. Bank details, signatures and the third-party designee stay empty.
"""

import io
from datetime import date
from decimal import Decimal
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject

from orinwon.addresses import split_address

# The bit of a field's flags that says so.
COMB = 1 << 24
FOLDER = Path(__file__).parent.parent / "forms"
# The first of the two fields, dollars and cents, of each line.
FIELDS = {
    "2": 13, "3": 15, "5a.1": 17, "5a.2": 19, "5b.1": 21, "5b.2": 23, "5c.1": 25, "5c.2": 27, "5d.1": 29, "5d.2": 31,
    "5e": 33, "6": 37, "7": 39, "9": 43, "10": 45, "12": 49, "13": 51,
}  # fmt: skip


def _money(amount: Decimal) -> tuple[str, str]:
    dollars, _, rest = f"{abs(amount):,.2f}".partition(".")
    return f"-{dollars}" if amount < 0 else dollars, rest


def _fill(name: str, texts: list[dict[str, str]], checks: list[dict[str, int]], pages: int) -> bytes:
    """checks has the name of a group of boxes, and which of them to check. texts and checks are by page."""
    writer = PdfWriter(clone_from=PdfReader(FOLDER / name))
    # The newer kind of form that is in the file as well would hide what is filled in here.
    acro = writer.root_object["/AcroForm"].get_object()
    acro.pop("/XFA", None)
    for page, values, boxes in zip(writer.pages, texts, checks, strict=False):
        writer.update_page_form_field_values(page, {key: text for key, text in values.items() if text}, auto_regenerate=False)
        for note in page.get("/Annots", []):
            note = note.get_object()
            title = str(note.get("/T", ""))
            if values.get(title) and int(note.get("/Ff", 0)) & COMB:
                _space_out(note, values[title])
            group, _, place = title.partition("[")
            if group in boxes and place == f"{boxes[group]}]":
                state = next(key for key in note["/AP"]["/N"] if key != "/Off")
                note[NameObject("/AS")] = NameObject(state)
                note[NameObject("/V")] = NameObject(state)
    while len(writer.pages) > pages:
        writer.remove_page(len(writer.pages) - 1)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def _space_out(note, text: str) -> None:
    """Put each character in the middle of its own box, for a field that is printed as a row of boxes."""
    left, bottom, right, top = (float(side) for side in note["/Rect"])
    box = (right - left) / int(note["/MaxLen"])
    stream = note["/AP"]["/N"].get_object()
    font = next(iter(stream["/Resources"]["/Font"]))
    # Digits of the form's font are half as wide as they are high.
    parts = [f"1 0 0 1 {box * (place + 0.5) - 3:.2f} {(top - bottom - 8) / 2:.2f} Tm ({letter}) Tj" for place, letter in enumerate(text)]
    stream.set_data(f"q BT {font} 12 Tf 0 g {' '.join(parts)} ET Q".encode("ascii"))


def form_941(form: dict) -> bytes:
    company = form["employer"]
    ein, place = company["ein"].partition("-"), split_address(company["address"]) or {}
    first = {
        "f1_1[0]": ein[0], "f1_2[0]": ein[2], "f1_3[0]": company["name"], "f1_5[0]": place.get("street", company["address"]),
        "f1_6[0]": place.get("city", ""), "f1_7[0]": place.get("state", ""), "f1_8[0]": place.get("zip", ""),
        "f1_12[0]": str(form["lines"]["1"]),
    }  # fmt: skip
    amounts = {line: form["lines"][line] for line in FIELDS if line != "13"}
    if form["deposited"] is not None:
        amounts["13"] = form["deposited"]
    for line, amount in amounts.items():
        if amount or line in ("2", "3", "5e", "6", "10", "12", "13"):
            first[f"f1_{FIELDS[line]}[0]"], first[f"f1_{FIELDS[line] + 1}[0]"] = _money(amount)
    balance = form["balance"]
    if balance:
        number = 53 if balance > 0 else 55
        first[f"f1_{number}[0]"], first[f"f1_{number + 1}[0]"] = _money(abs(balance))
    boxes = {"c1_1": form["quarter"] - 1}
    if not form["lines"]["5a.1"] and not form["lines"]["5c.1"]:
        boxes["c1_3"] = 0
    second = {"f1_3[0]": company["name"], "f1_1[0]": ein[0], "f1_2[0]": ein[2]}
    kind = 0 if form["small"] else 1 if form["schedule"]["kind"] == "monthly" else 2
    if kind == 1:
        for number, tax in enumerate([month["tax"] for month in form["months"]] + [form["lines"]["12"]]):
            second[f"f2_{2 * number + 1}[0]"], second[f"f2_{2 * number + 2}[0]"] = _money(tax)
    return _fill(f"f941-{form['year']}.pdf", [first, second], [boxes, {"c2_1": kind}], 2)


def schedule_b(form: dict) -> bytes:
    """The tax liability of each day, for employers who deposit semiweekly."""
    company, texts = form["employer"], {}
    for place, digit in enumerate(company["ein"].replace("-", ""), 1):
        texts[f"f1_{place:02}[0]"] = digit
    texts["f1_10[0]"] = company["name"]
    for place, digit in enumerate(str(form["year"]), 11):
        texts[f"f1_{place}[0]"] = digit
    # Each month has 31 days with two fields each, and then its total.
    for number, month in enumerate(form["months"]):
        start = 15 + 64 * number
        for row in form["days"]:
            day: date = row["day"]
            if day.month == month["month"]:
                at = start + 2 * (day.day - 1)
                texts[_field(at)], texts[_field(at + 1)] = _money(row["tax"])
        texts[_field(start + 62)], texts[_field(start + 63)] = _money(month["tax"])
    texts[_field(207)], texts[_field(208)] = _money(form["lines"]["12"])
    return _fill("f941sb.pdf", [texts], [{"c1_1": form["quarter"] - 1}], 1)


def _field(number: int) -> str:
    # The IRS named this one differently.
    return "f1_80_[0]" if number == 80 else f"f1_{number}[0]"
