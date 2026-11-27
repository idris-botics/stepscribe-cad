# What "deterministic" means here

stepscribe uses no AI model and no network, and it applies fixed rules. Its output is **deterministic on the same
platform and dependency versions**: the same file with the same options gives the same bytes in `report.json` and in
the pack text. **The last digits of some numbers may differ across platforms** (Windows, macOS, Linux; Intel or Apple
silicon) and across versions of numpy, OpenCASCADE and the linear-algebra library they use.

## Where a difference can come from
Some numbers come from an eigen-decomposition or a singular value decomposition (`numpy.linalg.eigh` and `svd`): the
principal axes of a part, the axis of a pattern of holes, the axis of a rotation, and the symmetry search
(`understanding/symmetry.py`, `understanding/rigid_body.py`, `features/patterns.py`, `assembly/tree.py`). When two
eigenvalues are equal, as for a cube, a disc, a shaft or any body of revolution, the eigenvectors of that pair can be
any two perpendicular directions in their plane, and each linear-algebra build picks its own. The size of the
difference seen between machines is about 5e-6 on a unit vector (for example `2.976385358068018e-13` against
`2.9763853580681894e-13` for a component that is zero in exact arithmetic).

## What was measured
`scripts/perturb_check.py` writes each pack twice, once as is and once with every eigenvector of a (nearly) degenerate
subspace turned by 5e-6 rad, and compares the two. Run on the 76 generated fixtures of the test suite and one real
assembly (77 inputs, 635 files):

| What | Result |
|---|---|
| Pack Markdown (`00_READ_ME_FIRST.md`, overview, assembly, parts, understanding, context pack), `bom.csv`, `robot.urdf` | **no file changed**, in any of the 77 inputs |
| `data/report.json` | changed in 38 of the 77 inputs: 302 numbers, all in `parts[].understanding.symmetry` |

The 302 numbers, by field:

| Field | Count | Largest change |
|---|---|---|
| `symmetry.mirror_planes[].max_dev_mm` (a measured deviation, printed to 4 decimals) | 105 | 7e-4 mm |
| `symmetry.rotational[].max_dev_mm` | 103 | 4.2e-3 mm |
| `symmetry.rotational[].axis.direction` x, y, z | 92 | 1.0 (see below) |
| `symmetry.mirror_planes[].normal` x, y | 2 | 1e-4 |

**The rotation axis can be a different, equally valid axis.** The symmetry search takes its candidate axes from the
inertia eigenvectors of the part. For a body whose principal moments are equal (a cube, a disc), those candidates are
any perpendicular directions in the degenerate plane, so on another machine the reported axis can be the Y axis of a
cube where this one reports the X axis; both are 4-fold axes of that cube. The fold count and the description did not
change in any of the 77 inputs.

## What is not shown
* The 77 inputs are the test fixtures and one real file; this is a measurement on those, not a proof for every part.
* Only the degenerate-subspace difference was simulated. The 1e-16 relative noise of a non-degenerate eigenvector was
  not, but it is far below the four decimals that are printed (a value near a rounding boundary can still print
  differently, with a chance of the order of 1e-9 per number).
* Numbers that do not come from an eigen-decomposition (volumes, areas, hole positions) come from OpenCASCADE;
  a different OpenCASCADE build could change their last digits too. This was not measured.

## What this means for tests and for readers
* A test that must pass on every platform compares numbers with a tolerance and keeps text, keys and counts exact
  (`tests/test_symmetry_speed.py`, tolerance 1e-4, with a test that the comparison stays strict).
* Do not diff two `report.json` files made on different platforms byte for byte; compare them with a tolerance, or
  compare the pack text, which was identical in every measured case.
* `stepscribe diff` between two results made on different platforms was not checked for this.

## Reproduce
```
python scripts/perturb_check.py [--angle 5e-6] FILE.step [FILE.step ...]
```
It prints the text files that changed and the `report.json` fields that changed, with the largest numeric change.
