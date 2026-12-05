"""Throwaway: with a new window for every drawing (the old code), does the same drawing give the same picture on macOS?"""

import sys

import numpy as np

sys.path.insert(0, "tests")
import test_render_window_reuse as t

from stepscribe.render import raster

for keep in (False, True):
    raster._close_kept_window()
    raster.keeps_one_window = lambda platform=None, keep=keep: keep
    first = [t._draw(i) for i in range(len(t.SIZES))]
    for round_ in range(4):
        for i in range(len(t.SIZES)):
            got = t._draw(i)
            px = int((np.asarray(got.image) != np.asarray(first[i].image)).any(axis=2).sum())
            dz = float(np.abs(got.zbuffer - first[i].zbuffer).max())
            if px or dz:
                print(f"keep={keep} round {round_} size {t.SIZES[i]}: {px} pixels differ, depth {dz:.2e}")
    print(f"keep={keep}: compared 4 rounds of {len(t.SIZES)} sizes", flush=True)
