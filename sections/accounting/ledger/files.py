"""Writes reports and lists as Excel and CSV files, and reads journal lines from them."""

import csv
import io
import re
from datetime import date, datetime
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from orinwon.pages import InputError
from sections.finance.budget.files import FORMATS, read_number, read_tables

from .books import CENT, ZERO
from .chart import Account
from .reconcile import StatementLine
from .reports import Report

# A table is a header and rows of text, dates and amounts. Bold rows are totals.
Cell = str | Decimal | date | None
HEADER_WITHIN = 20


def report_table(report: Report) -> tuple[list[str], list[tuple[list[Cell], int, bool]]]:
    header = ["Account", *(column.label for column in report.columns)]
    if any(row.party for row in report.rows) or "by age" in report.title or any(row.cash for row in report.rows):
        header[0] = "Name"
    return header, [([row.name, *row.values], row.depth, row.kind != "line") for row in report.rows]


def write_excel(
    company: str, title: str, period: str, header: list[str], rows: list[tuple[list[Cell], int, bool]],
    percents: tuple[int, ...] = (), formats: list[str | None] | None = None,
) -> bytes:
    """Three lines that say what it is, then the table. percents are the places of columns with percentages.

    formats is for tables with other numbers than amounts, and has the format of every column.
    """
    book = Workbook()
    sheet = book.active
    sheet.title = re.sub(r"[\[\]:*?/\\]", " ", title)[:31]
    for number, text in enumerate((company, title, period), 1):
        _text(sheet.cell(number, 1), text)
        sheet.cell(number, 1).font = Font(bold=number < 3, size=14 if number == 2 else 11)
    top = 5
    numbers = {place for cells, _, _ in rows for place, cell in enumerate(cells) if isinstance(cell, Decimal)}
    for place, name in enumerate(header):
        cell = sheet.cell(top, place + 1)
        _text(cell, name)
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", start_color="E6DCF9")
        cell.alignment = Alignment(horizontal="right" if place in numbers else "left")
    for number, (cells, depth, bold) in enumerate(rows, top + 1):
        for place, value in enumerate(cells):
            cell = sheet.cell(number, place + 1)
            if isinstance(value, str):
                _text(cell, value)
            else:
                cell.value = value
            if isinstance(value, Decimal):
                cell.number_format = (formats and formats[place]) or FORMATS["percent" if place in percents else "money"]
            elif isinstance(value, date):
                cell.number_format = "yyyy-mm-dd"
            cell.font = Font(bold=bold)
        sheet.cell(number, 1).alignment = Alignment(indent=depth)
    sheet.freeze_panes = sheet.cell(top + 1, 2)
    for place in range(len(header)):
        widest = max((len(str(cells[place])) for cells, _, _ in rows if place < len(cells) and cells[place]), default=0)
        width = min(max(widest, len(header[place])) + 4, 44)
        sheet.column_dimensions[get_column_letter(place + 1)].width = max(width, 14 if place else 30)
    file = io.BytesIO()
    book.save(file)
    return file.getvalue()


def _text(cell, text: str) -> None:
    cell.value = text
    cell.data_type = "s"  # Never a formula, whatever it says.


def write_csv(
    header: list[str], rows: list[tuple[list[Cell], int, bool]], percents: tuple[int, ...] = ()
) -> bytes:
    """Only the table, with the header on top, so that other programs can read it."""
    text = io.StringIO(newline="")
    writer = csv.writer(text)
    writer.writerow(header)
    for cells, _, _ in rows:
        writer.writerow([_plain(cell, place in percents) for place, cell in enumerate(cells)])
    return text.getvalue().encode("utf-8-sig")  # The mark at the start tells Excel that it's UTF-8.


def _plain(cell: Cell, percent: bool) -> str:
    if cell is None:
        return ""
    if isinstance(cell, Decimal):
        return f"{cell * 100:.2f}%" if percent else f"{cell:.2f}"
    if isinstance(cell, date):
        return cell.isoformat()
    # The quote keeps a spreadsheet from running text as a formula.
    return f"'{cell}" if cell[:1] in ("=", "+", "-", "@") else cell


# Journal lines from a file

ACCOUNT = ("account", "account number", "account name", "account no", "number", "name")
DEBIT, CREDIT = ("debit", "debits", "dr"), ("credit", "credits", "cr")
AMOUNT = ("amount", "balance")
MEMO = ("memo", "description", "note", "notes")


def read_journal(content: bytes, accounts: dict[int, Account]) -> dict:
    """Journal lines from a file with a header row, for the person to check before anything is saved."""
    for _, table in read_tables(content):
        for start, (_, cells) in enumerate(table[:HEADER_WITHIN]):
            header = [_words(cell).lower().replace(".", "") for cell in cells]
            places = {
                key: next((place for place, name in enumerate(header) if name in names), None)
                for key, names in (("debit", DEBIT), ("credit", CREDIT), ("amount", AMOUNT), ("memo", MEMO))
            }
            named = [place for place, name in enumerate(header) if name in ACCOUNT]
            if named and (places["amount"] is not None or None not in (places["debit"], places["credit"])):
                return _journal(table[start + 1 :], named, places, accounts)
    raise InputError("No header row was found. The top row needs Account, Debit and Credit, or Account and Amount.")


def _journal(table: list, named: list[int], places: dict[str, int | None], accounts: dict[int, Account]) -> dict:
    lines, unknown = [], []
    known = {}
    for account in accounts.values():
        for name in (account.name, account.number, account.label):
            known[name.lower()] = account

    for _, cells in table:

        def cell(key: str, row: list = cells) -> object:
            place = places[key]
            return row[place] if place is not None and place < len(row) else None

        names = [text for place in named if place < len(cells) and (text := _words(cells[place]).removeprefix("'"))]
        if not names:
            continue
        try:
            if places["debit"] is not None and places["credit"] is not None:
                amount = Decimal(read_number(cell("debit")) or 0) - Decimal(read_number(cell("credit")) or 0)
            else:
                amount = Decimal(read_number(cell("amount")) or 0)
        except ValueError as error:
            raise InputError(f"{names[0][:60]}: {str(error)[:30]} isn't a number.") from None
        found = next((account for name in names if (account := _match(name, known))), None)
        if not amount or (not found and names[0].lower().startswith("total")):
            continue
        if amount != round(amount, 2):
            raise InputError(f"{names[0][:60]}: use at most 2 decimals.")
        if not found:
            unknown.append(names[0][:60])
        lines.append(
            {
                "account": found and found.id,
                "debit": amount.quantize(CENT) if amount > 0 else None,
                "credit": -amount.quantize(CENT) if amount < 0 else None,
                "memo": _words(cell("memo"))[:200] or ("" if found else names[0][:200]),
            }
        )
    if not lines:
        raise InputError("There are no amounts in this file.")
    if len(lines) > 500:
        raise InputError("A journal entry can have up to 500 lines.")
    return {"lines": lines, "unknown": unknown[:20], "difference": sum((_signed(line) for line in lines), ZERO)}


def _match(name: str, known: dict[str, Account]) -> Account | None:
    """1000, Checking, 1000 Checking and 1000 · Checking are all the same account."""
    name = re.sub(r"\.0$", "", name.lower())
    if name in known:
        return known[name]
    number, _, rest = name.partition(" ")
    found = known.get(number)
    # The name has to agree too, because another system can use the number for something else.
    return found if found and found.name.lower() == rest.strip(" -–·:") else None


def _signed(line: dict) -> Decimal:
    return (line["debit"] or ZERO) - (line["credit"] or ZERO)


def _words(cell: object) -> str:
    return "" if cell is None else " ".join(str(cell).split())


# Statements from a bank or anyone else

DAY = ("date", "posting date", "posted date", "post date", "transaction date", "trans date", "value date")
MONEY_IN = ("deposit", "deposits", "money in", "paid in", "credit", "credits", "credit amount", "additions")
MONEY_OUT = ("withdrawal", "withdrawals", "money out", "paid out", "debit", "debits", "debit amount", "subtractions")
ABOUT = ("description", "details", "payee", "name", "memo", "narrative", "reference", "transaction")


def read_statement(content: bytes, account: Account) -> tuple[list[StatementLine], list[str]]:
    """The lines of a statement, and the rows that couldn't be read."""
    for _, table in read_tables(content):
        for start, (_, cells) in enumerate(table[:HEADER_WITHIN]):
            header = [_words(cell).lower().replace(".", "") for cell in cells]

            def place(names: tuple[str, ...], header: list[str] = header) -> int | None:
                return next((header.index(name) for name in names if name in header), None)

            day, amount, added, taken = place(DAY), place(("amount",)), place(MONEY_IN), place(MONEY_OUT)
            if day is not None and (amount is not None or None not in (added, taken)):
                about = [header.index(name) for name in ABOUT if name in header]
                return _statement(table[start + 1 :], day, amount, added, taken, about, account)
    raise InputError(
        "No header row was found. The top row needs Date and Amount, or Date with Deposits and Withdrawals, "
        "or Date with Debit and Credit."
    )


def _statement(
    table: list, day: int, amount: int | None, added: int | None, taken: int | None, about: list[int], account: Account
) -> tuple[list[StatementLine], list[str]]:
    # A bank's own debits and credits are the other way around from yours. Other records use yours.
    from_bank = account.type in ("bank", "credit_card")
    grows = account.sign if from_bank else -account.sign
    day_first = any(_is_day_first(_words(cells[day])) for _, cells in table if day < len(cells))
    lines, unread = [], []
    for _, cells in table:

        def cell(place: int | None, row: list = cells) -> object:
            return row[place] if place is not None and place < len(row) else None

        text = " ".join(dict.fromkeys(words for place in about if (words := _words(cell(place)))))[:300]
        try:
            if amount is not None:
                value = Decimal(read_number(cell(amount)) or 0)
            else:
                # Some banks put a minus in the column for withdrawals as well.
                value = (abs(Decimal(read_number(cell(added)) or 0)) - abs(Decimal(read_number(cell(taken)) or 0))) * grows
        except ValueError:
            unread.append(text or _words(cell(day)) or "A row without a description")
            continue
        if not value:
            continue  # Balances and blank rows.
        found = _day(cell(day), day_first)
        if not found or value != round(value, 2):
            unread.append(text or "A row without a description")
            continue
        lines.append(StatementLine(found, text, value.quantize(CENT)))
    if not lines:
        raise InputError("There are no lines with a date and an amount in this file.")
    return lines, unread


def _is_day_first(text: str) -> bool:
    match = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d{2})", text)
    return bool(match and int(match[1]) > 12)


def _day(cell: object, day_first: bool) -> date | None:
    if isinstance(cell, datetime):
        return cell.date()
    if isinstance(cell, date):
        return cell
    text = _words(cell).replace(",", "").removeprefix("'")
    slashed = ("%d/%m/%Y", "%d/%m/%y") if day_first else ("%m/%d/%Y", "%m/%d/%y")
    text = re.sub(r"[.-]", "/", text) if re.fullmatch(r"\d{1,2}[.-]\d{1,2}[.-]\d{2,4}", text) else text
    for pattern in ("%Y-%m-%d", "%Y/%m/%d", "%Y%m%d", *slashed, "%b %d %Y", "%B %d %Y", "%d %b %Y", "%d %B %Y", "%d-%b-%Y"):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            continue
    return None


def reconciliation_table(found: dict) -> tuple[list[str], list[tuple[list[Cell], int, bool]]]:
    """What fell off on each side, and how that explains the two balances."""
    header = ["", "Date", "Number", "Name", "Description", "Amount"]
    through = found["last"]

    def total(name: str, amount: Decimal) -> tuple[list[Cell], int, bool]:
        return [name, through, None, None, None, amount], 0, True

    rows = [total("Balance in the ledger", found["balance"])]
    rows += [
        (["In the ledger, not on the statement", line["day"], line["label"], line["party"], line["memo"], line["amount"]], 1, False)
        for line in found["only_in_ledger"]
    ]
    rows += [
        (["On the statement, not in the ledger", line["day"], None, None, line["description"], line["amount"]], 1, False)
        for line in found["only_on_statement"]
    ]
    rows += [
        total("Total in the ledger only", found["only_in_ledger_total"]),
        total("Total on the statement only", found["only_on_statement_total"]),
        total("Balance the statement should have", found["expected"]),
        total("Balance on the statement", found["closing"]),
        total("Unexplained", found["unexplained"]),
    ]
    return header, rows
