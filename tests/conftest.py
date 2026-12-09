"""Shared fixtures: generated STEP files, cached analyses and golden-file helpers."""

from __future__ import annotations

import os
import sys
from functools import cache
from pathlib import Path

import pytest
from hypothesis import HealthCheck, settings

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT / "fixtures"))
sys.path.insert(0, str(ROOT / "fixtures" / "understanding"))

from assembly_fixtures import generate_assemblies  # noqa: E402
from assembly_fixtures_u import generate_kinematic  # noqa: E402
from cutout_fixtures import generate_cutouts  # noqa: E402
from flat_fixtures import generate_flat  # noqa: E402
from generate_fixtures import generate_all  # noqa: E402
from mechanism_fixtures import generate_mechanisms  # noqa: E402
from multi_fixtures import generate_multi  # noqa: E402
from pack_issue_fixtures import generate_pack_issue_fixtures  # noqa: E402
from part_fixtures import generate_parts  # noqa: E402
from risk_fixtures import generate_risks  # noqa: E402

from stepscribe.analysis import AnalyzeOptions  # noqa: E402
from stepscribe.api import Analysis, analyze_full  # noqa: E402

GOLDEN_DIR = ROOT / "golden"

# Property tests (D8): every example builds and analyses a STEP file, so the budget is small and there is no deadline.
# In CI the examples are derandomized: the same run every time, so a red build is never a lucky draw.
# A random run for a nightly search: ``pytest --hypothesis-profile=search``. It says derandomize=False itself, because where
# ``CI`` is set Hypothesis derandomizes by default, and a profile that leaves it unsaid would repeat the same examples.
_QUIET = [HealthCheck.too_slow, HealthCheck.function_scoped_fixture]
settings.register_profile("default", max_examples=6, deadline=None, suppress_health_check=_QUIET)
settings.register_profile(
    "ci", parent=settings.get_profile("default"), derandomize=True, print_blob=True
)
settings.register_profile(
    "search",
    max_examples=60,
    deadline=None,
    suppress_health_check=_QUIET,
    print_blob=True,
    derandomize=False,
)
settings.load_profile("ci" if os.environ.get("CI") else "default")


def _slow_ids() -> set[str]:
    listed = (ROOT / "slow_tests.txt").read_text(encoding="utf-8").splitlines()
    return {line.strip() for line in listed if line.strip() and not line.startswith("#")}


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--update-golden", action="store_true", help="rewrite golden files")


@pytest.fixture(autouse=True)
def _not_headless():  # type: ignore[no-untyped-def]
    """Building the MCP server marks the process headless; keep that from leaking between tests."""
    import os

    os.environ.pop("STEPSCRIBE_HEADLESS", None)
    yield
    os.environ.pop("STEPSCRIBE_HEADLESS", None)


@pytest.fixture(autouse=True)
def _private_cache(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No test reads or fills the real per-user result cache."""
    monkeypatch.setenv("STEPSCRIBE_CACHE", str(tmp_path_factory.mktemp("stepscribe_cache")))


@pytest.fixture(scope="session")
def step_files() -> dict[str, Path]:
    """Generate every STEP fixture once per session."""
    paths = generate_all()
    paths.update(generate_assemblies())
    paths.update(generate_parts())
    paths.update(generate_cutouts())
    paths.update(generate_kinematic())
    paths.update(generate_mechanisms())
    paths.update(generate_risks())
    paths.update(generate_pack_issue_fixtures())
    paths.update(generate_multi())
    paths.update(generate_flat())
    return paths


@pytest.fixture(scope="session")
def analyses(step_files: dict[str, Path]):  # type: ignore[no-untyped-def]
    """Cached ``analyze_full`` results keyed by fixture name."""

    @cache
    def get(name: str) -> Analysis:
        return analyze_full(step_files[name], AnalyzeOptions(no_timestamp=True))

    return get


@pytest.fixture
def golden(request: pytest.FixtureRequest):  # type: ignore[no-untyped-def]
    """Compare text against ``tests/golden/<name>``; ``--update-golden`` rewrites it."""
    update = request.config.getoption("--update-golden")

    def check(name: str, text: str) -> None:
        path = GOLDEN_DIR / name
        if update or not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
            return
        assert text == path.read_text(encoding="utf-8"), (
            f"{name} differs from golden; rerun with --update-golden"
        )

    return check


VTK_ONLY = (
    "test_render_window_reuse.py"  # about VTK's windows: the software renderer cannot stand in
)
RENDER_FILES = {
    "test_image_contacts.py",
    "test_image_counterbore_flat.py",
    "test_image_features.py",
    "test_image_hole_map.py",
    "test_image_kinematic.py",
    "test_image_links.py",
    "test_image_ranges.py",
    "test_image_section.py",
    "test_image_sets.py",
    "test_image_three_view.py",
    "test_image_walls.py",
    "test_image_no_names.py",
    "test_image_weak_spots.py",
    "test_render.py",
    "test_no_clipping.py",
    "test_export.py",
    "test_understanding_pack.py",
    "test_mcp_stdio_drawing.py",
}
RENDER_TESTS = {
    "test_image_tools_return_small_pngs_and_panel_text",
    "test_section_and_render_return_png",
    "test_page_and_upload_flow",
    "test_the_image_set_decides_which_images_the_page_lists[basic-False]",
    "test_the_image_set_decides_which_images_the_page_lists[standard-True]",
    "test_interview_over_http",
    # the detail, inside, section-sheet and include-group tests that draw a picture (the other tests of those files are text)
    "test_detail_view_scale_is_fixed_by_the_feature",
    "test_detail_view_marks_scale_and_dimensions",
    "test_detail_views_are_capped_and_listed",
    "test_detail_view_is_deterministic",
    "test_only_the_chosen_groups_are_written",
    "test_dimensions_gives_the_drawing_and_the_text",
    "test_an_opened_picture_of_two_stacked_plates",
    "test_the_below_sheet_is_made_for_a_part",
    "test_the_cut_sheet_is_drawn_and_captioned",
    # tests/test_render_window_reuse.py (its platform test needs no drawing; these four need VTK itself)
    "test_one_window_draws_what_a_window_per_drawing_draws",
    "test_an_earlier_picture_is_not_changed_by_a_later_drawing",
    "test_a_failed_drawing_does_not_leave_its_window_in_use",
    "test_drawing_many_pictures_does_not_keep_their_memory",
}


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Mark the slowest tests `slow` (``pytest -m "not slow"`` is the fast local run); skip the
    image tests where nothing can draw, and the tests of VTK itself where VTK cannot (bare CI VMs)."""
    from stepscribe.render.raster import rendering_available, vtk_available

    slow = _slow_ids()
    for item in items:
        if item.nodeid in slow:
            item.add_marker(pytest.mark.slow)
    drawing, vtk = rendering_available(), vtk_available()
    if drawing and vtk:
        return
    skip = pytest.mark.skip(reason="off-screen rendering is not available on this machine")
    for item in items:
        name = Path(str(item.fspath)).name
        listed = name in RENDER_FILES or item.name in RENDER_TESTS
        if listed and (not drawing or name == VTK_ONLY):
            item.add_marker(skip)
