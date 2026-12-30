"""Writes what a visual shows as an Excel or CSV file."""

import csv
import io
from datetime import date
from decimal import Decimal
from typing import Any

from sections.accounting.ledger import files as sheets

EXCEL = {"money": '#,##0.00;(#,##0.00);"-"', "dollars": "#,##0;(#,##0)", "number": "#,##0.00", "whole": "#,##0", "percent": "0.0%", "date": "yyyy-mm-dd"}


def table_of(result: dict[str, Any]) -> tuple[list[str], list[str], list[tuple[list, int, bool]]]:
    """The names and kinds of the columns, and the rows as the other files have them."""
    values, heads, series = result["values"], result["heads"], result["series"]
    names = [group["name"] for group in result["groups"]]
    kinds = [group["kind"] for group in result["groups"]]
    if series:
        for head in heads:
            label = _label(head, series["kind"])
            names += [label if len(values) == 1 else f"{label}, {value['name']}" for value in values]
            kinds += [value["kind"] for value in values]
        if result["row_totals"]:
            names += ["Total" if len(values) == 1 else f"Total, {value['name']}" for value in values]
            kinds += [value["kind"] for value in values]
    else:
        names += [value["name"] for value in values]
        kinds += [value["kind"] for value in values]
    rows = []
    for place, key in enumerate(result["keys"]):
        cells = [cell for part in result["cells"][place] for cell in part] if values else []
        totals = result["row_totals"][place] if result["row_totals"] else []
        rows.append(([*key, *cells, *totals], 0, False))
    if result["total"] and result["groups"]:
        across = [cell for part in result["head_totals"] or [] for cell in part] if series else []
        blanks = [None] * (len(result["groups"]) - 1)
        if not series or len(across) == len(heads) * len(values):
            rows.append((["Total", *blanks, *across, *result["total"]], 0, True))
    return names, kinds, [([_cell(cell, kind) for cell, kind in zip(cells, kinds, strict=True)], depth, bold) for cells, depth, bold in rows]


def _label(value: Any, kind: str) -> str:
    return "(Blank)" if value is None else "Yes" if value is True else "No" if value is False else str(value)


def _cell(value: Any, kind: str) -> Any:
    if value is None or value == "Total":
        return value
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, int | float):
        return Decimal(str(value))
    if kind == "date":
        return date.fromisoformat(value)
    return str(value)


def write(format: str, company: str, title: str, about: str, result: dict[str, Any]) -> bytes:
    names, kinds, rows = table_of(result)
    if format == "csv":
        return _csv(names, kinds, rows)
    return sheets.write_excel(company, title, about, names, rows, formats=[EXCEL.get(kind) for kind in kinds])


def _csv(names: list[str], kinds: list[str], rows: list[tuple[list, int, bool]]) -> bytes:
    text = io.StringIO(newline="")
    writer = csv.writer(text)
    writer.writerow([sheets._plain(name, False) for name in names])
    for cells, _, _ in rows:
        # Numbers are as exact as they are, since another program will read them.
        writer.writerow([f"{cell:f}" if isinstance(cell, Decimal) else sheets._plain(cell, False) for cell in cells])
    return text.getvalue().encode("utf-8-sig")
