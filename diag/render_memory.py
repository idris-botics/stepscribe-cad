"""Throwaway: how much physical footprint does each off-screen render keep on macOS? One variant per process."""

import ctypes
import gc
import os
import struct
import subprocess
import sys

import numpy as np
import vtk

from stepscribe.geometry.tessellate import Mesh
from stepscribe.render import raster
from stepscribe.render.scene import SceneItem, standard_camera


def footprint_mb() -> float:
    if sys.platform != "darwin":
        import psutil

        return psutil.Process().memory_info().rss / 2**20
    lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
    buf = ctypes.create_string_buffer(1024)
    assert lib.proc_pid_rusage(os.getpid(), 2, buf) == 0
    return struct.unpack_from("<Q", buf, 72)[0] / 2**20  # ri_phys_footprint


def item() -> SceneItem:
    n = 60
    x, y = np.meshgrid(np.linspace(0, 100, n), np.linspace(0, 80, n))
    v = np.c_[x.ravel(), y.ravel(), (np.sin(x / 9) * np.cos(y / 7) * 8).ravel()]
    i = np.arange(n * n).reshape(n, n)
    a, b, c, d = i[:-1, :-1].ravel(), i[:-1, 1:].ravel(), i[1:, 1:].ravel(), i[1:, :-1].ravel()
    t = np.r_[np.c_[a, b, c], np.c_[a, c, d]]
    mesh = Mesh(v, t, np.zeros(len(t), dtype=int), [v[i[0]], v[i[-1]]])
    return SceneItem("INS-1", "PRT-1", "p", mesh, np.eye(4), (0.0, 0.45, 0.7))


def pooled(fn):
    objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
    objc.objc_autoreleasePoolPush.restype = ctypes.c_void_p
    objc.objc_autoreleasePoolPop.argtypes = [ctypes.c_void_p]

    def run(*a, **k):
        token = objc.objc_autoreleasePoolPush()
        try:
            return fn(*a, **k)
        finally:
            objc.objc_autoreleasePoolPop(token)

    return run


def reuse_one_window() -> None:
    real, kept = vtk.vtkRenderWindow, []

    class One:
        def __new__(cls):
            if not kept:
                kept.append(real())
            win = kept[0]
            old = win.GetRenderers()
            while old.GetNumberOfItems():
                win.RemoveRenderer(old.GetItemAsObject(0))
            return Keep(win)

    class Keep:
        def __init__(self, win):
            self.win = win

        def Finalize(self):
            pass

        def __getattr__(self, name):
            return getattr(self.win, name)

    real_grab = vtk.vtkWindowToImageFilter

    class Grab:
        def __init__(self):
            self.g = real_grab()

        def SetInput(self, w):
            self.g.SetInput(w.win)

        def __getattr__(self, name):
            return getattr(self.g, name)

    vtk.vtkRenderWindow = One
    vtk.vtkWindowToImageFilter = Grab


def main(variant: str, rounds: int) -> None:
    raster.rendering_available()  # the check runs in its own child
    size = (400, 300) if variant == "small" else (1600, 1200)
    draw = raster.render_scene
    if variant in ("pool", "pool_reuse"):
        draw = pooled(draw)
    if variant in ("reuse", "pool_reuse"):
        reuse_one_window()
    it = item()
    cam = standard_camera("iso", [it])
    start = footprint_mb()
    print(f"[{variant}] before any draw: {start:.0f} MB", flush=True)
    first = None
    for k in range(1, rounds + 1):
        r = draw([it], cam, size)
        if variant == "gc":
            gc.collect()
        px = np.asarray(r.image)
        if first is None:
            first = px.copy()
            assert (px != 255).any(), "blank image"
        else:
            assert np.array_equal(first, px), "the picture changed"
        del r, px
        if k in (1, 5) or k % 10 == 0:
            print(f"[{variant}] after {k:3d} draws: {footprint_mb():.0f} MB", flush=True)
    print(f"[{variant}] kept per draw: {(footprint_mb() - start) / rounds:.1f} MB", flush=True)
    if sys.platform == "darwin" and variant in ("plain", "pool"):
        out = subprocess.run(
            ["/usr/bin/vmmap", "-summary", str(os.getpid())], capture_output=True, text=True, close_fds=False
        ).stdout
        print(out[-5000:], flush=True)


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]))
