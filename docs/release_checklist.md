# Release checklist

Nothing is tagged, bumped or uploaded to PyPI until every line below is true.

1. The release branch (for example `release/v2.1`) is green on Ubuntu, Windows **and macOS** for Python 3.11, 3.12, 3.13 and 3.14. Pull requests run
   Ubuntu and Windows only (macOS runners are slow); run the full matrix by hand:
   `gh workflow run ci.yml --ref <the release branch>`, then check every job (`test` and `robot`, nine each,
   and `isolated-build`).
2. The **final release pull request head** has the same green macOS run (`gh workflow run ci.yml --ref <its branch>`).
   A green run on the release branch alone is not enough: the head that is tagged is the head that was tested.
3. `python scripts/check_release.py` and `python scripts/check_skips.py junit.xml` pass; no test was skipped
   or weakened to get there.
4. The CHANGELOG lists every deliberate change and the schema file is regenerated.
5. The built files are right: `python -m build`, then `python scripts/check_release.py --dist dist` (the wheel holds the
   license and `stepscribe/schema/report.schema.json`; the sdist holds only the allowed top-level entries; the skill zip
   holds `SKILL.md` and the license).
6. The version is the same in every site: `stepscribe/__init__.py`, `plugins/stepscribe/.claude-plugin/plugin.json` and
   `.claude-plugin/marketplace.json` (`check_release.py` compares them), and the CHANGELOG heading is renamed from
   "Unreleased".
7. A release candidate goes first (`2.2.0rc1`): bump, tag and let it publish, install it from PyPI into a clean
   environment (`pip install --pre stepscribe-cad==2.2.0rc1`), run `stepscribe doctor` and one export, and only then
   prepare the final version. Read the open points in `docs/release_2.2.0_draft.md` first: a candidate tag publishes.
8. Only then: version bump, tag, build, PyPI upload, each as its own approved step.

## Docs pages to refresh in the final release PR

Together with the CHANGELOG and README, check each of these against the release (numbers, wording, commands):

- `docs/images.md` (image sets and their time and size)
- `docs/kinematics.md` (links, joints, pivots)
- `docs/robot_validation.md` (the `[robot]` extra, MuJoCo, the macOS Intel limit)
- `docs/step_data.md` (what a STEP file already carries: colour, material, layers)
- `docs/mass_distribution.md` (principal inertia, static holding torque, which way gravity points)
- `docs/release_checklist.md` (this page)


## Dated reminders

- **Bump the action pins before the release candidate (written 2026-11-27, owner decision).** After the matrix is green and
  before `2.2.0rc1`, in a separate pull request, one action at a time, with each new SHA checked against the action's own
  release tag (`gh api repos/<owner>/<repo>/git/ref/tags/<tag>`, and for an annotated tag the same SHA through
  `git/tags/<sha>`; the workflow comment names the tag). Today the pins are `actions/checkout` v4.4.0,
  `actions/setup-python` v5.6.0, `actions/setup-node` v4.4.0, `actions/upload-artifact` v4.6.2,
  `actions/download-artifact` v4.3.0, `softprops/action-gh-release` v2.6.2 (`pypa/gh-action-pypi-publish` v1.14.3 is the
  latest). GitHub made Node 24 the default for actions on 2026-06-16 and removed Node 20 from the runners on
  2026-09-23 (https://github.blog/changelog/2025-09-19-deprecation-of-node-20-on-github-actions-runners/); the v4 and v5
  actions above still run only because GitHub forces them onto Node 24, which every CI log says in a warning.
  **Done (2026-12-07):** the pins were bumped and checked in pull request #50, with the other changes to
  the workflows that came with it; the list above is the state before it.
