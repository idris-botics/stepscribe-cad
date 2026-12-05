# Contributing to stepscribe

## License and CLA

stepscribe is licensed under the [GNU AGPL-3.0](LICENSE) and is also offered under a commercial license (see [COMMERCIAL.md](COMMERCIAL.md)). To make that possible, every contributor signs the [CLA](CLA.md), which lets the maintainer relicense contributions. When you open your first pull request, a bot asks you to sign by commenting on the PR. You only sign once.

Every Python file under `stepscribe/` starts with the SPDX line `# SPDX-License-Identifier: AGPL-3.0-only` and a copyright line. Keep them on new files.

## Development

```
python -m venv .venv
.venv\Scripts\activate          # Windows; on Linux/macOS: source .venv/bin/activate
pip install -e ".[dev,mcp]"
pytest
ruff check .
mypy
```

`python scripts/run_tests.py [pytest arguments]` runs pytest with one progress bar (percent, failures so far, time left) instead of dots. The full suite takes about 25 minutes. For a fast local run use `pytest -m "not slow"`: it skips the slowest tests (listed in `tests/slow_tests.txt`, over half of a full run's time). CI and releases run everything; `tests/test_slow_list.py` fails if a listed test is renamed or removed.

Property tests use `hypothesis` (a dev dependency). Locally a property test tries 6 examples; in CI (`CI` is set) the examples are derandomized, so a red build is never a lucky draw. To search harder, run `pytest --hypothesis-profile=search` (60 examples each, random); a failure prints a `reproduce_failure` blob and the falsifying example, and the seed goes into the fixed list in `tests/corpus`. `.github/workflows/nightly.yml` runs this search every night (and by hand), never on a pull request; when it fails, download the run's `property-search-<run id>` artifact: `search.log` holds the blob, and the `.hypothesis` folder, put in the repository root, makes a local run replay the failing example first.

`python scripts/bench.py` times the stages of five fixtures (three runs each, in fresh processes with an empty cache) and appends one JSON line per run to `bench.jsonl`, then prints the median total and the slowest stage of each. Use `--fixtures NAME ...`, `--repeat N`, `--out FILE`, `--images` for a pass with images, `--stamp` to add the time of day. Run it before and after a change that should be faster or slower and compare the two files; it never fails on a threshold, since timing on a shared machine is noisy.

The agent skill lives in `skills/stepscribe/`. After changing it run `python scripts/sync_skills.py` to update the copies in `plugins/` and `.github/skills/` and the skill zip (CI fails if they differ). `python scripts/check_release.py` checks that the package, plugin and marketplace share one version.

Rules the code follows: no network or LLM calls in the core, deterministic output (the same on the same platform and dependency versions; compare numbers with a tolerance in tests that must pass on every platform, see docs/determinism.md), every number sourced from the STEP file, tests for new behaviour, full typing (mypy strict). Third-party STEP files stay out of the repository (`robot_steps/` is gitignored).

Files use LF line endings (`.gitattributes` enforces this).
