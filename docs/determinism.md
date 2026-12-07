# What "deterministic" means here

stepscribe uses no AI model and no network, and it applies fixed rules. Its output is **deterministic on the same
platform and dependency versions**: the same file with the same options gives the same bytes in `report.json` and in
the pack text. **The last digits of some numbers may differ across platforms** (Windows, macOS, Linux; Intel or Apple
silicon) and across versions of numpy, OpenCASCADE and the linear-algebra library they use, and **for a part whose
symmetry sits close to the search tolerance, a printed symmetry statement can differ too** (measured below).

## Where a difference can come from
Some numbers come from an eigen-decomposition or a singular value decomposition (`numpy.linalg.eigh` and `svd`): the
principal axes of a part, the axis of a pattern of holes, the axis of a rotation, and the symmetry search
(`understanding/symmetry.py`, `understanding/rigid_body.py`, `features/patterns.py`, `assembly/tree.py`). When two
eigenvalues are equal, as for a cube, a square block, a disc, a shaft or any body of revolution, the eigenvectors of
that pair can be any two perpendicular directions in their plane, and each linear-algebra build picks its own.

The difference seen between machines, for a mirror-plane normal of the body of revolution `plain_shaft` against values
made on Windows: **about 5e-6** on a Windows CI runner and **6.3e-4** on Ubuntu (the same value in `max_dev_mm` moved
by 2e-4).

**Sign and order.** A plane normal or an axis direction has no sign of its own, and each linear-algebra library returns
its own: macOS gave some of them the other sign, or in another order, than Windows and Linux. stepscribe now writes each
one way, with the largest component positive (the first of equally large ones) and noise as 0, and lists planes and axes
by their components. The six fixtures of `tests/test_symmetry_speed.py` are held to one frozen record on every platform.
This does not help where the eigenvectors themselves differ by an angle, as measured below.

## What was measured
`scripts/perturb_check.py` writes each pack twice, once as is and once with every eigenvector of a (nearly) degenerate
subspace turned by a given angle, and compares the two. 76 generated fixtures of the test suite and one real assembly
(77 inputs, 635 files), at two angles:

| Angle | Pack Markdown, `bom.csv`, `robot.urdf` | `data/report.json` |
|---|---|---|
| **5e-6 rad** (the Windows runner) | **no file changed** | 38 inputs, 302 numbers, all in `parts[].understanding.symmetry` |
| **1e-3 rad** (just above Ubuntu) | **3 files changed, all for one part** of one input (`bore_pair_assembly`, an 80 x 80 x 20 mm block with a bore): "symmetric: at least 2 mirror plane(s) and 4-fold rotational symmetry" became "symmetric: 4-fold rotational symmetry" in `02_assembly.md`, `05_understanding.md` and `context_pack.md` | 42 inputs, 623 numbers and 15 text or structure values (that description, and the mirror planes that disappeared), all in `symmetry` |

Fields that changed at 1e-3 rad (all under `parts[].understanding.symmetry`): `max_dev_mm` of mirror planes and
rotations (up to 0.13 mm), the normal of a mirror plane (up to 1.4e-3), the direction of a rotation axis (components up
to 1.4, because a different but equally valid axis can be reported: a cube's Y axis for its X axis), and the mirror
planes themselves.

**Why the text can change.** The symmetry search accepts a plane or a rotation when every sampled surface point lands
back on the surface within a tolerance of 0.05 mm or 0.2 % of the part's diagonal, whichever is larger. A candidate axis
turned by 1e-3 rad moves points 40 mm from the axis by 0.04 mm, which is close to that tolerance for an 80 mm block. For
such a part, whether a plane is found can depend on the build of the linear-algebra library. This is a defect of the
search, not of the arithmetic (see below).

## What is not shown
* 77 inputs: the test fixtures and one real file. One of them changed text at 1e-3 rad; others may on other parts.
* The angle that another platform produces is not known beforehand: 5e-6 and 6.3e-4 were seen; 1e-3 is a value above
  both.
* Only the degenerate-subspace difference was simulated. The 1e-16 relative noise of a non-degenerate eigenvector was
  not, but it is far below the four decimals that are printed (a value near a rounding boundary can still print
  differently, with a chance of the order of 1e-9 per number).
* Numbers that do not come from an eigen-decomposition (volumes, areas, hole positions) come from OpenCASCADE; a
  different OpenCASCADE build could change their last digits too. This was not measured.

## What this means for tests and for readers
* A test that must pass on every platform compares numbers with a tolerance and keeps text, keys and counts exact
  (`tests/test_symmetry_speed.py`, tolerance 5e-3, with a test that the comparison stays strict).
* Do not diff two `report.json` files made on different platforms byte for byte.
* `stepscribe diff` between two results made on different platforms was not checked for this.

## Open item
A symmetry search that does not depend on which eigenvectors the library returns for equal eigenvalues (for example
trying the coordinate axes and the bounding-box axes first, and snapping near-aligned principal axes to them) would
remove the text difference above. It changes `understanding/symmetry.py` and could change existing results, so it is a
task for the owner to approve, not part of this page.

## Reproduce
```
python scripts/perturb_check.py [--angle 1e-3] FILE.step [FILE.step ...]
```
It prints the text files that changed and the `report.json` fields that changed, with the largest numeric change.
