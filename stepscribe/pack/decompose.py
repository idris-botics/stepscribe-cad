# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Several convex collision pieces per robot link (``export --meshes --collision decompose``).

A physics engine commonly collides a mesh as its convex hull, so a hollow or L-shaped link keeps other
objects out of space it does not occupy. Here each concave part is cut into convex pieces with CoACD
(MIT licence, optional: ``pip install 'stepscribe-cad[collision]'``) and every piece is written as its
own collision mesh.

* A part whose hull is hardly larger than itself keeps that one hull; CoACD is not asked.
* A part is decomposed once, in its own frame, however often it is placed.
* CoACD only gets closed tessellations, with its remeshing step off. A part with no closed one gets
  its hull.
* At most ``MAX_PARTS`` distinct parts are decomposed (those whose hulls waste the most space first)
  and a link has at most ``MAX_PIECES`` pieces; beyond that neighbouring pieces are merged. Both are
  said in the notes. Neither limit depends on time, so a slow machine gets the same files.

The same input gives the same pieces on a repeated run on one machine. Across platforms CoACD's
result has not been compared.
"""

from __future__ import annotations

import importlib.util
from collections import Counter
from dataclasses import dataclass
from typing import Any

import numpy as np

from stepscribe.pack.meshes import (
    COARSE_STEPS,
    MIN_TRIANGLES,
    MM,
    WELD,
    LinkBody,
    Mesh,
    convex_hull,
    mesh_health,
    mesh_shape,
)

INSTALL = "pip install 'stepscribe-cad[collision]'"
CONVEX_ENOUGH = (
    1.05  # hull volume / part volume at or under this: the part's own hull is its one piece
)
MAX_PARTS = 40  # distinct parts given to CoACD in one export
MAX_PIECES = 32  # collision pieces of one link
INPUT_TRIANGLES = 5000  # most triangles of one part given to CoACD
FULL_HULL = 100_000  # triangle cap that does not bind
SLIVER_M3 = 1e-12  # 0.001 mm3: a thinner piece is dropped (some engines reject a flat mesh)
SETTINGS: dict[str, Any] = {
    "threshold": 0.05,
    "preprocess_mode": "off",  # the input is closed; remeshing it is slower and gives looser pieces
    "resolution": 1000,
    "mcts_nodes": 10,
    "mcts_iterations": 50,
    "mcts_max_depth": 2,
    "seed": 0,
}


def available() -> bool:
    """True when CoACD is installed."""
    return importlib.util.find_spec("coacd") is not None


def require() -> None:
    """Raise ValueError with the install line when CoACD is missing."""
    if not available():
        raise ValueError(f"--collision decompose needs the optional extra: {INSTALL}")


def _run_coacd(vertices: np.ndarray, triangles: np.ndarray) -> list[np.ndarray]:
    """The vertex sets of CoACD's convex pieces of one closed mesh (mm)."""
    import coacd

    coacd.set_log_level("error")
    parts = coacd.run_coacd(coacd.Mesh(vertices, triangles), max_convex_hull=MAX_PIECES, **SETTINGS)
    return [np.asarray(v, dtype=float) for v, _t in parts]


def _welded(vertices: np.ndarray, triangles: np.ndarray) -> Mesh:
    """The same surface with one vertex per place (the tessellation repeats them along face edges)."""
    step = WELD / MM
    _u, first, inverse = np.unique(
        np.round(vertices / step).astype(np.int64), axis=0, return_index=True, return_inverse=True
    )
    t = inverse.reshape(-1)[triangles]
    t = t[(t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 0] != t[:, 2])]
    return vertices[first], t


def _volume(points: np.ndarray) -> float:
    """Volume of the convex hull of *points*, in the cube of their unit."""
    return mesh_health([convex_hull(points, FULL_HULL)]).volume_m3


@dataclass
class _Part:
    """One distinct part: the closed tessellation of it, if any, and how much its hull wastes."""

    vertices: np.ndarray  # mm, part frame
    triangles: np.ndarray
    closed: bool
    volume: float  # mm3
    hull_volume: float  # mm3

    @property
    def concave(self) -> bool:
        return self.closed and self.hull_volume > CONVEX_ENOUGH * self.volume


def _survey(body: LinkBody) -> _Part:
    fallback = np.zeros((0, 3)), np.zeros((0, 3), dtype=int)
    for rel, angular in COARSE_STEPS:
        v, t = mesh_shape(body.shape, max(body.diagonal * rel, 1e-3), angular)
        if not len(t):
            continue
        v, t = _welded(v, t)
        fallback = v, t
        health = mesh_health([(v, t)])
        if health.closed and len(t) <= INPUT_TRIANGLES and body.source_closed:
            return _Part(v, t, True, health.volume_m3, _volume(v))
    v, t = fallback
    return _Part(v, t, False, 0.0, _volume(v) if len(v) else 0.0)


@dataclass
class Pieces:
    """The collision pieces of one link (metres, link frame) and what to say about them."""

    meshes: list[Mesh]
    notes: list[str]


class Decomposer:
    """Collision pieces for the links of one export. Give it every body of every link at the start."""

    def __init__(self, bodies: list[LinkBody]) -> None:
        require()
        count = Counter(b.part_id for b in bodies)
        self.parts: dict[str, _Part] = {}
        for body in bodies:
            if body.part_id not in self.parts:
                self.parts[body.part_id] = _survey(body)
        wasted = sorted(
            (-(p.hull_volume - p.volume) * count[pid], pid)
            for pid, p in self.parts.items()
            if p.concave
        )
        self.chosen = {pid for _w, pid in wasted[:MAX_PARTS]}
        self._done: dict[str, tuple[list[tuple[np.ndarray, float]], str]] = {}

    def _of_part(self, part_id: str) -> tuple[list[tuple[np.ndarray, float]], str]:
        """((points, hull volume in mm3) of each of the part's pieces, how they were made)."""
        if part_id not in self._done:
            part = self.parts[part_id]
            how = "convex"
            sets = [part.vertices] if len(part.vertices) else []
            if not part.closed:
                how = "open"
            elif part.concave and part_id not in self.chosen:
                how = "limit"
            elif part.concave:
                try:
                    found = [s for s in _run_coacd(part.vertices, part.triangles) if len(s) >= 4]
                except Exception:  # the library's own failure must not cost the export
                    found = []
                how = "cut" if found else "failed"
                sets = found or sets
            self._done[part_id] = ([(s, _volume(s)) for s in sets], how)
        return self._done[part_id]

    def link(self, bodies: list[LinkBody], origin_mm: np.ndarray, cap: int) -> Pieces | None:
        """The pieces of one link within *cap* triangles in all; None when there is nothing solid."""
        found: list[tuple[np.ndarray, float]] = []  # (points in m, hull volume in m3)
        how: dict[str, set[str]] = {}
        for body in bodies:
            sets, kind = self._of_part(body.part_id)
            how.setdefault(kind, set()).add(body.part_id)
            matrix = np.asarray(body.matrix, float)
            for points, volume in sets:  # a placement does not change a volume
                world = points @ matrix[:3, :3].T + matrix[:3, 3]
                found.append(((world - origin_mm) * MM, volume * MM**3))
        solid = _without_swallowed([(p, v) for p, v in found if v > SLIVER_M3])
        if not solid:
            return None
        cap = max(MIN_TRIANGLES, int(cap))
        limit = max(1, min(MAX_PIECES, cap // MIN_TRIANGLES))
        groups = _grouped(solid, limit)
        meshes = [
            convex_hull(np.vstack([solid[i][0] for i in g]), cap // len(groups)) for g in groups
        ]
        notes = [f"collision: {len(meshes)} convex piece(s)"]
        for kind, text in (
            ("cut", "cut into convex pieces by CoACD"),
            ("open", "kept as one hull (no closed tessellation to cut)"),
            ("limit", f"kept as one hull (only {MAX_PARTS} parts are cut in one export)"),
            ("failed", "kept as one hull (CoACD returned nothing for it)"),
        ):
            if kind in how:
                notes.append(f"collision: {', '.join(sorted(how[kind]))} {text}")
        if len(solid) > limit:
            notes.append(
                f"collision: {len(solid)} pieces merged into {len(meshes)} (limit {limit} per link and "
                f"{cap} triangles); a merged piece also fills the space between what it joins"
            )
        return Pieces(meshes, notes)


def _half_spaces(points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Outward normals and offsets of the faces of the hull of *points*."""
    v, t = convex_hull(points, FULL_HULL)
    corner = v[t[:, 0]]
    normal = np.cross(v[t[:, 1]] - corner, v[t[:, 2]] - corner)
    length = np.linalg.norm(normal, axis=1, keepdims=True)
    normal = np.divide(normal, length, out=np.zeros_like(normal), where=length > 0)
    return normal, (normal * corner).sum(axis=1)


def _without_swallowed(pieces: list[tuple[np.ndarray, float]]) -> list[tuple[np.ndarray, float]]:
    """Drop pieces that lie wholly inside the hull of a larger one: nothing can reach them first."""
    lo = np.array([p.min(axis=0) for p, _v in pieces]).reshape(-1, 3)
    hi = np.array([p.max(axis=0) for p, _v in pieces]).reshape(-1, 3)
    eps = 1e-9  # m
    kept: list[int] = []
    faces: dict[int, tuple[np.ndarray, np.ndarray]] = {}  # made only for a box that holds another
    for i in sorted(range(len(pieces)), key=lambda i: (-pieces[i][1], i)):
        around = np.array(kept, dtype=int)
        holds = (lo[i] >= lo[around] - eps).all(axis=1) & (hi[i] <= hi[around] + eps).all(axis=1)
        for k in around[holds]:
            if k not in faces:
                faces[int(k)] = _half_spaces(pieces[k][0])
            normal, offset = faces[int(k)]
            if (pieces[i][0] @ normal.T - offset <= eps).all():
                break
        else:
            kept.append(i)
    return [pieces[i] for i in sorted(kept)]


def _grouped(pieces: list[tuple[np.ndarray, float]], limit: int) -> list[list[int]]:
    """At most *limit* groups of neighbouring pieces: split the emptiest box until there are enough."""
    if len(pieces) <= limit:
        return [[i] for i in range(len(pieces))]
    lo = np.array([p.min(axis=0) for p, _v in pieces])
    hi = np.array([p.max(axis=0) for p, _v in pieces])
    filled = np.array([v for _p, v in pieces])

    def empty(group: np.ndarray) -> float:
        return float(np.prod(hi[group].max(axis=0) - lo[group].min(axis=0)) - filled[group].sum())

    groups = [np.arange(len(pieces))]
    waste = [empty(groups[0])]
    while len(groups) < limit:
        k = max((i for i, g in enumerate(groups) if len(g) > 1), key=lambda i: (waste[i], -i))
        a, b = _split(groups[k], lo, hi)
        groups[k : k + 1] = [a, b]
        waste[k : k + 1] = [empty(a), empty(b)]
    return [sorted(int(i) for i in g) for g in groups]


def _split(group: np.ndarray, lo: np.ndarray, hi: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The cut along an axis that leaves the two boxes with the least volume (then the least size)."""
    best: tuple[float, float, np.ndarray, int] | None = None
    for axis in range(3):
        order = group[np.argsort(lo[group, axis] + hi[group, axis], kind="stable")]
        size, spread = np.zeros(len(order) - 1), np.zeros(len(order) - 1)
        for run, sign in ((order, 1), (order[::-1], -1)):
            span = np.maximum.accumulate(hi[run], axis=0) - np.minimum.accumulate(lo[run], axis=0)
            span = span[:-1] if sign == 1 else span[:-1][::-1]
            size += np.prod(span, axis=1)
            spread += span.sum(axis=1)
        at = int(np.lexsort((spread, size))[0])
        found = (float(size[at]), float(spread[at]), order, at + 1)
        if best is None or found[:2] < best[:2]:
            best = found
    assert best is not None
    return best[2][: best[3]], best[2][best[3] :]
