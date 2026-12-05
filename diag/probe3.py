"""Throwaway: on macOS, (1) do fresh windows repeat a picture, (2) how do pictures from one window differ from fresh
ones, (3) which kinds of drawing from a second thread end the process?"""

import sys
import threading

import numpy as np

sys.path.insert(0, "tests")
import test_render_window_reuse as t

from stepscribe.render import raster


def mode(keep: bool) -> None:
    raster._close_kept_window()
    raster.keeps_one_window = lambda platform=None: keep


def diff(a, b, label: str) -> None:
    x, y = np.asarray(a.image).astype(int), np.asarray(b.image).astype(int)
    if x.shape != y.shape:
        print(f"{label}: shapes {x.shape} and {y.shape}")
        return
    d = np.abs(x - y).max(axis=2)
    dz = np.abs(a.zbuffer - b.zbuffer)
    print(
        f"{label}: {int((d > 0).sum())} of {d.size} pixels differ (largest channel step {int(d.max())}), "
        f"depth: {int((dz > 0).sum())} differ, largest {dz.max():.2e}, matrix {np.abs(a.matrix - b.matrix).max():.1e}",
        flush=True,
    )
    if d.any():
        ys, xs = np.nonzero(d)
        print(f"    box x {xs.min()}..{xs.max()} y {ys.min()}..{ys.max()}", flush=True)
        a.image.save(f"diag/out/{label.split()[0]}_a.png")
        b.image.save(f"diag/out/{label.split()[0]}_b.png")


def in_thread(fn):
    got = []
    w = threading.Thread(target=lambda: got.append(fn()))
    w.start()
    w.join(120)
    return got[0]


what = sys.argv[1]
if what == "repeat":  # a window per drawing, the same drawing 20 times at the large size
    mode(False)
    item = t._item(9.0)
    cam = t.standard_camera("iso", [item])
    first = raster.render_scene([item], cam, (1600, 1200))
    for k in range(1, 20):
        diff(first, raster.render_scene([item], cam, (1600, 1200)), f"repeat{k} fresh-vs-first")
elif what == "compare":
    mode(False)
    fresh = [t._draw(i) for i in range(len(t.SIZES))]
    fresh2 = [t._draw(i) for i in range(len(t.SIZES))]
    for i, s in enumerate(t.SIZES):
        diff(fresh[i], fresh2[i], f"ff{i} fresh-vs-fresh {s}")
    mode(True)
    for round_, order in enumerate((range(len(t.SIZES)), reversed(range(len(t.SIZES))))):
        for i in order:
            diff(fresh[i], t._draw(i), f"fk{round_}{i} fresh-vs-one {t.SIZES[i]}")
elif what == "thread_fresh":  # the code as released: draw on the main thread, then on another
    mode(False)
    here = t._draw(0)
    print("main drawn", flush=True)
    diff(here, in_thread(lambda: t._draw(0)), "tf fresh-thread")
    diff(here, t._draw(0), "tf2 fresh-main-again")
elif what == "thread_only_fresh":  # never on the main thread
    mode(False)
    raster.rendering_available()
    a = in_thread(lambda: t._draw(0))
    print("drawn in a thread only", flush=True)
    diff(a, in_thread(lambda: t._draw(0)), "to fresh-two-threads")
elif what == "thread_only_one":
    mode(True)
    raster.rendering_available()
    a = in_thread(lambda: t._draw(0))
    print("drawn in a thread only", flush=True)
    diff(a, in_thread(lambda: t._draw(0)), "oo one-two-threads")
print(f"{what}: done", flush=True)
