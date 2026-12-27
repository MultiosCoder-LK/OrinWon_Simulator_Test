"""Reads and writes statements as Excel and CSV files.

A statement has a header row with months, quarters or years, and account names in the first column.
"""

import csv
import io
import re
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from fastapi import Request
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from orinwon.pages import InputError

from .cube import YEAR, Months

LARGEST_FILE = 5_000_000
MOST_ROWS = 2_000
MOST_COLUMNS = 150
# The header can come after a few lines with the name of the company or the report.
HEADER_WITHIN = 20

MONTHS = "january february march april may june july august september october november december".split()
QUARTERS = {number: YEAR[number * 3 - 3 : number * 3] for number in range(1, 5)}
YEAR_PART = r"(20\d\d|2100|'?\d\d)"


@dataclass(frozen=True)
class Period:
    year: int | None  # None when the header doesn't say.
    months: Months


@dataclass(frozen=True)
class Row:
    name: str
    indent: int
    values: list[str | None]  # One per column. Numbers as text, so that none is rounded.


@dataclass(frozen=True)
class Sheet:
    name: str
    columns: list[Period]
    rows: list[Row]
    ignored: list[str]  # Headers that aren't a month, quarter or year, or that come twice.
    unreadable: list[str]  # Where there's something other than a number.


Table = list[tuple[int, list]]  # The indent of the first cell, and all cells.


def read_tables(content: bytes) -> list[tuple[str, Table]]:
    """The name and cells of each sheet. A CSV file is one sheet without a name."""
    if content.startswith(b"PK"):
        return _excel(content)
    if content.startswith(b"\xd0\xcf\x11\xe0"):
        raise InputError("This is an older Excel file (.xls) or has a password. Save it as .xlsx or CSV first.")
    return [("", _csv(content))]


async def uploaded(request: Request) -> bytes:
    """The file that a request sends as its body."""
    content = bytearray()
    async for part in request.stream():
        content += part
        if len(content) > LARGEST_FILE:
            raise InputError(f"That file is larger than {LARGEST_FILE // 1_000_000} MB.")
    return bytes(content)


def read(content: bytes) -> list[Sheet]:
    tables = read_tables(content)
    sheets = [sheet for name, table in tables if (sheet := _sheet(name, table))]
    if not sheets:
        raise InputError(
            "No header row was found. The top row needs months, quarters or years, such as Jan, Q1 or 2026, "
            "and the first column needs the account names."
        )
    if not any(value is not None for sheet in sheets for row in sheet.rows for value in row.values):
        raise InputError(
            "There are no numbers in this file. If it has formulas, open it in Excel, save it, and try again."
        )
    return sheets


def _excel(content: bytes) -> list[tuple[str, Table]]:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            if sum(part.file_size for part in archive.infolist()) > 20 * LARGEST_FILE:
                raise InputError("That file is too large.")
        book = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        tables = []
        for sheet in book.worksheets[:20]:
            sheet.reset_dimensions()  # Some programs write the wrong size.
            table = []
            for cells in sheet.iter_rows(max_row=MOST_ROWS + HEADER_WITHIN, max_col=MOST_COLUMNS):
                alignment = getattr(cells[0], "alignment", None) if cells else None
                percents = ("%" in (getattr(cell, "number_format", None) or "") for cell in cells)
                values = [
                    f"{cell.value * 100}%" if percent and isinstance(cell.value, int | float) else cell.value
                    for cell, percent in zip(cells, percents, strict=True)
                ]
                table.append((int(alignment.indent or 0) * 2 if alignment else 0, values))
            tables.append((sheet.title, table))
        return tables
    except InputError:
        raise
    except Exception:  # A damaged file can fail anywhere in openpyxl.
        raise InputError("This Excel file can't be read. Save it again in Excel as .xlsx, or as CSV.") from None


def _csv(content: bytes) -> Table:
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = content.decode("utf-16", "replace")
    else:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = content.decode("cp1252", "replace")
    if "\0" in text:
        raise InputError("This isn't an Excel or CSV file.")
    lines = text.splitlines()[:HEADER_WITHIN]
    separator = max(",;\t", key=lambda sign: sum(line.count(sign) for line in lines))
    try:
        rows = csv.reader(io.StringIO(text, newline=""), delimiter=separator)
        return [(0, row[:MOST_COLUMNS]) for _, row in zip(range(MOST_ROWS + HEADER_WITHIN), rows)]
    except csv.Error:
        raise InputError("This CSV file can't be read.") from None


def _sheet(title: str, table: Table) -> Sheet | None:
    for start, (_, header) in enumerate(table[:HEADER_WITHIN]):
        periods = {place: period for place, cell in enumerate(header) if place and (period := read_period(cell))}
        if periods:
            break
    else:
        return None

    # A total for the quarter or year repeats its months, so only the shortest periods are used.
    kept: dict[int, Period] = {}
    ignored = [
        _text(cell)[:60] for place, cell in enumerate(header) if place and place not in periods and _text(cell)
    ]
    taken: dict[tuple[int | None, int], Period] = {}
    for place, period in sorted(periods.items(), key=lambda item: len(item[1].months)):
        others = [taken[period.year, month] for month in period.months if (period.year, month) in taken]
        if not others:
            kept[place] = period
            taken |= {(period.year, month): period for month in period.months}
        elif period in others:
            ignored.append(f"{_text(header[place])[:60]} (the second one)")
    places = sorted(kept)

    rows, unreadable = [], []
    for number, (indent, cells) in enumerate(table[start + 1 :], start + 2):
        label = str(cells[0]) if cells and cells[0] is not None else ""
        name = _text(label).removeprefix("'")
        if not name:
            continue
        values: list[str | None] = []
        for place in places:
            cell = cells[place] if place < len(cells) else None
            try:
                values.append(read_number(cell))
            except ValueError:
                values.append(None)
                unreadable.append(f"{name[:60]}, {_text(header[place])} (row {number})")
        spaces = len(label.expandtabs(2)) - len(label.expandtabs(2).lstrip())
        rows.append(Row(name[:200], indent + spaces, values))
    if len(rows) > MOST_ROWS:
        raise InputError(f"That file has more than {MOST_ROWS:,} lines.")
    return Sheet(title, [kept[place] for place in places], rows, ignored, unreadable)


def _text(cell: object) -> str:
    return "" if cell is None else " ".join(str(cell).split())


def read_period(cell: object) -> Period | None:
    """What a header stands for: a month, a quarter or a year."""
    if isinstance(cell, datetime | date):
        return Period(cell.year, (cell.month,)) if 2000 <= cell.year <= 2100 else None
    if isinstance(cell, float) and cell.is_integer():
        cell = int(cell)
    text = _text(cell).lower().replace(".", "").replace(",", "")
    if text in ("total", "year", "full year", "annual", "year total"):
        return Period(None, YEAR)
    if match := re.fullmatch(rf"(?:fy|year|total|full year)?\s*(20\d\d|2100)\s*(?:total)?", text):
        return Period(int(match[1]), YEAR)
    if match := re.fullmatch(rf"q([1-4])(?:[\s/-]*{YEAR_PART})?", text):
        return Period(_year(match[2]), QUARTERS[int(match[1])])
    if match := re.fullmatch(r"(20\d\d|2100)[\s/-]*q([1-4])", text):
        return Period(int(match[1]), QUARTERS[int(match[2])])
    if match := re.fullmatch(rf"([a-z]+)(?:[\s/-]*{YEAR_PART})?", text):
        return _month(match[1], match[2])
    if match := re.fullmatch(r"(20\d\d|2100)[\s/-]*([a-z]+)", text):
        return _month(match[2], match[1])
    # 2026-01, 2026-01-31, 01/2026 and 1/31/2026
    if match := re.fullmatch(r"(20\d\d|2100)[/-](\d\d?)(?:[/-]\d\d?)?(?: 00:00:00)?", text):
        year, month = match.groups()
    elif match := re.fullmatch(r"(\d\d?)(?:/\d\d?)?[/-](20\d\d|2100)", text):
        month, year = match.groups()
    else:
        return None
    return Period(int(year), (int(month),)) if 1 <= int(month) <= 12 else None


def _month(name: str, year: str | None) -> Period | None:
    found = [number for number, month in enumerate(MONTHS, 1) if len(name) >= 3 and month.startswith(name)]
    return Period(_year(year), (found[0],)) if found else None


def _year(text: str | None) -> int | None:
    if not text:
        return None
    return int(text) if len(text) == 4 else 2000 + int(text.removeprefix("'"))


def read_number(cell: object) -> str | None:
    """A cell's number as text, with percentages as fractions, or None when it's blank."""
    if cell is None or isinstance(cell, bool):
        return None
    text = re.sub(r"[\s,$€£]", "", str(cell)).replace("−", "-")
    if not text:
        return None
    if text in ("-", "–", "—"):
        return "0"  # How Excel shows zero in some formats.
    if text.startswith("(") and text.endswith(")"):
        text = f"-{text[1:-1]}"
    if text.startswith("-(") and text.endswith(")"):
        text = f"-{text[2:-1]}"
    try:
        number = Decimal(text.removesuffix("%")) / (100 if text.endswith("%") else 1)
    except InvalidOperation:
        raise ValueError(text) from None
    if not number.is_finite():
        raise ValueError(text)
    return format(round(number, 8), "f")


# Writing

FORMATS = {"money": "#,##0.00;[Red]-#,##0.00", "number": "#,##0.##", "percent": "0.00%"}


def write_excel(statements: list[tuple[str, dict]], year: int) -> bytes:
    """One sheet per statement. Each statement is a title and what views.grid gives."""
    book = Workbook()
    book.remove(book.active)
    for title, grid in statements:
        sheet = book.create_sheet(title)
        sheet.append(_header(grid, year))
        for cell in sheet[1]:
            cell.font = Font(bold=True)
            cell.fill = PatternFill("solid", start_color="E6DCF9")
            cell.alignment = Alignment(horizontal="left" if cell.column == 1 else "right")
        for number, row in enumerate(grid["rows"], 2):
            name = sheet.cell(number, 1, row["name"])
            name.data_type = "s"  # Never a formula, whatever the account is called.
            name.alignment = Alignment(indent=row["depth"])
            name.font = Font(bold=row["is_total"])
            for place, value in enumerate(row["values"], 2):
                cell = sheet.cell(number, place, value)
                cell.number_format = FORMATS[row["format"]]
                cell.font = Font(bold=row["is_total"])
        sheet.freeze_panes = "B2"
        sheet.column_dimensions["A"].width = 42
        for place in range(2, sheet.max_column + 1):
            sheet.column_dimensions[get_column_letter(place)].width = 14
    file = io.BytesIO()
    book.save(file)
    return file.getvalue()


def write_csv(grid: dict, year: int) -> bytes:
    text = io.StringIO(newline="")
    writer = csv.writer(text)
    writer.writerow(_header(grid, year))
    for row in grid["rows"]:
        # The quote keeps a spreadsheet from running a name as a formula.
        guard = "'" if row["name"][0] in "=+-@" else ""
        name = f"{'  ' * row['depth']}{guard}{row['name']}"
        writer.writerow([name, *(_plain(value, row["format"]) for value in row["values"])])
    return text.getvalue().encode("utf-8-sig")  # The mark at the start tells Excel that it's UTF-8.


def _header(grid: dict, year: int) -> list[str]:
    labels = [column["label"] for column in grid["columns"]]
    return ["Account", *(label if label == str(year) else f"{label} {year}" for label in labels)]


def _plain(value: float | None, format: str) -> str:
    if value is None:
        return ""
    return f"{round(value * 100, 4)}%" if format == "percent" else f"{value:.2f}"
