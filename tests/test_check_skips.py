"""The CI guard that keeps the POSIX-only tests from being skipped on Linux and macOS."""

from __future__ import annotations

import importlib.util
import xml.etree.ElementTree as ET  # noqa: S405 - pytest's own output
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).parent.parent / "scripts" / "check_skips.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_skips", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _junit(tmp_path: Path, *reasons: str) -> str:
    cases = "".join(
        f'<testcase classname="t.mod" name="test_{i}"><skipped type="pytest.skip" '
        f'message="{reason}"/></testcase>'
        for i, reason in enumerate(reasons)
    )
    path = tmp_path / "junit.xml"
    path.write_text(f"<testsuites><testsuite>{cases}</testsuite></testsuites>", encoding="utf-8")
    return str(path)


@pytest.mark.parametrize("reason", ["POSIX permissions", "needs symlinks", "POSIX process groups"])
def test_posix_tests_may_only_be_skipped_on_windows(tmp_path: Path, reason: str) -> None:
    mod = _load()
    xml = _junit(tmp_path, reason)
    assert mod.unexpected_skips(xml, "win32") == []
    assert len(mod.unexpected_skips(xml, "linux")) == 1
    assert len(mod.unexpected_skips(xml, "darwin")) == 1


@pytest.mark.parametrize("reason", ["needs Windows PowerShell", "Windows console API"])
def test_windows_only_tests_may_be_skipped_everywhere_else(tmp_path: Path, reason: str) -> None:
    mod = _load()
    xml = _junit(tmp_path, reason)
    assert mod.unexpected_skips(xml, "linux") == []
    assert mod.unexpected_skips(xml, "darwin") == []
    assert mod.unexpected_skips(xml, "win32"), "on Windows these must run"


def test_a_missing_report_says_pytest_did_not_finish(tmp_path: Path, capsys) -> None:  # type: ignore[no-untyped-def]
    mod = _load()
    assert mod.main(["check_skips.py", str(tmp_path / "junit.xml")]) == 1
    assert "did not run to the end" in capsys.readouterr().out


def test_a_missing_optional_dependency_is_never_an_allowed_skip(tmp_path: Path) -> None:
    mod = _load()
    xml = _junit(tmp_path, "could not import 'psutil': No module named 'psutil'")
    for platform in ("linux", "darwin", "win32"):
        assert mod.unexpected_skips(xml, platform), platform


def test_rendering_may_not_be_skipped_on_linux(tmp_path: Path) -> None:
    mod = _load()
    xml = _junit(tmp_path, "off-screen rendering is not available on this machine")
    assert mod.unexpected_skips(xml, "linux")
    assert mod.unexpected_skips(xml, "darwin") == []


def test_ci_runs_the_guard_and_provides_node_and_psutil() -> None:
    root = Path(__file__).parent.parent
    ci = (root / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "--junitxml=junit.xml" in ci and "scripts/check_skips.py junit.xml" in ci
    assert "actions/setup-node" in ci
    assert "psutil" in (root / "pyproject.toml").read_text(encoding="utf-8")


def test_ci_and_release_run_the_whole_suite_not_the_fast_subset() -> None:
    """`-m "not slow"` is for local runs only: nothing may deselect tests by default or in CI."""
    root = Path(__file__).parent.parent
    for flow in ("ci.yml", "release.yml"):
        text = (root / ".github" / "workflows" / flow).read_text(encoding="utf-8")
        for line in text.splitlines():
            if "pytest" in line:
                assert "-m " not in line and "slow" not in line, f"{flow}: {line.strip()}"
    options = (
        (root / "pyproject.toml").read_text(encoding="utf-8").split("[tool.pytest.ini_options]")[1]
    )
    options = options.split("\n[", 1)[0]
    addopts = [line for line in options.splitlines() if line.startswith("addopts")]
    assert addopts == ['addopts = "-q"'], addopts


def test_deselected_tests_are_not_counted_as_skips(tmp_path: Path) -> None:
    """A deselected test is absent from the junit file, so it is neither a skip nor a failure."""
    import subprocess
    import sys

    mod = _load()
    (tmp_path / "test_two.py").write_text(
        "import pytest\n\n@pytest.mark.slow\ndef test_slow(): pass\n\ndef test_fast(): pass\n",
        encoding="utf-8",
    )
    junit = tmp_path / "junit.xml"
    subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-m", "not slow",
         f"--junitxml={junit}", "-o", "markers=slow: x", str(tmp_path / "test_two.py")],
        check=True, capture_output=True, cwd=tmp_path,
    )  # fmt: skip
    names = [
        c.get("name")
        for c in ET.parse(junit).iter("testcase")  # noqa: S314 - pytest's own output
    ]
    assert names == ["test_fast"]
    assert mod.unexpected_skips(str(junit), "linux") == []
    assert mod.main(["check_skips.py", str(junit)]) == 0


def test_the_optional_yourdfpy_test_may_be_skipped_everywhere(tmp_path: Path) -> None:
    mod = _load()
    xml = _junit(tmp_path, "yourdfpy is not installed (optional: install it yourself)")
    for platform in ("linux", "darwin", "win32"):
        assert mod.unexpected_skips(xml, platform) == []


def test_robot_extra_skips_are_allowed_except_in_the_robot_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = _load()
    xml = _junit(tmp_path, "the robot extra is not installed")
    monkeypatch.delenv("STEPSCRIBE_REQUIRE_ROBOT", raising=False)
    for platform in ("linux", "darwin", "win32"):
        assert mod.unexpected_skips(xml, platform) == []
    monkeypatch.setenv("STEPSCRIBE_REQUIRE_ROBOT", "1")  # the `robot` CI job
    for platform in ("linux", "darwin", "win32"):
        assert len(mod.unexpected_skips(xml, platform)) == 1


def test_the_macos_only_memory_test_may_not_be_skipped_on_macos(tmp_path: Path) -> None:
    mod = _load()
    xml = _junit(tmp_path, "only on macOS: it reads the real vm_stat")
    assert mod.unexpected_skips(xml, "linux") == []
    assert mod.unexpected_skips(xml, "win32") == []
    assert len(mod.unexpected_skips(xml, "darwin")) == 1  # on macOS it must run


def test_the_linux_only_memory_test_may_not_be_skipped_on_linux(tmp_path: Path) -> None:
    mod = _load()
    xml = _junit(tmp_path, "only on Linux: it reads the real /proc/meminfo")
    assert mod.unexpected_skips(xml, "darwin") == []
    assert mod.unexpected_skips(xml, "win32") == []
    assert len(mod.unexpected_skips(xml, "linux")) == 1  # on Linux it must run


def _junit_cases(tmp_path: Path, cases: dict[str, str | None]) -> str:
    """name -> skip reason, or None for a test that ran."""
    body = "".join(
        f'<testcase classname="t.mod" name="{name}">'
        + (f'<skipped type="pytest.skip" message="{reason}"/>' if reason else "")
        + "</testcase>"
        for name, reason in cases.items()
    )
    path = tmp_path / "junit_cases.xml"
    path.write_text(f"<testsuites><testsuite>{body}</testsuite></testsuites>", encoding="utf-8")
    return str(path)


def test_the_picture_tests_that_must_run_on_linux_are_the_ones_conftest_skips_without_opengl() -> (
    None
):
    """The list in the guard and the skip list of tests/conftest.py must not drift apart."""
    conftest = Path(__file__).parent / "conftest.py"
    spec = importlib.util.spec_from_file_location("conftest_for_check_skips", conftest)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert set(_load().MUST_RUN_ON_LINUX) <= set(mod.RENDER_TESTS)


def test_on_linux_a_missing_or_skipped_picture_test_is_a_failure(tmp_path: Path) -> None:
    guard = _load()
    names = guard.MUST_RUN_ON_LINUX
    ok = _junit_cases(tmp_path, dict.fromkeys(names))
    assert guard.missing_must_run(ok, "linux") == []
    one_gone = _junit_cases(tmp_path, dict.fromkeys(names[1:]))
    assert guard.missing_must_run(one_gone, "linux") == [f"{names[0]}: not in the report"]
    one_skipped = _junit_cases(tmp_path, {**dict.fromkeys(names), names[2]: guard.NO_GL[0]})
    assert guard.missing_must_run(one_skipped, "linux") == [f"{names[2]}: skipped"]


def test_off_linux_the_picture_tests_may_be_skipped_for_the_allowed_reason_only(
    tmp_path: Path,
) -> None:
    guard = _load()
    skipped = _junit_cases(tmp_path, dict.fromkeys(guard.MUST_RUN_ON_LINUX, guard.NO_GL[0]))
    for platform in ("win32", "darwin"):
        assert guard.missing_must_run(skipped, platform) == []
        assert guard.unexpected_skips(skipped, platform) == []
    other = _junit_cases(tmp_path, {guard.MUST_RUN_ON_LINUX[0]: "a different reason"})
    assert guard.unexpected_skips(other, "win32")  # any other reason is still refused


def test_the_skips_are_printed_by_reason(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    guard = _load()
    path = _junit_cases(tmp_path, {"a": guard.NO_GL[0], "b": guard.NO_GL[0], "c": None})
    assert guard.skips_by_reason(path) == {guard.NO_GL[0]: 2}


def test_main_requires_the_picture_tests_only_when_asked_and_only_on_linux(tmp_path: Path) -> None:
    """The robot job runs two test files and must not be failed for the others; the full-suite jobs pass the flag."""
    guard = _load()
    flag = guard.FULL_SUITE_FLAG
    some = _junit_cases(tmp_path, {"test_something_else": None})
    assert (
        guard.main(["check_skips.py", some], platform="linux") == 0
    )  # no flag: nothing is required
    assert (
        guard.main(["check_skips.py", some, flag], platform="linux") == 1
    )  # the flag: the nine are missing
    assert (
        guard.main(["check_skips.py", flag, some], platform="win32") == 0
    )  # off Linux the flag requires nothing
    all_there = _junit_cases(tmp_path, dict.fromkeys(guard.MUST_RUN_ON_LINUX))
    assert guard.main(["check_skips.py", all_there, flag], platform="linux") == 0


def test_the_jobs_that_run_the_whole_suite_pass_the_flag_and_the_robot_job_does_not() -> None:
    root = Path(__file__).parent.parent / ".github" / "workflows"
    ci = (root / "ci.yml").read_text(encoding="utf-8")
    release = (root / "release.yml").read_text(encoding="utf-8")
    assert release.count("check_skips.py junit.xml --require-picture-tests") == 1
    assert ci.count("check_skips.py junit.xml --require-picture-tests") == 1  # the test job only
    assert ci.count("check_skips.py junit.xml") == 2  # the robot job runs it without the flag
