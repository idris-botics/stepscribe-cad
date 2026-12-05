"""Are the numpy renderer's pictures the same on every platform? Throwaway.

Two kinds of input: a scene written down in whole numbers (so every platform gets the same bytes in), and the
tessellated fixtures (where OpenCASCADE's triangles may differ between platforms, so the mesh is hashed too).
"""

import hashlib
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path("tests").resolve()))
sys.path.insert(0, str(Path(__file__).parent))
import conftest
import softraster

from stepscribe.analysis import AnalyzeOptions
from stepscribe.api import analyze_full
from stepscribe.geometry.tessellate import Mesh
from stepscribe.render import build_scene, raster
from stepscribe.render.scene import CameraSpec, SceneItem, standard_camera

SIZE = (1600, 1200)


def sha(*arrays):
    h = hashlib.sha256()
    for a in arrays:
        h.update(np.ascontiguousarray(a).tobytes())
    return h.hexdigest()[:16]


def box(x, y, z, dx, dy, dz, key, color):
    v = np.array([[x + i * dx, y + j * dy, z + k * dz] for k in (0, 1) for j in (0, 1) for i in (0, 1)], float)
    quads = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
    tris = np.array([t for a, b, c, d in quads for t in ((a, b, c), (a, c, d))])
    edges = [v[[a, b]] for q in quads for a, b in zip(q, q[1:] + q[:1])]
    mesh = Mesh(v, tris, np.zeros(len(tris), int), edges)
    return SceneItem(key, key, key, mesh, np.eye(4), color)


def exact_scene():
    items = [box(i * 7 - 60, (i * 13) % 50 - 25, (i * 5) % 20, 5 + i % 4, 9, 4 + i % 11, f"B{i}",
                 ((i % 3) / 4 + 0.25, (i % 5) / 8 + 0.25, 0.75)) for i in range(17)]
    camera = CameraSpec(np.array([300.0, -400.0, 500.0]), np.array([0.0, 0.0, 0.0]), np.array([0.0, 0.0, 1.0]), 80.0)
    return items, camera


def mesh_hash(items):
    return sha(*[a for i in items for a in (i.mesh.vertices, i.mesh.triangles, *i.mesh.edges, i.matrix)])


def show(name, items, camera):
    t = time.perf_counter()
    rgb, _ = softraster.render(items, camera, SIZE)
    ms = 1000 * (time.perf_counter() - t)
    try:
        ref = np.asarray(raster.render_scene(items, camera, SIZE).image)
        vtk = f"VTK picture {sha(ref)}, differs from numpy in {100 * (np.abs(ref.astype(int) - rgb).max(axis=2) > 24).mean():.2f} % of pixels"
    except Exception as exc:  # noqa: BLE001
        vtk = f"VTK: {type(exc).__name__}"
    print(f"{name:18s} input {mesh_hash(items)} | numpy picture {sha(rgb)} ({ms:.0f} ms) | {vtk}", flush=True)


def main():
    print(sys.platform, "numpy", np.__version__)
    show("exact boxes", *exact_scene())
    paths = {}
    for gen in ("generate_all", "generate_assemblies", "generate_mechanisms", "generate_parts"):
        paths.update(getattr(conftest, gen)())
    for name in ("symmetric_bracket", "hex_flange", "belt_drive_gt2", "gear_pair_3to1"):
        items = build_scene(analyze_full(Path(paths[name]), AnalyzeOptions(no_timestamp=True)))
        show(name, items, standard_camera("iso", items))


if __name__ == "__main__":
    main()
