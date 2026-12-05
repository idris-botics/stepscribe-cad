"""Throwaway: the first probe once saw a fresh-window picture change between drawings. Count it."""

import sys

import numpy as np

sys.path.insert(0, "tests")
import test_render_window_reuse as t

from stepscribe.geometry.tessellate import Mesh
from stepscribe.render import raster
from stepscribe.render.scene import SceneItem

keep = sys.argv[1] == "one"
raster.keeps_one_window = lambda platform=None: keep
n = 60
x, y = np.meshgrid(np.linspace(0, 100, n), np.linspace(0, 80, n))
v = np.c_[x.ravel(), y.ravel(), (np.sin(x / 9) * np.cos(y / 7) * 8).ravel()]
i = np.arange(n * n).reshape(n, n)
a, b, c, d = i[:-1, :-1].ravel(), i[:-1, 1:].ravel(), i[1:, 1:].ravel(), i[1:, :-1].ravel()
tri = np.r_[np.c_[a, b, c], np.c_[a, c, d]]
item = SceneItem("INS-1", "PRT-1", "p", Mesh(v, tri, np.zeros(len(tri), dtype=int), [v[i[0]], v[i[-1]]]), np.eye(4), (0.0, 0.45, 0.7))
cam = t.standard_camera("iso", [item])
raster.rendering_available()
shots = [np.asarray(raster.render_scene([item], cam, (1600, 1200)).image).astype(int) for _ in range(20)]
for k, s in enumerate(shots):
    to_first, to_last = (np.abs(s - shots[j]).max(axis=2) for j in (0, -1))
    if to_first.any() or to_last.any():
        print(f"{sys.argv[1]} draw {k}: {int((to_first > 0).sum())} pixels from the first, {int((to_last > 0).sum())} from the last, step {int(to_last.max())}")
print(f"{sys.argv[1]}: 20 drawings compared")
