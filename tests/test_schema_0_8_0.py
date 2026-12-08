# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""The one bump after 0.7.0 (docs/schema_0_8_0.md): what it lists is in the schema, optional, and the version agrees."""

from __future__ import annotations

import json
import re
from pathlib import Path

from stepscribe.models.schema import SCHEMA_VERSION

ROOT = Path(__file__).resolve().parent.parent
DOC = (ROOT / "docs" / "schema_0_8_0.md").read_text(encoding="utf-8")
SCHEMA = json.loads((ROOT / "schema" / "report.schema.json").read_text(encoding="utf-8"))
DEFS = SCHEMA["$defs"]

ADDED = {
    "Part": ["uid", "inside"],
    "Instance": ["uid"],
    "Hole": ["web_to_next_hole_mm"],
    "Cutout": ["role", "facing", "opens_toward"],
    "AssemblyInfo": ["mates", "joins"],
    "StepData": ["tolerances", "datums"],
}


def test_the_status_and_the_version_move_together() -> None:
    status = re.search(r"^Status: (.+)$", DOC, re.MULTILINE)
    assert status is not None
    pending = status.group(1).startswith("pending")
    assert pending or status.group(1) == "released in 0.8.0"
    assert (SCHEMA_VERSION == "0.7.0") if pending else (SCHEMA_VERSION == "0.8.0")
    assert SCHEMA["properties"]["meta"] is not None


def test_every_added_field_is_in_the_schema_listed_in_the_document_and_optional() -> None:
    for model, fields in ADDED.items():
        for name in fields:
            assert name in DEFS[model]["properties"], f"{model}.{name}"
            assert name not in DEFS[model].get("required", []), f"{model}.{name} must be optional"
            assert f"`{model}.{name}`" in DOC or f"`{name}`" in DOC, (
                f"{model}.{name} is not in the document"
            )
    for new_def in ("Mate", "PartJoin", "InsideFacts", "PmiTolerance", "PmiDatum"):
        assert new_def in DEFS


def test_the_overlap_kind_is_in_the_schema() -> None:
    assert "overlap" in json.dumps(DEFS["Contact"]["properties"]["kind"])
    assert "`overlap`" in DOC


def test_a_report_written_under_0_7_0_still_loads() -> None:
    from stepscribe.models.schema import Report

    golden = ROOT / "tests" / "golden" / "plate_4xM3.report.json"
    data = json.loads(golden.read_text(encoding="utf-8"))
    data["meta"]["schema_version"] = "0.7.0"
    for part in data["parts"]:
        part.pop("uid", None)
        for hole in part["holes"]:
            hole.pop("web_to_next_hole_mm", None)
    assert Report.model_validate(data).meta.schema_version == "0.7.0"
