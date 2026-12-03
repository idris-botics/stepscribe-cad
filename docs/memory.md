# Memory use of an analysis

Measured on Windows 11, Python 3.12, one laptop, on generated inputs. Peaks are the true peak of the process (the
operating system's own counter, not a sample). `tests/test_memory_budget.py` holds each of these with headroom of about
one half and runs with the full suite; other platforms are held to the same budgets there.

## Numbers
| Input | Faces of the largest part | Peak | What the worker pool assumes for it |
|---|---|---|---|
| plate with 200 through holes, one process | 206 | 329 MB | 349 MB |
| plate with 600 through holes, one process | 606 | **687 MB** | **367 MB** |
| 40 different small plates, one process | 10 | 264 MB | 340 MB |
| 100 different small plates, pool of 2 | 10 | at most 296 MB a worker, 774 MB in all | 340 MB a worker |

**No growth over repeated runs.** Analysing the same 40-part assembly 14 times in one process held 265 MB after the
first run, 268 MB after the third and 269 MB after the fourteenth.

## Known gap: a face with many holes costs far more than the pool assumes
The pool is sized from `estimate_worker_mb` (`stepscribe/analysis.py`): 340 MB plus 45 MB per thousand faces of the
largest part. The 600-hole plate needs almost twice that. The cause is the fine triangulation made for the oriented
bounding box (`geometry/properties.py`, `obb`): for this part it makes only about 103,000 triangles, but the process
goes from 260 MB to 680 MB while OpenCASCADE builds them and falls back to 253 MB afterwards. The two flat faces carry
600 inner loops each; the face count says nothing about that.

What it means: on a computer short of memory, several workers each given such a part could run out. A worker that dies
is retried by the analysis, but the estimate does not keep it from happening.

Possible fixes, none made (they change either results or the pool's behaviour, so they need a decision):
1. count inner loops or edges in the estimate, so such parts get fewer workers;
2. mesh more coarsely, or not at all, for the oriented box when the part's vertices already bound it;
3. leave the estimate and document the limit.

## Reproduce
```
pytest tests/test_memory_budget.py -s
```
