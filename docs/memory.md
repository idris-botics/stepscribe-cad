# Memory use of an analysis

Measured on Windows 11, Python 3.12, one laptop, on generated inputs. Peaks are the true peak of the process (the
operating system's own counter, not a sample). `tests/test_memory_budget.py` holds each of these with headroom of about
one half and runs with the full suite; other platforms are held to the same budgets there.

## Numbers
| Input | Faces of the largest part | Peak | What the worker pool assumes for it |
|---|---|---|---|
| plate with 200 through holes, one process | 206 | 329 MB | 349 MB |
| plate with 600 through holes, one process | 606 | 687 MB | 767 MB |
| 40 different small plates, one process | 10 | 264 MB | 340 MB |
| 100 different small plates, pool of 2 | 10 | at most 296 MB a worker, 774 MB in all | 340 MB a worker |

**No growth over repeated runs.** Analysing the same 40-part assembly 14 times in one process held 265 MB after the
first run, 268 MB after the third and 269 MB after the fourteenth.

## A face with many holes
The cost follows the **most inner loops on any one face**, not the face count or the holes of the part as a whole:

| Plate | Faces | Most holes on one face | Peak | Estimate from faces alone | Estimate now |
|---|---|---|---|---|---|
| 50 through holes | 56 | 50 | 260 MB | 343 MB | 343 MB |
| 200 | 206 | 200 | 330 MB | 349 MB | 349 MB |
| 400 | 406 | 400 | 472 MB | 358 MB | 558 MB |
| 600 | 606 | 600 | 686 MB | 367 MB | 767 MB |
| 900 | 906 | 900 | 995 MB | 381 MB | 1081 MB |
| 600 blind holes in one face | 1206 | 600 | 688 MB | 394 MB | 794 MB |
| a cube with 600 holes, 100 to a face | 1206 | 100 | 317 MB | 394 MB | 394 MB |

The cause is the fine triangulation made for the oriented bounding box (`geometry/properties.py`, `obb`): for the 600
hole plate it makes only about 103,000 triangles, but the process goes from 260 MB to 680 MB while OpenCASCADE builds
them and falls back to 253 MB afterwards. The pool estimate (`estimate_worker_mb`, `stepscribe/analysis.py`) therefore
adds 1 MB for every inner loop above 200 on the busiest face, so such parts get fewer workers. Parts below that are
estimated as before. The memory itself is not reduced: meshing differently would change numbers in the report.

## Reproduce
```
pytest tests/test_memory_budget.py -s
```
