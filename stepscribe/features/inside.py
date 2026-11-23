# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""The inside of a housing-like part: how big the cavity is, how deep, how thick its walls are.

The outside of a design is measured everywhere else; this module measures what a tray, a box or a
lid looks like from its open side. It casts rays along the part's own box axes (the same triangulation
the wall-thickness sampling uses), picks the side the cavity opens toward, and reads from the
columns of rays:

* the free depth of every column (rim down to the floor) and so the free volume;
* the floor thickness (the two hits of a column that ends in the floor);
* the walls round the cavity (rays sideways from the cavity's edge cells);
* the extent of the cavity across the opening (the rays that find the walls at its far ends).

Every number is an estimate from a triangulation. A part with no open cavity (a solid block, a plate
with holes, a part whose cavity is closed on every side, an open channel) gets no inside facts.
"""

from __future__ import annotations

import numpy as np

from stepscribe.geometry.part_geom import PartGeom
from stepscribe.geometry.raycast import TriMesh
from stepscribe.models.schema import InsideFacts, OrientedBBox, Vec3

PICK_GRID = 10  # columns per side when choosing which way the cavity opens
FULL_GRID = 28  # columns per side for the measurement
MARGIN_MM = 1.0  # rays start this far outside the part
MAX_TRIANGLES = 150_000  # beyond this the part is not cast against (it would take minutes)
MIN_CAVITY_SHARE = 0.08  # of the columns must be a cavity for the part to have an inside
MIN_DEPTH_MM = 1.0  # a recess shallower than this (and than the share below) is not a cavity
MIN_DEPTH_SHARE = 0.05  # of the part's size along the opening direction
MAX_WALL_SAMPLES = 48
FACE_TOL_MM = 0.25  # a face centroid this close to the cavity's box still counts as inside it
PLATEAU_BIN_MM = 0.25  # columns whose floors differ by less than this are on one level
PLATEAU_TOL_MM = 0.4
END_SAMPLES = 7  # rays tried at each end of the cavity when measuring across it
SAME_HIT_MM = 1e-4  # two hits this close are one surface seen through a shared edge


def _hits(mesh: TriMesh, origin: np.ndarray, direction: np.ndarray) -> list[float]:
    """The distances of the surfaces a ray crosses, one per surface."""
    t = mesh.hits(origin, direction)
    if len(t) < 2:
        return [float(x) for x in t]
    keep = np.r_[True, np.diff(t) > SAME_HIT_MM]
    return [float(x) for x in t[keep]]


class _Frame:
    """The part's box: centre, three unit axes, half sizes."""

    def __init__(self, obb: OrientedBBox) -> None:
        self.centre = np.array([obb.center.x, obb.center.y, obb.center.z])
        self.axes = [np.array([v.x, v.y, v.z]) for v in obb.axes]
        h = obb.half_sizes
        self.half = np.array([h.x, h.y, h.z])


class _Columns:
    """The rays cast from one side of the part straight along the opening direction."""

    def __init__(self, mesh: TriMesh, frame: _Frame, k: int, sign: int, grid: int) -> None:
        self.frame, self.k, self.sign, self.grid = frame, k, sign, grid
        self.u_idx, self.v_idx = [m for m in range(3) if m != k]
        self.opening = frame.axes[k] * sign
        self.extent = 2.0 * float(frame.half[k])
        hu, hv = float(frame.half[self.u_idx]), float(frame.half[self.v_idx])
        self.cell_u, self.cell_v = 2.0 * hu / grid, 2.0 * hv / grid
        self.u_pos = (np.arange(grid) + 0.5) * self.cell_u - hu
        self.v_pos = (np.arange(grid) + 0.5) * self.cell_v - hv
        top = frame.centre + self.opening * (float(frame.half[k]) + MARGIN_MM)
        self.free = np.zeros((grid, grid))  # free depth of each column, 0 where there is no cavity
        self.floor = np.full((grid, grid), np.nan)  # floor thickness of each cavity column
        self.has_floor = np.zeros((grid, grid), dtype=bool)
        for i in range(grid):
            for j in range(grid):
                origin = (
                    top
                    + frame.axes[self.u_idx] * self.u_pos[i]
                    + frame.axes[self.v_idx] * self.v_pos[j]
                )
                hits = _hits(mesh, origin, -self.opening)
                if not hits:
                    continue  # a column that goes right through: not a floor
                self.has_floor[i, j] = True
                self.free[i, j] = max(0.0, hits[0] - MARGIN_MM)
                if len(hits) > 1:
                    self.floor[i, j] = hits[1] - hits[0]
        self.min_depth = max(MIN_DEPTH_MM, MIN_DEPTH_SHARE * self.extent)
        self.depth = 0.0  # from the highest point of the part down to the floor of the cavity
        self.cavity = np.zeros((grid, grid), dtype=bool)
        deep = self.has_floor & (self.free >= self.min_depth)
        if deep.any():
            # the floor is the flat level that the most columns end on, below the minimum depth
            bins = np.round(self.free[deep] / PLATEAU_BIN_MM).astype(int)
            values, counts = np.unique(bins, return_counts=True)
            mode = int(values[np.flatnonzero(counts == counts.max())[-1]])
            level = float(np.median(self.free[deep][bins == mode]))
            self.cavity = self.has_floor & (np.abs(self.free - level) <= PLATEAU_TOL_MM)
            self.depth = level
        self.rim_drop = self._rim_drop()  # the walls end this far below the highest point

    def _rim_drop(self) -> float:
        """How far below the part's highest point the walls round the cavity end: the typical depth of
        the columns beside the cavity (a tall post or one high wall must not set the rim)."""
        cav = self.cavity
        if not cav.any():
            return 0.0
        near = np.zeros_like(cav)
        near[1:, :] |= cav[:-1, :]
        near[:-1, :] |= cav[1:, :]
        near[:, 1:] |= cav[:, :-1]
        near[:, :-1] |= cav[:, 1:]
        ring = near & ~cav & self.has_floor & (self.free < self.depth - PLATEAU_TOL_MM)
        return float(np.median(self.free[ring])) if ring.any() else 0.0

    @property
    def share(self) -> float:
        return float(self.cavity.sum()) / (self.grid * self.grid)

    @property
    def volume(self) -> float:
        return float(self.cavity.sum()) * (self.depth - self.rim_drop) * self.cell_u * self.cell_v

    def point(self, i: int, j: int, depth: float) -> np.ndarray:
        """A point in column (i, j), ``depth`` below the rim."""
        f = self.frame
        rim = f.centre + self.opening * float(f.half[self.k])
        out: np.ndarray = (
            rim
            - self.opening * depth
            + f.axes[self.u_idx] * self.u_pos[i]
            + f.axes[self.v_idx] * self.v_pos[j]
        )
        return out


def _walled(mesh: TriMesh, cols: _Columns) -> int:
    """How many of the two plan axes the cavity is walled in along (0, 1 or 2)."""
    return sum(_across(mesh, cols, ax) is not None for ax in ("u", "v"))


def _pick(mesh: TriMesh, frame: _Frame) -> _Columns | None:
    """The side the cavity opens toward: the cavity walled in on the most sides, then the one that
    holds the most air."""
    best: tuple[int, float] | None = None
    chosen: _Columns | None = None
    for k in range(3):
        for sign in (1, -1):
            cols = _Columns(mesh, frame, k, sign, PICK_GRID)
            if cols.share < MIN_CAVITY_SHARE:
                continue
            rank = (_walled(mesh, cols), cols.volume)
            if best is None or rank > best:
                best, chosen = rank, cols
    return chosen


def _across(mesh: TriMesh, cols: _Columns, axis: str) -> tuple[float, float] | None:
    """(extent, middle) of the cavity along one plan axis, from the walls found at its two ends (the
    outermost wall a ray finds at each end). None when no ray finds a wall at both ends."""
    which = 0 if axis == "u" else 1
    idx = np.argwhere(cols.cavity)
    step_axis = cols.frame.axes[cols.u_idx if which == 0 else cols.v_idx]
    pos = cols.u_pos if which == 0 else cols.v_pos
    ends: list[float | None] = []
    for end, direction in ((int(idx[:, which].min()), -1.0), (int(idx[:, which].max()), 1.0)):
        cells = idx[idx[:, which] == end]
        pick = np.linspace(0, len(cells) - 1, min(END_SAMPLES, len(cells))).astype(int)
        found: list[float] = []
        for c in pick:
            i, j = int(cells[c][0]), int(cells[c][1])
            hits = _hits(mesh, cols.point(i, j, cols.depth * 0.5), step_axis * direction)
            if hits:
                found.append(float(pos[(i, j)[which]]) + direction * hits[0])
        ends.append((min(found) if direction < 0 else max(found)) if found else None)
    if ends[0] is None or ends[1] is None:
        return None
    return ends[1] - ends[0], (ends[1] + ends[0]) / 2.0


def _wall_samples(mesh: TriMesh, cols: _Columns) -> list[float]:
    """Wall thickness measured sideways from the edge cells of the cavity."""
    cav, g = cols.cavity, cols.grid
    edges: list[tuple[int, int, int, int]] = []
    for i, j in np.argwhere(cav):
        for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ni, nj = int(i) + di, int(j) + dj
            if not (0 <= ni < g and 0 <= nj < g) or not cav[ni, nj]:
                edges.append((int(i), int(j), di, dj))
    if len(edges) > MAX_WALL_SAMPLES:
        pick = np.linspace(0, len(edges) - 1, MAX_WALL_SAMPLES).astype(int)
        edges = [edges[int(p)] for p in pick]
    out: list[float] = []
    for i, j, di, dj in edges:
        direction = cols.frame.axes[cols.u_idx] * di if di else cols.frame.axes[cols.v_idx] * dj
        cell = float(cols.cell_u if di else cols.cell_v)
        hits = _hits(mesh, cols.point(i, j, cols.depth * 0.5), direction)
        if len(hits) > 1 and hits[0] <= 1.5 * cell:
            out.append(hits[1] - hits[0])
    return out


def _count_faces(
    geom: PartGeom,
    cols: _Columns,
    centre_uv: tuple[float, float],
    inner: tuple[float, float],
    floor_h: float,
) -> tuple[int, int, int]:
    """(inside, back, outside): by where the centre of each face sits relative to the cavity."""
    f = cols.frame
    inside = back = outside = 0
    for face in geom.table.faces:
        d = np.asarray(face.centroid, dtype=float) - f.centre
        height = float(d @ cols.opening)
        u = float(d @ f.axes[cols.u_idx])
        v = float(d @ f.axes[cols.v_idx])
        within = (
            abs(u - centre_uv[0]) <= inner[0] / 2 + FACE_TOL_MM
            and abs(v - centre_uv[1]) <= inner[1] / 2 + FACE_TOL_MM
            and floor_h - FACE_TOL_MM <= height < float(f.half[cols.k]) - FACE_TOL_MM
        )
        if within:
            inside += 1
        elif height < floor_h - FACE_TOL_MM:
            back += 1
        else:
            outside += 1
    return inside, back, outside


def _vec3(v: np.ndarray) -> Vec3:
    """A point in mm, to a micron."""
    x, y, z = (round(float(c), 3) + 0.0 for c in v)
    return Vec3(x=x, y=y, z=z)


def _vec(v: np.ndarray) -> Vec3:
    """A unit vector with the rounding noise (1e-10, -0.0) taken off."""
    x, y, z = (round(float(c), 6) + 0.0 for c in v)
    return Vec3(x=x, y=y, z=z)


def _axis_word(v: np.ndarray) -> str:
    from stepscribe.features.cutouts import axis_word

    return axis_word(v)


def inside_facts(geom: PartGeom, obb: OrientedBBox) -> InsideFacts | None:
    """The inside facts of a part, or None when it has no cavity open on one side."""
    mesh = geom.trimesh
    if mesh is None or mesh.count > MAX_TRIANGLES:
        return None
    frame = _Frame(obb)
    pick = _pick(mesh, frame)
    if pick is None:
        return None
    cols = _Columns(mesh, frame, pick.k, pick.sign, FULL_GRID)
    if cols.share < MIN_CAVITY_SHARE:
        return None
    across_u, across_v = _across(mesh, cols, "u"), _across(mesh, cols, "v")
    if across_u is None and across_v is None:
        return None  # open on every side round: a rail or a post, not a cavity
    idx = np.argwhere(cols.cavity)
    cell_u, cell_v = cols.cell_u, cols.cell_v
    size_u = across_u[0] if across_u else (int(idx[:, 0].max() - idx[:, 0].min()) + 1) * cell_u
    size_v = across_v[0] if across_v else (int(idx[:, 1].max() - idx[:, 1].min()) + 1) * cell_v
    depth = cols.depth - cols.rim_drop  # from the top of the walls to the floor
    if size_u <= 0 or size_v <= 0 or depth <= 0:
        return None
    volume = cols.volume
    fill = min(1.0, volume / (size_u * size_v * depth)) if size_u * size_v * depth else 0.0
    floors = cols.floor[cols.cavity]
    floors = floors[~np.isnan(floors)]
    walls = _wall_samples(mesh, cols)
    # the cavity's centre in the plan, for sorting the faces
    centre_u = (
        across_u[1]
        if across_u
        else float(cols.u_pos[idx[:, 0].min()] + cols.u_pos[idx[:, 0].max()]) / 2.0
    )
    centre_v = (
        across_v[1]
        if across_v
        else float(cols.v_pos[idx[:, 1].min()] + cols.v_pos[idx[:, 1].max()]) / 2.0
    )
    rim_centre = (
        frame.centre
        + frame.axes[cols.u_idx] * centre_u
        + frame.axes[cols.v_idx] * centre_v
        + cols.opening * (float(frame.half[cols.k]) - cols.rim_drop)
    )
    floor_h = float(frame.half[cols.k]) - cols.depth
    n_in, n_back, n_out = _count_faces(geom, cols, (centre_u, centre_v), (size_u, size_v), floor_h)
    u_axis, v_axis = frame.axes[cols.u_idx], frame.axes[cols.v_idx]
    if size_v > size_u:  # the longer side first
        size_u, size_v = size_v, size_u
        u_axis, v_axis = v_axis, u_axis
    o = cols.opening
    side_wall = float(np.median(walls)) if walls else None
    floor = float(np.median(floors)) if len(floors) else None
    return InsideFacts(
        opening_normal=_vec(o),
        opens_toward=_axis_word(o),
        rim_centre=_vec3(rim_centre),
        length_axis=_vec(u_axis),
        width_axis=_vec(v_axis),
        inner_length_mm=round(size_u, 2),
        inner_width_mm=round(size_v, 2),
        inner_depth_mm=round(depth, 2),
        free_volume_mm3=round(volume, 1),
        cavity_fill=round(fill, 3),
        floor_thickness_mm=round(floor, 2) if floor is not None else None,
        side_wall_mm=round(side_wall, 2) if side_wall is not None else None,
        faces_inside=n_in,
        faces_back=n_back,
        faces_outside=n_out,
        evidence=(
            f"{int(cols.cavity.sum())} of {cols.grid**2} ray columns, cast in from the side that "
            f"opens toward {_axis_word(o)}, end on one floor {depth:.1f} mm below the top of the walls"
        ),
    )


__all__ = ["inside_facts"]
