# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""The bill of materials as a spreadsheet-ready file, ``data/bom.csv`` (T042).

One row per line of ``report.assembly.bom``. Every column is a field the report already holds; a value the report does not
have is an empty cell, never 0. Text cells that a spreadsheet would run as a formula (a part name comes from the STEP
file) start with a single quote.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

from stepscribe.describe.phrases import fmt
from stepscribe.models.schema import BOMLine, Part, Report

COLUMNS = [
    "part_id",
    "name",
    "quantity",
    "category",
    "mass_each_g",
    "mass_total_g",
    "hardware_label",
    "material",
    "material_source",
    "size_mm",
]
FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")
MASS_DECIMALS = 3
SIZE_DECIMALS = 1


def safe_cell(text: str) -> str:
    """*text* with a leading single quote when a spreadsheet would read it as a formula."""
    return "'" + text if text.startswith(FORMULA_STARTS) else text


def _number(value: float | None, decimals: int) -> str:
    return "" if value is None else fmt(value, decimals)


def _size(part: Part) -> str:
    s = part.bbox.size
    return " x ".join(fmt(v, SIZE_DECIMALS) for v in sorted((s.x, s.y, s.z)))


def bom_row(line: BOMLine, part: Part | None) -> dict[str, str]:
    """One row, every cell already text."""
    total = None if line.mass_each_g is None else line.quantity * line.mass_each_g
    row = {
        "part_id": line.part_id,
        "name": safe_cell(line.name),
        "quantity": str(line.quantity),
        "category": line.category,
        "mass_each_g": _number(line.mass_each_g, MASS_DECIMALS),
        "mass_total_g": _number(total, MASS_DECIMALS),
        "hardware_label": "",
        "material": "",
        "material_source": "",
        "size_mm": "",
    }
    if part is not None:
        row["hardware_label"] = safe_cell(part.hardware_guess or "")
        row["material"] = safe_cell(part.mass.material_assumed or "")
        row["material_source"] = (
            "" if part.mass.material_source == "none" else part.mass.material_source
        )
        row["size_mm"] = _size(part)
    return row


def bom_csv(report: Report) -> str | None:
    """The CSV text (with a byte-order mark, which spreadsheets need to read UTF-8), or None without an assembly."""
    if report.assembly is None or not report.assembly.bom:
        return None
    parts = {p.id: p for p in report.parts}
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    for line in report.assembly.bom:
        writer.writerow(bom_row(line, parts.get(line.part_id)))
    return out.getvalue()


def write_bom_csv(report: Report, path: Path) -> Path | None:
    """Write ``bom.csv`` to *path*; nothing is written (no empty file) for a single part."""
    text = bom_csv(report)
    if text is None:
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8-sig"))
    return path
