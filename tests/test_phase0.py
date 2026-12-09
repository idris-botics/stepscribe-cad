"""Phase 0: scaffolding, schema contract, no-network rule."""

from __future__ import annotations

import ast
import json
from pathlib import Path

from typer.testing import CliRunner

from stepscribe import __version__
from stepscribe.cli import app
from stepscribe.geometry.occ_utils import occt_version
from stepscribe.models.schema import json_schema

PKG = Path(__file__).parent.parent / "stepscribe"
BANNED = {
    "requests",
    "httpx",
    "urllib3",
    "aiohttp",
    "socket",
    "openai",
    "anthropic",
    "google",
    "ollama",
    "http",
}


def test_ocp_imports_and_reports_version() -> None:
    import OCP  # noqa: F401

    assert occt_version().startswith(("7.", "8."))


def test_cli_version_prints_occt() -> None:
    result = CliRunner().invoke(app, ["version"])
    assert result.exit_code == 0
    assert __version__ in result.output
    assert occt_version() in result.output


def test_no_network_or_llm_imports_in_core() -> None:
    """Rule 3: nothing outside stepscribe/llm may import an LLM SDK or a network library."""
    offenders = []
    for path in PKG.rglob("*.py"):
        if {"llm", "ui"} & set(path.relative_to(PKG).parts):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for n in names:
                if n.split(".")[0] in BANNED or n.startswith("urllib.request"):
                    offenders.append(f"{path.name}: {n}")
    assert not offenders, offenders


def test_json_schema_export_is_current() -> None:
    exported = json.loads(
        (PKG.parent / "schema" / "report.schema.json").read_text(encoding="utf-8")
    )
    assert exported == json_schema(), "run: stepscribe schema -o schema/report.schema.json"


def test_schema_forbids_extra_fields() -> None:
    defs = json_schema()["$defs"]
    assert all(
        d.get("additionalProperties") is False for d in defs.values() if d.get("type") == "object"
    )


def test_ui_only_listens_on_loopback() -> None:
    """The UI is exempt from the no-network scan because it is a local server: prove it is local."""
    source = (PKG / "ui" / "server.py").read_text(encoding="utf-8")
    assert '("127.0.0.1", port)' in source
    assert "0.0.0.0" not in source and '("", ' not in source
    assert "urlopen" not in source and "requests" not in source  # no outbound calls


# ------------------------------------------------------------------------------ T009: the length unit
def _unit_of(tmp_path, text: str) -> str:  # type: ignore[no-untyped-def]
    from stepscribe.io.step_reader import detect_original_unit

    path = tmp_path / "units.step"
    path.write_text(
        "ISO-10303-21;\nDATA;\n" + text + "\nENDSEC;\nEND-ISO-10303-21;\n", encoding="latin-1"
    )
    return detect_original_unit(path)


DEGREE = "#1=(CONVERSION_BASED_UNIT('DEGREE',#2)NAMED_UNIT(#3)PLANE_ANGLE_UNIT());\n"
MM = "#4=(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.));\n"
INCH = "#346 = ( CONVERSION_BASED_UNIT('INCH',#348) LENGTH_UNIT() NAMED_UNIT(#347) );\n"


def test_a_degree_unit_is_not_the_length_unit(tmp_path) -> None:  # type: ignore[no-untyped-def]
    assert _unit_of(tmp_path, DEGREE + MM) == "mm"  # it read "degree" before


def test_an_inch_unit_is_read(tmp_path) -> None:  # type: ignore[no-untyped-def]
    assert _unit_of(tmp_path, INCH) == "in"
    assert (
        _unit_of(tmp_path, "#5=(CONVERSION_BASED_UNIT('FOOT',#6)LENGTH_UNIT()NAMED_UNIT(#7));")
        == "ft"
    )


def test_every_si_prefix_is_known(tmp_path) -> None:  # type: ignore[no-untyped-def]
    def si(prefix: str) -> str:
        return f"( LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT({prefix},.METRE.) )"

    for prefix, unit in (
        (".MICRO.", "um"),
        (".DECI.", "dm"),
        (".NANO.", "nm"),
        (".MILLI.", "mm"),
        (".CENTI.", "cm"),
        (".KILO.", "km"),
        ("$", "m"),
    ):
        assert _unit_of(tmp_path, si(prefix)) == unit, prefix


def test_a_degree_before_an_inch_length_unit_gives_inch(tmp_path) -> None:  # type: ignore[no-untyped-def]
    assert _unit_of(tmp_path, DEGREE + INCH) == "in"


def test_the_conversion_unit_wins_over_the_mm_that_defines_it(tmp_path) -> None:  # type: ignore[no-untyped-def]
    base = "#349=(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.));\n"
    assert _unit_of(tmp_path, base + INCH) == "in"  # the base unit comes first in the file
    assert _unit_of(tmp_path, INCH + base) == "in"


def test_the_unit_the_context_lists_is_the_one_used(tmp_path) -> None:  # type: ignore[no-untyped-def]
    metre = "#10=(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT($,.METRE.));\n"
    context = "#20=(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNIT_ASSIGNED_CONTEXT((#4,#1))REPRESENTATION_CONTEXT('a','b'));\n"
    assert (
        _unit_of(tmp_path, metre + DEGREE + MM + context) == "mm"
    )  # not the first length unit in the file


def test_a_large_file_is_read_in_pieces_and_still_answers(tmp_path) -> None:  # type: ignore[no-untyped-def]
    filler = "".join(
        f"#{n}=CARTESIAN_POINT('',(0.,0.,{n}.));\n" for n in range(1000, 1000 + 130_000)
    )
    text = DEGREE + MM + filler  # about 5 MB, the unit lines are in the first 64 kB
    assert len(text) > 4_000_000
    assert _unit_of(tmp_path, text) == "mm"
    assert _unit_of(tmp_path, filler + INCH) == "in"  # a unit after the first chunk boundary


def test_an_existing_inch_fixture_still_reads_in(analyses) -> None:  # type: ignore[no-untyped-def]
    assert analyses("cube_1in").report.meta.original_length_unit == "in"


# ------------------------------------------------------------------------------ T018: IDs sort by number
def test_ids_sort_by_number() -> None:
    from stepscribe.ids import id_key

    assert sorted(["PRT1000", "PRT101", "PRT100", "PRT002"], key=id_key) == [
        "PRT002",
        "PRT100",
        "PRT101",
        "PRT1000",
    ]
    assert sorted(["F10000", "F9999", "F0001"], key=id_key) == ["F0001", "F9999", "F10000"]
    assert sorted(["INS10", "H001", "INS2"], key=id_key) == ["H001", "INS2", "INS10"]
    assert id_key("none") == ("none", -1, "none")  # no digits: sorts by its text


def test_part_order_with_1200_parts() -> None:
    from stepscribe.analysis import assign_part_ids
    from stepscribe.ids import id_key

    class Fake:
        def __init__(self, n: int) -> None:
            self.name = f"part_{n:04d}"
            self.content_hash = f"{n:016x}"
            self.id = ""

    parts = [Fake(n) for n in range(1200)]
    assign_part_ids(parts)  # type: ignore[arg-type]
    ordered = sorted(parts, key=lambda p: id_key(p.id))
    assert ordered[999].id == "PRT1000"
    assert [p.id for p in ordered[:3]] == ["PRT001", "PRT002", "PRT003"]
    assert [p.name for p in ordered] == sorted(
        p.name for p in parts
    )  # numeric order is name order here
