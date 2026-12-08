# Memory use of an analysis

Measured on Windows 11, Python 3.12, one laptop, on generated inputs, unless a table says otherwise. Peaks are the true
peak of the process (the operating system's own counter, not a sample). `tests/test_memory_budget.py` holds them with
fixed budgets and runs with the full suite on every platform.

## Numbers
| Input | Faces of the largest part | Peak | What the worker pool assumes for it |
|---|---|---|---|
| plate with 200 through holes, one process | 206 | 329 MB | 349 MB |
| plate with 600 through holes, one process | 606 | **687 MB** | **367 MB** |
| 40 different small plates, one process | 10 | 264 MB | 340 MB |
| 100 different small plates, pool of 2 | 10 | at most 296 MB a worker, 774 MB in all | 340 MB a worker |

**No growth over repeated runs.** Analysing the same 40-part assembly 14 times in one process held 265 MB after the
first run, 268 MB after the third and 269 MB after the fourteenth.

## Linux and macOS
Measured on GitHub's runners (Python 3.12). "Total" is everything resident. "Own" is what each further worker adds: on
Linux the total without file-backed pages (sampled every 10 ms for this table), on macOS the largest physical footprint.

| Input, one process | Linux total | Linux own | macOS total | macOS own | Windows total |
|---|---|---|---|---|---|
| imports only | 373 MB | 128 MB | 301 MB | 137 MB | 230 MB |
| 40 different small plates | 433 MB | 147 MB | 349 MB | 151 MB | 260 MB |
| plate with 200 through holes | 498 MB | 218 MB | 465 MB | 234 MB | 330 MB |
| plate with 600 through holes | 858 MB | 578 MB | 745 MB | 639 MB | 685 MB |

Linux's larger total is about 245 MB of library pages (OpenCASCADE 136 MB, VTK, numpy and others) that all workers
share. With 100 different small plates, the whole process tree on Linux (proportional set size, which counts shared pages
once) peaked at 646 MB with a pool of 2 and 940 MB with a pool of 4: about 150 MB for each further worker, where the pool
assumes 340 MB.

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
