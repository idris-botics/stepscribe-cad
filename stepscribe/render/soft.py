# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""The built-in software renderer: orthographic, flat shading, black edges and a depth buffer, in numpy.

It needs no graphics driver, no display and no main thread, so it draws where VTK cannot. Only element-wise
float operations and square roots are used (no matrix products from a linear-algebra library, no trigonometry), so
that the same triangles and camera give the same pixels on every platform.
"""

from __future__ import annotations

import numpy as np

from stepscribe.render.scene import CameraSpec, SceneItem

Color = tuple[float, float, float]

BATCH = 500_000  # pixels written in one pass
ROW_LIMIT = 400_000  # (triangle, pixel row) pairs held at once
EDGE_TOL = (
    2e-3  # an edge this close behind the surface under it is still drawn (as raster.DEPTH_TOL)
)
CLIP_MARGIN = 2.0  # pixels around the view within which edges are still stepped through
# VTK 9.6's rule for the near and far clipping planes (vtkRenderer.ResetCameraClippingRange, parallel projection).
# The depths handed out use it, so that a tolerance on a depth means the same distance under both renderers.
# the least distance between the planes before they are widened, as a share of the view's half height
VTK_MIN_GAP = 0.1
VTK_EXPANSION = 0.5
VTK_NEAR_LIMIT = 0.001  # the near plane is at least this share of the far one


def _dot(points: np.ndarray, v: np.ndarray) -> np.ndarray:
    out: np.ndarray = points[..., 0] * v[0] + points[..., 1] * v[1] + points[..., 2] * v[2]
    return out


def _unit(v: np.ndarray) -> np.ndarray:
    out: np.ndarray = v / np.sqrt(_dot(v, v))
    return out


def _cross(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.array(
        [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]
    )


def _place(item: SceneItem, points: np.ndarray) -> np.ndarray:
    """Local points in the assembly frame, as SceneItem.world_vertices but without a matrix product."""
    m = item.matrix
    shift = m[:3, 3] + item.offset
    out: np.ndarray = np.stack([_dot(points, m[i, :3]) + shift[i] for i in range(3)], axis=-1)
    return out


def _vtk_planes(nearest: float, farthest: float, half_height: float) -> tuple[float, float]:
    """Distances from the camera of the clipping planes VTK sets for a scene between *nearest* and *farthest*."""
    near, far = nearest, farthest
    widen = (VTK_MIN_GAP * half_height - (far - near)) / 2
    if widen > 0:
        near, far = near - widen, far + widen
    near = max(near, 0.0)
    near = 0.99 * near - (far - near) * VTK_EXPANSION
    far = 1.01 * far + (far - near) * VTK_EXPANSION
    if near >= far:
        near = 0.01 * far
    return max(near, VTK_NEAR_LIMIT * far), far


class _View:
    """The orthographic camera: world points to (pixel x, pixel y from the top, depth in [0, 1])."""

    def __init__(self, camera: CameraSpec, size: tuple[int, int], points: list[np.ndarray]) -> None:
        self.w, self.h = size
        self.focal = np.asarray(camera.focal, dtype=float)
        self.forward = _unit(self.focal - np.asarray(camera.position, dtype=float))
        self.right = _unit(_cross(self.forward, np.asarray(camera.view_up, dtype=float)))
        self.up = _cross(self.right, self.forward)
        self.half_h = float(camera.scale)
        self.half_w = self.half_h * self.w / self.h
        lo = np.min([p.min(axis=0) for p in points], axis=0) if points else self.focal
        hi = np.max([p.max(axis=0) for p in points], axis=0) if points else self.focal
        corners = np.array(
            [[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
        )
        depth = _dot(corners - self.focal, self.forward)
        pad = float(depth.max() - depth.min()) * 0.01 + 1e-9
        self.near = float(depth.min()) - pad  # drawing: planes close around the scene
        self.span = float(depth.max() - depth.min()) + 2 * pad
        eye = float(_dot(self.focal - np.asarray(camera.position, dtype=float), self.forward))
        near, far = _vtk_planes(float(depth.min()) + eye, float(depth.max()) + eye, self.half_h)
        self.out_near = near - eye  # what is handed out: VTK's planes, from the focal point
        self.out_span = far - near

    def project(self, points: np.ndarray) -> np.ndarray:
        p = points - self.focal
        x = (_dot(p, self.right) / self.half_w + 1) * 0.5 * self.w
        y = (1 - _dot(p, self.up) / self.half_h) * 0.5 * self.h
        z = (_dot(p, self.forward) - self.near) / self.span
        return np.stack([x, y, z], axis=-1)

    def handed_out(self, zbuf: np.ndarray) -> np.ndarray:
        """The depth buffer between VTK's planes; 1.0 stays "nothing drawn"."""
        moved = (zbuf * self.span + self.near - self.out_near) / self.out_span
        out: np.ndarray = np.where(zbuf < 1.0, moved, 1.0)
        return out

    def matrix(self) -> np.ndarray:
        """The same projection as a 4x4 world -> clip matrix (see raster.Rendered.project)."""
        out = np.zeros((4, 4))
        out[0, :3] = self.right / self.half_w
        out[0, 3] = -_dot(self.focal, self.right) / self.half_w
        out[1, :3] = self.up / self.half_h
        out[1, 3] = -_dot(self.focal, self.up) / self.half_h
        out[2, :3] = 2 * self.forward / self.out_span
        out[2, 3] = -2 * (_dot(self.focal, self.forward) + self.out_near) / self.out_span - 1
        out[3, 3] = 1.0
        return out


def _shade(view: _View, tris: np.ndarray, color: Color) -> np.ndarray:
    """One flat colour per triangle: ambient 0.35, a headlight and a fill light from the upper left."""
    e1, e2 = tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]
    n = np.stack(
        [
            e1[:, 1] * e2[:, 2] - e1[:, 2] * e2[:, 1],
            e1[:, 2] * e2[:, 0] - e1[:, 0] * e2[:, 2],
            e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0],
        ],
        axis=1,
    )
    length = np.sqrt(_dot_rows(n, n))
    n = n / np.where(length > 0, length, 1.0)[:, None]
    toward = -view.forward
    facing = _dot(n, toward)
    n = np.where((facing < 0)[:, None], -n, n)  # both sides of a triangle are lit
    fill = _unit(-view.right + view.up + toward)
    light = 0.35 + 0.7 * (0.75 * np.abs(facing) + 0.45 * np.maximum(_dot(n, fill), 0.0))
    shaded = light[:, None] * np.asarray(color, dtype=float)[None, :] * 255.0 + 0.5
    out: np.ndarray = np.clip(shaded, 0, 255).astype(np.uint8)
    return out


def _dot_rows(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    out: np.ndarray = a[:, 0] * b[:, 0] + a[:, 1] * b[:, 1] + a[:, 2] * b[:, 2]
    return out


def _runs(counts: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """For counts [2, 3]: owners [0, 0, 1, 1, 1] and places within each owner [0, 1, 0, 1, 2]."""
    owner = np.repeat(np.arange(len(counts)), counts)
    local = np.arange(int(counts.sum())) - np.repeat(np.cumsum(counts) - counts, counts)
    return owner, local


def _chunks(counts: np.ndarray, limit: int) -> list[slice]:
    """Consecutive slices of *counts* whose sums stay near *limit* (one large entry gets a slice of its own)."""
    total = np.cumsum(counts)
    out: list[slice] = []
    start = 0
    while start < len(counts):
        base = total[start - 1] if start else 0
        stop = max(int(np.searchsorted(total, base + limit, side="right")), start + 1)
        out.append(slice(start, stop))
        start = stop
    return out


def _fill(
    view: _View, screen: np.ndarray, colors: np.ndarray, zbuf: np.ndarray, rgb: np.ndarray
) -> None:
    """Draw triangles given in screen space; the nearest wins, and of equal depths the earliest."""
    a, b, c = screen[:, 0], screen[:, 1], screen[:, 2]
    area = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    top = np.clip(np.ceil(screen[:, :, 1].min(axis=1) - 0.5), 0, view.h).astype(np.int64)
    bottom = np.clip(np.floor(screen[:, :, 1].max(axis=1) - 0.5), -1, view.h - 1).astype(np.int64)
    rows = np.where(area != 0, np.maximum(bottom - top + 1, 0), 0)
    for part in _chunks(rows, ROW_LIMIT):  # in order, so ties come out the same
        # one entry per (triangle, pixel row): where the row's centre line enters and leaves the triangle
        local_owner, step = _runs(rows[part])
        owner = local_owner + part.start
        y = top[owner] + step
        cy = y + 0.5
        left = np.full(len(owner), np.inf)
        right = np.full(len(owner), -np.inf)
        for p, q in ((a, b), (b, c), (c, a)):
            start, end = p[owner], q[owner]
            dy = end[:, 1] - start[:, 1]
            crosses = (
                (np.minimum(start[:, 1], end[:, 1]) <= cy)
                & (cy <= np.maximum(start[:, 1], end[:, 1]))
                & (dy != 0)
            )
            x = start[:, 0] + (cy - start[:, 1]) * (end[:, 0] - start[:, 0]) / np.where(
                dy != 0, dy, 1.0
            )
            left = np.where(crosses, np.minimum(left, x), left)
            right = np.where(crosses, np.maximum(right, x), right)
        found = left <= right
        x0 = np.clip(np.ceil(np.where(found, left, 0.0) - 0.5 - 1e-9), 0, view.w).astype(np.int64)
        x1 = np.clip(np.floor(np.where(found, right, -1.0) - 0.5 + 1e-9), -1, view.w - 1).astype(
            np.int64
        )
        width = np.where(found, np.maximum(x1 - x0 + 1, 0), 0)
        keep = np.nonzero(width > 0)[0]
        for piece in _chunks(width[keep], BATCH):
            span = keep[piece]
            which, along = _runs(width[span])
            tri = owner[span][which]
            px = x0[span][which] + along
            py = y[span][which]
            cx, cyy = px + 0.5, py + 0.5
            pa, pb, pc, s = a[tri], b[tri], c[tri], area[tri]
            wa = (
                (pc[:, 0] - pb[:, 0]) * (cyy - pb[:, 1]) - (pc[:, 1] - pb[:, 1]) * (cx - pb[:, 0])
            ) / s
            wb = (
                (pa[:, 0] - pc[:, 0]) * (cyy - pc[:, 1]) - (pa[:, 1] - pc[:, 1]) * (cx - pc[:, 0])
            ) / s
            z = wa * pa[:, 2] + wb * pb[:, 2] + (1.0 - wa - wb) * pc[:, 2]
            pix = py * view.w + px
            before = zbuf[pix]
            np.minimum.at(zbuf, pix, z)
            wins = (z < before) & (z == zbuf[pix])
            rgb[pix[wins][::-1]] = colors[tri[wins][::-1]]  # reversed: the earliest is written last


def _clip_segments(view: _View, segments: np.ndarray) -> np.ndarray:
    """The parts of the screen-space segments (n, 2, 3) that lie in or just around the view.

    A close-up puts the far ends of edges millions of pixels away; they must not be stepped through.
    """
    start, delta = segments[:, 0], segments[:, 1] - segments[:, 0]
    t0, t1 = np.zeros(len(segments)), np.ones(len(segments))
    keep = np.ones(len(segments), dtype=bool)
    for axis, size in ((0, view.w), (1, view.h)):
        d = delta[:, axis]
        low = -CLIP_MARGIN - start[:, axis]
        high = size + CLIP_MARGIN - start[:, axis]
        moving = d != 0
        safe = np.where(moving, d, 1.0)
        near = np.minimum(low / safe, high / safe)
        far = np.maximum(low / safe, high / safe)
        t0 = np.where(moving, np.maximum(t0, near), t0)
        t1 = np.where(moving, np.minimum(t1, far), t1)
        keep &= moving | ((low <= 0) & (high >= 0))
    keep &= t0 <= t1
    ends = np.stack([start + t0[:, None] * delta, start + t1[:, None] * delta], axis=1)
    whole = (t0 == 0.0) & (t1 == 1.0)
    ends[whole] = segments[whole]  # untouched segments keep their exact ends
    out: np.ndarray = ends[keep]
    return out


def _lines(view: _View, segments: np.ndarray, zbuf: np.ndarray, rgb: np.ndarray) -> None:
    """Black edges about 1.5 pixels wide, hidden where a nearer surface covers them."""
    segments = _clip_segments(view, segments)
    d = segments[:, 1] - segments[:, 0]
    steps = np.ceil(np.maximum(np.abs(d[:, 0]), np.abs(d[:, 1]))).astype(np.int64) + 1
    hit = np.zeros(view.w * view.h, dtype=bool)
    for part in _chunks(steps, BATCH):
        which, local = _runs(steps[part])
        owner = which + part.start
        t = local / np.maximum(steps[owner] - 1, 1)
        p = segments[owner, 0] + t[:, None] * d[owner]
        flat = (np.abs(d[:, 0]) >= np.abs(d[:, 1]))[owner]
        x = np.floor(p[:, 0]).astype(np.int64)
        y = np.floor(p[:, 1]).astype(np.int64)
        under = np.clip(y, 0, view.h - 1) * view.w + np.clip(x, 0, view.w - 1)
        seen = p[:, 2] <= zbuf[under] + EDGE_TOL  # judged where the line itself runs
        # one pixel everywhere, and a second one beside every other step: about 1.5 pixels
        for extra, take in ((0, seen), (1, seen & (local % 2 == 0))):
            ex = x - np.where(flat, 0, extra)
            ey = y - np.where(flat, extra, 0)
            ok = take & (ex >= 0) & (ex < view.w) & (ey >= 0) & (ey < view.h)
            hit[ey[ok] * view.w + ex[ok]] = True
    rgb[hit] = 0


def draw(
    items: list[SceneItem], camera: CameraSpec, size: tuple[int, int], colors: list[Color]
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(RGB image, depth buffer with row 0 at the top, world -> clip matrix) of *items* in their *colors*."""
    placed = [_place(item, item.mesh.vertices) for item in items]
    view = _View(camera, size, [p for p in placed if len(p)])
    zbuf = np.full(view.w * view.h, 1.0)
    rgb = np.full((view.w * view.h, 3), 255, dtype=np.uint8)
    segments: list[np.ndarray] = []
    for item, vertices, color in zip(items, placed, colors, strict=True):
        if len(item.mesh.triangles):
            tris = vertices[item.mesh.triangles]
            _fill(view, view.project(tris), _shade(view, tris, color), zbuf, rgb)
        for line in item.mesh.edges:
            s = view.project(_place(item, np.asarray(line, dtype=float)))
            segments.append(np.stack([s[:-1], s[1:]], axis=1))
    if segments:
        _lines(view, np.concatenate(segments), zbuf, rgb)
    shape = (view.h, view.w)
    depths = view.handed_out(zbuf).reshape(shape).astype(np.float32)
    return rgb.reshape(*shape, 3), depths, view.matrix()
