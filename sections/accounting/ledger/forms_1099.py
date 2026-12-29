"""Prints 1099s on the IRS's own forms, which are in sections/accounting/forms as the IRS publishes them.

Copy B goes to the vendor with its instructions, and Copy 2 when there is state income. Copy 1 is for a state's
tax department. Copy A can't be printed: the IRS reads it from its own red paper, or takes the form online.
"""

import io
from functools import cache
from pathlib import Path

from pypdf import PdfReader, PdfWriter

from .rules_1099 import NEC, REVISIONS

FOLDER = Path(__file__).parent.parent / "forms"
FILES = {"nec": "f1099nec", "misc": "f1099msc"}
# Pages of each file: Copy 1, Copy B, its instructions, Copy 2.
STATE, VENDOR, HELP, VENDOR_STATE = 2, 3, 4, 5

# The number of the text field that each thing goes in, by revision. The IRS numbers them anew in most revisions.
_OLD = {"payer": 1, "ein": 2, "tin": 3, "name": 4, "street": 5, "place": 6}
_YEARED = {"year": 1} | {key: number + 1 for key, number in _OLD.items()}
_SPLIT = {
    "year": 1, "payer_name": 2, "payer_street": 3, "payer_room": 4, "payer_city": 5, "payer_phone": 6, "payer_state": 7,
    "payer_zip": 9, "ein": 10, "tin": 11, "name": 12, "street": 13, "room": 14, "city": 15, "state": 16, "zip": 18,
}  # fmt: skip
_NEC_2022 = _YEARED | {"services": 9, "withheld": 10, "state_number": 13, "state_income": 15}
_MISC_2022 = _YEARED | {
    "rents": 9, "royalties": 10, "other": 11, "misc_withheld": 12, "boat": 13, "medical": 14, "substitute": 15, "crop": 16,
    "attorney": 17, "fish": 18, "deferrals": 19, "parachute": 20, "deferred": 21, "state_number": 24, "state_income": 26,
}  # fmt: skip
_NEC_2020 = _OLD | {"services": 8, "withheld": 9, "state_number": 12, "state_income": 14}
FIELDS = {
    ("nec", 2020): _NEC_2020,
    ("nec", 2021): _NEC_2020,
    ("nec", 2022): _NEC_2022,
    ("nec", 2024): _NEC_2022,
    ("nec", 2025): _YEARED | {"services": 9, "parachute": 10, "withheld": 11, "state_number": 14, "state_income": 16},
    ("nec", 2026): _SPLIT
    | {"services": 20, "tips": 21, "tip_code": 22, "overtime": 24, "parachute": 25, "withheld": 26, "state_number": 29, "state_income": 31},
    ("misc", 2020): _OLD
    | {
        "rents": 8, "royalties": 9, "other": 10, "misc_withheld": 11, "boat": 12, "medical": 13, "substitute": 15, "crop": 16,
        "attorney": 17, "deferrals": 14, "parachute": 20, "deferred": 21, "state_number": 24, "state_income": 26,
    },
    ("misc", 2021): _OLD
    | {
        "rents": 8, "royalties": 9, "other": 10, "misc_withheld": 11, "boat": 12, "medical": 13, "substitute": 14, "crop": 15,
        "attorney": 16, "fish": 17, "deferrals": 18, "parachute": 19, "deferred": 20, "state_number": 23, "state_income": 25,
    },
    ("misc", 2022): _MISC_2022,
    ("misc", 2024): _MISC_2022,
    ("misc", 2025): {key: number for key, number in _MISC_2022.items() if key != "parachute"},
    ("misc", 2026): _SPLIT
    | {
        "rents": 20, "royalties": 21, "other": 22, "misc_withheld": 23, "boat": 24, "medical": 25, "substitute": 26, "crop": 27,
        "attorney": 28, "fish": 29, "deferrals": 30, "misc_tips": 31, "tip_code": 32, "misc_overtime": 34, "deferred": 35,
        "state_number": 38, "state_income": 40,
    },
}  # fmt: skip
CORRECTED, SALES = "c2_1", "c2_4"


def _texts(form: dict, tin: str) -> dict[str, str]:
    payer, vendor, state = form["payer"], form["vendor"], form["state"] or {}

    def street(of: dict) -> str:
        return ", ".join(part for part in (of["street"], of["room"]) if part)

    def place(of: dict) -> str:
        return f"{of['city']}, {of['state']} {of['zip']}".strip(", ")

    texts = {
        # The first forms without a printed year have room for only its last two digits.
        "year": str(form["year"])[-2:] if REVISIONS[form["year"]] == 2022 else str(form["year"]),
        "payer": "\n".join((payer["name"], street(payer), place(payer), payer["phone"])),
        "ein": payer["ein"], "tin": tin, "name": vendor["name"], "place": place(vendor),
        **{f"payer_{key}": payer[key] for key in ("name", "street", "room", "city", "state", "zip", "phone")},
        **{key: vendor[key] for key in ("room", "city", "state", "zip")},
        "tip_code": form["tip_code"],
    }  # fmt: skip
    texts["street"] = vendor["street"] if REVISIONS[form["year"]] >= 2026 else street(vendor)
    texts |= {key: f"{amount:,.2f}" for key, amount in form["boxes"].items() if key != "sales"}
    if state:
        texts |= {"state_number": f"{state['state']} {state['number']}", "state_income": f"{state['income']:,.2f}"}
    return texts


@cache
def _blank(kind: str, revision: int, page: int) -> bytes:
    """One page of a form by itself, which is much less to copy for every vendor."""
    writer = PdfWriter(clone_from=PdfReader(FOLDER / f"{FILES[kind]}-{revision}.pdf"))
    writer.root_object["/AcroForm"].get_object().pop("/XFA", None)
    for number in reversed(range(len(writer.pages))):
        if number != page:
            writer.remove_page(number)
    for name in ("/StructTreeRoot", "/Outlines", "/Names", "/MarkInfo"):
        writer.root_object.pop(name, None)
    writer.compress_identical_objects(remove_duplicates=True, remove_unreferenced=True)
    return _bytes(writer)


def _bytes(writer: PdfWriter) -> bytes:
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def _filled(form: dict, page: int, tin: str) -> PdfReader:
    revision = REVISIONS[form["year"]]
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(_blank(form["kind"], revision, page))))
    texts = _texts(form, tin)
    values = {f"f2_{number}[0]": texts[key] for key, number in FIELDS[form["kind"], revision].items() if texts.get(key)}
    [sheet] = writer.pages
    boxes = {CORRECTED: form["corrected"], SALES: form["kind"] != NEC and "sales" in form["boxes"]}
    for note in sheet.get("/Annots", []):
        note = note.get_object()
        name = str(note.get("/T", ""))
        group = name.partition("[")[0]
        if boxes.get(group):
            state = next(key for key in note["/AP"]["/N"] if key != "/Off")
            # Some copies have a box for VOID in the same group. It is the first choice, and CORRECTED the second.
            if group != CORRECTED or state == "/2":
                values[name] = state
    # Printed into the page, so that it looks the same everywhere and nobody changes it by accident.
    writer.update_page_form_field_values(sheet, values, auto_regenerate=False, flatten=True)
    writer.remove_annotations("/Widget")
    writer.root_object.pop("/AcroForm", None)
    return PdfReader(io.BytesIO(_bytes(writer)))


def printed(forms: list[dict], numbers: dict[int, str], for_state: bool = False) -> bytes:
    """All the forms in one file. numbers has the full taxpayer numbers, which only the state's copy needs."""
    writer = PdfWriter()
    for form in forms:
        tin = numbers.get(form["vendor"]["id"], form["vendor"]["tin"])
        if for_state:
            writer.append(_filled(form, STATE, tin))
            continue
        writer.append(_filled(form, VENDOR, tin))
        writer.append(PdfReader(io.BytesIO(_blank(form["kind"], REVISIONS[form["year"]], HELP))))
        if form["state"]:
            writer.append(_filled(form, VENDOR_STATE, tin))
    writer.compress_identical_objects(remove_duplicates=True, remove_unreferenced=True)
    return _bytes(writer)
