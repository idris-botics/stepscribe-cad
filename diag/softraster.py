"""A prototype renderer in plain numpy: orthographic, flat shading, black edges, z-buffer. No GPU, no display.

Only element-wise float operations and square roots are used (no BLAS products, no trigonometry), so that equal input
should give equal pixels on every platform. Scratch experiment, not product code.
"""

import numpy as np

BATCH = 500_000  # candidate pixels per pass
ROW_LIMIT = 400_000
EDGE_TOL = 2e-3  # as the product's DEPTH_TOL


def _unit(v):
    return v / np.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])


def _cross(a, b):
    return np.array([a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]])


def _dot(points, v):
    return points[..., 0] * v[0] + points[..., 1] * v[1] + points[..., 2] * v[2]


class View:
    def __init__(self, camera, size, lo, hi):
        self.w, self.h = size
        self.forward = _unit(np.asarray(camera.focal, float) - np.asarray(camera.position, float))
        self.right = _unit(_cross(self.forward, np.asarray(camera.view_up, float)))
        self.up = _cross(self.right, self.forward)
        self.focal = np.asarray(camera.focal, float)
        self.half_h = float(camera.scale)
        self.half_w = self.half_h * self.w / self.h
        corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
        d = _dot(corners - self.focal, self.forward)
        pad = (d.max() - d.min()) * 0.01 + 1e-9
        self.near, self.span = d.min() - pad, (d.max() - d.min()) + 2 * pad

    def project(self, points):
        p = points - self.focal
        x = (_dot(p, self.right) / self.half_w + 1) * 0.5 * self.w
        y = (1 - _dot(p, self.up) / self.half_h) * 0.5 * self.h
        z = (_dot(p, self.forward) - self.near) / self.span
        return np.stack([x, y, z], axis=-1)


def _shade(view, tris_world, color):
    e1 = tris_world[:, 1] - tris_world[:, 0]
    e2 = tris_world[:, 2] - tris_world[:, 0]
    n = np.stack([e1[:, 1] * e2[:, 2] - e1[:, 2] * e2[:, 1], e1[:, 2] * e2[:, 0] - e1[:, 0] * e2[:, 2],
                  e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]], axis=1)
    length = np.sqrt(n[:, 0] * n[:, 0] + n[:, 1] * n[:, 1] + n[:, 2] * n[:, 2])
    n = n / np.where(length > 0, length, 1.0)[:, None]
    toward = -view.forward
    facing = _dot(n, toward)
    n = np.where((facing < 0)[:, None], -n, n)
    fill = _unit(-view.right + view.up + toward)
    light = 0.35 + 0.7 * (0.75 * np.abs(facing) + 0.45 * np.maximum(_dot(n, fill), 0.0))
    return np.clip(light[:, None] * np.asarray(color, float)[None, :] * 255.0 + 0.5, 0, 255).astype(np.uint8)


def _fill(view, screen, colors, zbuf, rgb):
    a, b, c = screen[:, 0], screen[:, 1], screen[:, 2]
    area = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    y0 = np.clip(np.ceil(screen[:, :, 1].min(axis=1) - 0.5), 0, view.h).astype(np.int64)
    y1 = np.clip(np.floor(screen[:, :, 1].max(axis=1) - 0.5), -1, view.h - 1).astype(np.int64)
    rows = np.where(area != 0, np.maximum(y1 - y0 + 1, 0), 0)
    if rows.sum() > ROW_LIMIT and len(screen) > 1:  # bounded memory; halves are drawn in order, so ties do not change
        half = len(screen) // 2
        _fill(view, screen[:half], colors[:half], zbuf, rgb)
        _fill(view, screen[half:], colors[half:], zbuf, rgb)
        return
    # one entry per (triangle, pixel row): where the row's centre line enters and leaves the triangle
    owner = np.repeat(np.arange(len(screen)), rows)
    y = y0[owner] + np.arange(rows.sum()) - np.repeat(np.cumsum(rows) - rows, rows)
    cy = y + 0.5
    left = np.full(len(owner), np.inf)
    right = np.full(len(owner), -np.inf)
    for p, q in ((a, b), (b, c), (c, a)):
        P, Q = p[owner], q[owner]
        dy = Q[:, 1] - P[:, 1]
        crosses = (np.minimum(P[:, 1], Q[:, 1]) <= cy) & (cy <= np.maximum(P[:, 1], Q[:, 1])) & (dy != 0)
        x = P[:, 0] + (cy - P[:, 1]) * (Q[:, 0] - P[:, 0]) / np.where(dy != 0, dy, 1.0)
        left = np.where(crosses, np.minimum(left, x), left)
        right = np.where(crosses, np.maximum(right, x), right)
    found = left <= right
    x0 = np.clip(np.ceil(np.where(found, left, 0.0) - 0.5 - 1e-9), 0, view.w).astype(np.int64)
    x1 = np.clip(np.floor(np.where(found, right, -1.0) - 0.5 + 1e-9), -1, view.w - 1).astype(np.int64)
    width = np.where(found, np.maximum(x1 - x0 + 1, 0), 0)
    keep = np.nonzero(width > 0)[0]
    total = np.cumsum(width[keep])
    start = 0
    while start < len(keep):
        base = total[start - 1] if start else 0
        stop = max(int(np.searchsorted(total, base + BATCH, side="right")), start + 1)
        span = keep[start:stop]
        start = stop
        n = width[span]
        tri = np.repeat(owner[span], n)
        px = np.repeat(x0[span], n) + np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n)
        py = np.repeat(y[span], n)
        cx, cyy = px + 0.5, py + 0.5
        A, B, C, s = a[tri], b[tri], c[tri], area[tri]
        wa = ((C[:, 0] - B[:, 0]) * (cyy - B[:, 1]) - (C[:, 1] - B[:, 1]) * (cx - B[:, 0])) / s
        wb = ((A[:, 0] - C[:, 0]) * (cyy - C[:, 1]) - (A[:, 1] - C[:, 1]) * (cx - C[:, 0])) / s
        wc = 1.0 - wa - wb
        pix = py * view.w + px
        z = wa * A[:, 2] + wb * B[:, 2] + wc * C[:, 2]
        # keep, of each pixel, the nearest depth: first lower the buffer, then colour the candidates that set it
        before = zbuf[pix]
        np.minimum.at(zbuf, pix, z)
        win = (z < before) & (z == zbuf[pix])
        rgb[pix[win][::-1]] = colors[tri[win][::-1]]  # of equal depths the earliest triangle is written last


def _lines(view, segments, zbuf, rgb):
    """segments: (n, 2, 3) in screen space; drawn black, about 1.5 px wide, behind-surface parts hidden."""
    d = segments[:, 1] - segments[:, 0]
    steps = (np.ceil(np.maximum(np.abs(d[:, 0]), np.abs(d[:, 1]))).astype(np.int64) + 1)
    owner = np.repeat(np.arange(len(segments)), steps)
    local = np.arange(steps.sum()) - np.repeat(np.cumsum(steps) - steps, steps)
    t = local / np.maximum(steps[owner] - 1, 1)
    p = segments[owner, 0] + t[:, None] * d[owner]
    hit = np.zeros(view.w * view.h, bool)
    flat = (np.abs(d[:, 0]) >= np.abs(d[:, 1]))[owner]
    for extra in (0, 1):  # one pixel, plus half of a second one: about 1.5 px
        take = np.ones(len(p), bool) if extra == 0 else (local % 2 == 0)
        x = np.floor(p[:, 0]).astype(np.int64) - np.where(flat, 0, extra)
        y = np.floor(p[:, 1]).astype(np.int64) - np.where(flat, extra, 0)
        ok = take & (x >= 0) & (x < view.w) & (y >= 0) & (y < view.h)
        pix = y[ok] * view.w + x[ok]
        # visible when no clearly nearer surface covers the pixel the line itself runs through
        cx = np.clip(np.floor(p[ok, 0]).astype(np.int64), 0, view.w - 1)
        cy = np.clip(np.floor(p[ok, 1]).astype(np.int64), 0, view.h - 1)
        seen = p[ok, 2] <= zbuf[cy * view.w + cx] + EDGE_TOL
        hit[pix[seen]] = True
    rgb[hit] = 0


def render(items, camera, size):
    lo = np.min([i.bounds()[0] for i in items], axis=0)
    hi = np.max([i.bounds()[1] for i in items], axis=0)
    view = View(camera, size, lo, hi)
    zbuf = np.full(view.w * view.h, 1.0)
    rgb = np.full((view.w * view.h, 3), 255, np.uint8)
    segments = []
    for item in items:
        m = item.matrix
        shift = m[:3, 3] + item.offset

        def place(v, m=m, shift=shift):
            return np.stack([_dot(v, m[0, :3]), _dot(v, m[1, :3]), _dot(v, m[2, :3])], axis=-1) + shift

        if len(item.mesh.triangles):
            tris = place(item.mesh.vertices)[item.mesh.triangles]
            _fill(view, view.project(tris), _shade(view, tris, item.color), zbuf, rgb)
        for line in item.mesh.edges:
            s = view.project(place(np.asarray(line, float)))
            segments.append(np.stack([s[:-1], s[1:]], axis=1))
    if segments:
        _lines(view, np.concatenate(segments), zbuf, rgb)
    return rgb.reshape(view.h, view.w, 3), zbuf.reshape(view.h, view.w)
