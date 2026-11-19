"""R0: instance names come from the product, not from assembly-tree occurrence labels like NAUO4."""

from __future__ import annotations


def test_occurrence_labels_are_replaced_by_the_product_name(analyses) -> None:  # type: ignore[no-untyped-def]
    report = analyses("occurrence_label_assembly").report
    assert report.assembly is not None
    names = sorted(i.path.rsplit("/", 1)[-1] for i in report.assembly.instances)
    assert names == ["Holder", "LINK3", "LINK6"], names


def test_a_meaningful_instance_label_is_kept(analyses) -> None:  # type: ignore[no-untyped-def]
    """Only occurrence-style labels are replaced: 'Holder' (an instance of LINK2) stays."""
    report = analyses("occurrence_label_assembly").report
    assert report.assembly is not None
    assert any(i.path.endswith("/Holder") for i in report.assembly.instances)


# ------------------------------------------------------------------------------ T012: unique paths
from pathlib import Path  # noqa: E402

from assembly_fixtures import Node, write_assembly  # noqa: E402
from build123d import Box, Location  # noqa: E402

from stepscribe.io.step_reader import read_step  # noqa: E402


def _tricky(tmp_path: Path) -> Path:
    return write_assembly(
        tmp_path / "tricky.step",
        {"Bolt:2": Box(5, 5, 5), "Bolt": Box(5, 5, 6), "a/b": Box(3, 3, 3)},
        Node(
            "Root",
            children=[
                Node("Bolt:2", "Bolt:2", Location((0, 0, 0))),
                Node("Bolt", "Bolt", Location((20, 0, 0))),
                Node("Bolt", "Bolt", Location((40, 0, 0))),
                Node("a/b", "a/b", Location((60, 0, 0))),
                Node("a", children=[Node("b", "Bolt", Location((80, 0, 0)))]),
            ],
        ),
    )


def test_instance_paths_are_unique(tmp_path: Path) -> None:
    paths = [i.path for i in read_step(_tricky(tmp_path)).instances]
    assert len(paths) == 5 and len(set(paths)) == len(paths), paths


def test_a_slash_in_a_name_is_not_a_level(tmp_path: Path) -> None:
    paths = [i.path for i in read_step(_tricky(tmp_path)).instances]
    slashed = [p for p in paths if p.endswith("a-b")]
    assert slashed == ["Root/a-b"]
    assert slashed[0].count("/") == 1
    # the sub-assembly "a" holding "b" keeps its two levels: a different path from the one for "a/b"
    assert "Root/a/b" in paths


def test_ordinary_repeated_names_are_numbered_as_before(tmp_path: Path) -> None:
    path = write_assembly(
        tmp_path / "three.step",
        {"Cube": Box(5, 5, 5)},
        Node(
            "Row",
            children=[Node("X", "Cube", Location((20.0 * k, 0, 0))) for k in range(3)],
        ),
    )
    assert sorted(i.path for i in read_step(path).instances) == ["Row/X", "Row/X:2", "Row/X:3"]


def test_existing_fixture_paths_are_unchanged(step_files) -> None:  # type: ignore[no-untyped-def]
    """Taken from the output before the change."""
    assert sorted(i.path for i in read_step(step_files["two_plates_assembly"]).instances) == [
        "TwoPlates/BasePlate",
        "TwoPlates/TopPlate",
    ]
    assert sorted(i.path for i in read_step(step_files["nested_assembly"]).instances) == [
        "Robot/Arm/Gripper/FingerL",
        "Robot/Arm/Gripper/FingerR",
        "Robot/Base",
    ]
