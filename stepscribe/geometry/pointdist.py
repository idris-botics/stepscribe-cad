# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Point-to-surface distance tests against a triangulation, using a uniform grid and numpy.

Used by the symmetry checks: "is every mirrored sample point within *tol* of the surface?".
Only triangles that can be within *tol* of a query point are examined.
"""

from __future__ import annotations

import numpy as np

from stepscribe.geometry.occ_utils import Vec


def sample_surface(
    vertices: np.ndarray, triangles: np.ndarray, n: int, seed: int = 12345
) -> np.ndarray:
    """Area-weighted, deterministic surface samples (n, 3)."""
    tri = vertices[triangles]
    cross = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    area = 0.5 * np.linalg.norm(cross, axis=1)
    total = float(area.sum())
    if total <= 0 or n <= 0:
        return np.zeros((0, 3))
    rng = np.random.RandomState(seed)
    idx = rng.choice(len(tri), size=n, p=area / total)
    r1, r2 = rng.random_sample(n), rng.random_sample(n)
    s = np.sqrt(r1)
    a, b, c = 1 - s, s * (1 - r2), s * r2
    t = tri[idx]
    return np.asarray(a[:, None] * t[:, 0] + b[:, None] * t[:, 1] + c[:, None] * t[:, 2])


def _point_triangles_distance(p: Vec, a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray:
    """Distance from *p* to each triangle (a, b, c are (m, 3)); Ericson's closest point."""
    ab, ac, ap = b - a, c - a, p - a
    d1, d2 = np.einsum("ij,ij->i", ab, ap), np.einsum("ij,ij->i", ac, ap)
    bp = p - b
    d3, d4 = np.einsum("ij,ij->i", ab, bp), np.einsum("ij,ij->i", ac, bp)
    cp = p - c
    d5, d6 = np.einsum("ij,ij->i", ab, cp), np.einsum("ij,ij->i", ac, cp)
    vc = d1 * d4 - d3 * d2
    vb = d5 * d2 - d1 * d6
    va = d3 * d6 - d5 * d4
    m = len(a)
    q = np.empty((m, 3))
    done = np.zeros(m, dtype=bool)

    def put(mask: np.ndarray, pts: np.ndarray) -> None:
        sel = mask & ~done
        q[sel] = pts[sel]
        done[sel] = True

    put((d1 <= 0) & (d2 <= 0), a)
    put((d3 >= 0) & (d4 <= d3), b)
    put((d6 >= 0) & (d5 <= d6), c)
    with np.errstate(divide="ignore", invalid="ignore"):
        v_ab = d1 / (d1 - d3)
        put((vc <= 0) & (d1 >= 0) & (d3 <= 0), a + v_ab[:, None] * ab)
        w_ac = d2 / (d2 - d6)
        put((vb <= 0) & (d2 >= 0) & (d6 <= 0), a + w_ac[:, None] * ac)
        w_bc = (d4 - d3) / ((d4 - d3) + (d5 - d6))
        put((va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0), b + w_bc[:, None] * (c - b))
        denom = 1.0 / (va + vb + vc)
        v, w = vb * denom, vc * denom
        inside = a + ab * v[:, None] + ac * w[:, None]
    put(np.ones(m, dtype=bool), inside)
    return np.asarray(np.linalg.norm(q - p, axis=1))


EARLY_POINTS = 16  # checked one by one before the batches
BATCH_POINTS = 64  # points per numpy call
CELL_BLOCK = 2_000_000  # (triangle, cell) pairs expanded per step while a grid is built


def _cell_members(first: np.ndarray, last: np.ndarray) -> dict[tuple[int, int, int], np.ndarray]:
    """Cell -> the triangles whose box reaches it, in ascending order.

    *first* and *last* are (n, 3) integer cell indices, none negative: triangle k covers every cell from ``first[k]``
    to ``last[k]``. The same lists a loop over triangles and cells builds, made with numpy (that loop was most of the
    time of a symmetry check on an assembly of many parts).
    """
    span = last - first + 1
    count = span.prod(axis=1)
    dims = last.max(axis=0) + 1
    ends = np.cumsum(count)
    keys, owners, start = [], [], 0
    while start < len(count):
        base = ends[start - 1] if start else 0
        stop = max(int(np.searchsorted(ends, base + CELL_BLOCK, side="right")), start + 1)
        n = count[start:stop]
        owner = np.repeat(np.arange(start, stop), n)
        local = np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n)
        ny, nz = span[owner, 1], span[owner, 2]
        i = first[owner, 0] + local // (ny * nz)
        j = first[owner, 1] + (local // nz) % ny
        k = first[owner, 2] + local % nz
        keys.append((i * dims[1] + j) * dims[2] + k)
        owners.append(owner)
        start = stop
    key, owner = np.concatenate(keys), np.concatenate(owners)
    order = np.argsort(key, kind="stable")  # stable: triangles stay ascending within a cell
    key, owner = key[order], owner[order]
    at = np.flatnonzero(np.r_[True, key[1:] != key[:-1]])
    i, rest = np.divmod(key[at], dims[1] * dims[2])
    j, k = np.divmod(rest, dims[2])
    cells = zip(i.tolist(), j.tolist(), k.tolist(), strict=True)
    return dict(zip(cells, np.split(owner, at[1:]), strict=True))


class SurfaceGrid:
    """Grid over triangles; ``distance_within`` returns the distance to the surface if < tol."""

    def __init__(self, vertices: np.ndarray, triangles: np.ndarray, tol: float) -> None:
        self.tol = tol
        self.tri = vertices[triangles]
        lo = self.tri.reshape(-1, 3).min(axis=0) - tol
        hi = self.tri.reshape(-1, 3).max(axis=0) + tol
        self.lo = lo
        diag = float(np.linalg.norm(hi - lo))
        self.cell = max(4.0 * tol, diag / 48.0)
        first = np.floor((self.tri.min(axis=1) - tol - lo) / self.cell).astype(np.int64)
        last = np.floor((self.tri.max(axis=1) + tol - lo) / self.cell).astype(np.int64)
        self._arr = _cell_members(first, last)

    def distance_within(self, p: Vec) -> float | None:
        """Distance from *p* to the surface when it is below the tolerance, else None."""
        key = tuple(np.floor((p - self.lo) / self.cell).astype(int))
        cand = self._arr.get(key)
        if cand is None:
            return None
        t = self.tri[cand]
        d = float(_point_triangles_distance(p, t[:, 0], t[:, 1], t[:, 2]).min())
        return d if d < self.tol else None

    def all_within(self, pts: np.ndarray) -> tuple[bool, float]:
        """(every point within tol, largest distance found); a miss gives ``(False, inf)``.

        The first ``EARLY_POINTS`` points go one by one (the points are shuffled, so a candidate that fails
        usually fails there, cheaply). The rest are checked in batches: every (point, triangle) pair of a batch
        goes through one numpy call. The arithmetic is row by row, so each distance is the same float as the
        one-by-one version gives; the largest of them and the smallest per point do not depend on the order.
        """
        worst = 0.0
        for p in pts[:EARLY_POINTS]:
            d = self.distance_within(p)
            if d is None:
                return False, float("inf")
            worst = max(worst, d)
        rest = pts[EARLY_POINTS:]
        for start in range(0, len(rest), BATCH_POINTS):
            chunk = rest[start : start + BATCH_POINTS]
            keys = np.floor((chunk - self.lo) / self.cell).astype(int)
            cands: list[np.ndarray] = []
            for key in map(tuple, keys):
                cand = self._arr.get(key)
                if cand is None:
                    return False, float("inf")
                cands.append(cand)
            counts = np.array([len(c) for c in cands])
            tris = self.tri[np.concatenate(cands)]
            owner = np.repeat(np.arange(len(chunk)), counts)
            dist = _point_triangles_distance(chunk[owner], tris[:, 0], tris[:, 1], tris[:, 2])
            nearest = np.minimum.reduceat(dist, np.cumsum(counts) - counts)
            if bool((nearest >= self.tol).any()):
                return False, float("inf")
            worst = max(worst, float(nearest.max()))
        return True, worst
