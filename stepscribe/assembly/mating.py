# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Which feature of one part meets which feature of another, and the gap between them.

Two kinds of pairs are found between parts whose boxes are within 2 mm:

- **groove and rib** (``groove_rib``): a cut-out of one part has two opposite walls; the other part has a face
  that faces each wall, parallel to it and overlapping it. The clearance is the sum of the two gaps (the width
  of the cut-out minus the width of what is in it); each side is also reported.
- **pin and hole** (``pin_hole``): a full cylinder of one part sits in a coaxial bore of the other, over some
  length. The clearance is the diametral difference.

The class comes from the number only: ``clearance`` above 0.01 mm, ``transition`` within 0.01 mm either way,
``interference`` below it. It never says whether a fit is good. The distances are measured on the faces; no
catalogue, no tolerance standard and no material is involved.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepGProp import BRepGProp
from OCP.gp import gp_Trsf, gp_Vec
from OCP.GProp import GProp_GProps

from stepscribe import config
from stepscribe.assembly.contacts import CYL_COAXIAL_TOL, PartFaces
from stepscribe.assembly.tree import InstanceData, to_trsf
from stepscribe.geometry.occ_utils import Vec, transform_shape
from stepscribe.ids import id_key
from stepscribe.models.schema import Mate

MATE_RANGE_MM = 2.0  # parts whose boxes are further apart than this are not paired
MAX_GAP_MM = 2.0  # a facing face further than this from the wall is not what the cut-out holds
TRANSITION_MM = 0.01  # within this the fit is a transition
PARALLEL_DEG = 0.5
MIN_OVERLAP_FRACTION = 0.2  # of the smaller face; a corner touching a wall is not a rib
MIN_OVERLAP_MM2 = 0.01
MAX_PAIRS = 400
MAX_MATES = 200


def fit_class(clearance_mm: float) -> str:
    """The class by the number only."""
    if clearance_mm > TRANSITION_MM:
        return "clearance"
    if clearance_mm >= -TRANSITION_MM:
        return "transition"
    return "interference"


@dataclass(frozen=True)
class _Raw:
    kind: str
    female: InstanceData  # holds the groove or the bore
    male: InstanceData
    feature_a: str
    feature_b: str
    clearance: float
    sides: tuple[float, float] | None


def _fid(index: int) -> str:
    return f"F{index + 1:04d}"


def _projected_overlap(a: InstanceData, fa: int, b: InstanceData, fb: int, shift: Vec) -> float:
    """Area of the overlap of face *fa* of A and face *fb* of B moved by *shift* (assembly frame)."""
    face_a = transform_shape(a.ap.geom.table.faces[fa].face, to_trsf(a.matrix))
    face_b = transform_shape(b.ap.geom.table.faces[fb].face, to_trsf(b.matrix))
    trsf = gp_Trsf()
    trsf.SetTranslation(gp_Vec(float(shift[0]), float(shift[1]), float(shift[2])))
    face_b = transform_shape(face_b, trsf)
    common = BRepAlgoAPI_Common(face_a, face_b)
    if not common.IsDone():
        return 0.0
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(common.Shape(), props)
    return float(props.Mass())


# ------------------------------------------------------------------------------ groove and rib
def _wall_pair(
    a: InstanceData, fa: PartFaces, face_idx: set[int], entry: Vec
) -> tuple[int, int] | None:
    """The two opposite walls of a cut-out (indices into ``fa.planes``), the closest pair."""
    walls = [
        k
        for k, p in enumerate(fa.planes)
        if p.index in face_idx and abs(float(np.dot(p.normal, entry))) < 0.05
    ]
    best: tuple[float, int, int] | None = None
    for i, k1 in enumerate(walls):
        for k2 in walls[i + 1 :]:
            p1, p2 = fa.planes[k1], fa.planes[k2]
            if float(np.dot(p1.normal, p2.normal)) > -math.cos(math.radians(PARALLEL_DEG)):
                continue
            width = abs(float(np.dot(p2.point - p1.point, p1.normal)))
            if best is None or width < best[0]:
                best = (width, k1, k2)
    return None if best is None else (best[1], best[2])


def _facing_face(
    a: InstanceData, fa: PartFaces, wall: int, b: InstanceData, fb: PartFaces
) -> tuple[float, int] | None:
    """(gap, face index of B) of the face of B that faces the wall, parallel to it and over it."""
    p = fa.planes[wall]
    n = a.rotation @ p.normal
    pa = a.to_global_point(p.point)
    best: tuple[float, float, int] | None = None
    for q in fb.planes:
        nb = b.rotation @ q.normal
        if float(np.dot(n, nb)) > -math.cos(math.radians(PARALLEL_DEG)):
            continue
        gap = float(np.dot(b.to_global_point(q.point) - pa, n))
        if abs(gap) > MAX_GAP_MM:
            continue
        area = _projected_overlap(a, p.index, b, q.index, -gap * n)
        if area < max(MIN_OVERLAP_MM2, MIN_OVERLAP_FRACTION * min(p.area, q.area)):
            continue
        if best is None or area > best[0]:
            best = (area, gap, q.index)
    return None if best is None else (best[1], best[2])


def _groove_rib(a: InstanceData, fa: PartFaces, b: InstanceData, fb: PartFaces) -> list[_Raw]:
    """Every cut-out of A with a rib, tab or block of B in it (A holds the cut-out)."""
    out: list[_Raw] = []
    for cut in a.ap.part.cutouts:
        idx = {int(f[1:]) - 1 for f in cut.face_ids}
        entry = np.array(
            [cut.entry_normal.x, cut.entry_normal.y, cut.entry_normal.z]
        )  # the part's frame
        pair = _wall_pair(a, fa, idx, entry)
        if pair is None:
            continue
        found = [_facing_face(a, fa, w, b, fb) for w in pair]
        if found[0] is None or found[1] is None or found[0][1] == found[1][1]:
            continue
        g1, g2 = found[0][0], found[1][0]
        out.append(
            _Raw(
                "groove_rib",
                a,
                b,
                cut.id,
                f"faces {_fid(found[0][1])} and {_fid(found[1][1])}",
                g1 + g2,
                (g1, g2),
            )
        )
    return out


# ------------------------------------------------------------------------------ pin and hole
def _pin_hole(a: InstanceData, fa: PartFaces, b: InstanceData, fb: PartFaces) -> list[_Raw]:
    """Every full cylinder of one part sitting in a coaxial bore of the other."""
    out: list[_Raw] = []
    for shaft_inst, shaft_faces, bore_inst, bore_faces in ((a, fa, b, fb), (b, fb, a, fa)):
        for s in (c for c in shaft_faces.cylinders if c.convex):
            so = shaft_inst.to_global_point(s.origin)
            sd = shaft_inst.to_global_dir(s.direction)
            for h in (c for c in bore_faces.cylinders if not c.convex):
                ho = bore_inst.to_global_point(h.origin)
                hd = bore_inst.to_global_dir(h.direction)
                if abs(abs(float(np.dot(sd, hd))) - 1.0) > 1e-4:
                    continue
                off = ho - so
                if float(np.linalg.norm(off - sd * np.dot(off, sd))) > CYL_COAXIAL_TOL:
                    continue
                s0, s1 = sorted((float(np.dot(so, sd)) + s.t0, float(np.dot(so, sd)) + s.t1))
                sign = 1.0 if float(np.dot(hd, sd)) > 0 else -1.0
                h0, h1 = sorted(
                    (float(np.dot(ho, sd)) + sign * h.t0, float(np.dot(ho, sd)) + sign * h.t1)
                )
                if min(s1, h1) - max(s0, h0) <= config.LINEAR_TOL:
                    continue
                value = 2 * (h.radius - s.radius)
                if abs(value) > 2 * config.NEAR_MISS_MAX:
                    continue
                out.append(
                    _Raw(
                        "pin_hole",
                        bore_inst,
                        shaft_inst,
                        _hole_id(bore_inst, h.index),
                        _pin_id(shaft_inst, s.index),
                        value,
                        None,
                    )
                )
    return out


def _hole_id(inst: InstanceData, face_index: int) -> str:
    fid = _fid(face_index)
    for hole in inst.ap.part.holes:
        if any(fid in seg.face_ids for seg in hole.segments):
            return hole.id
    return f"bore face {fid}"


def _pin_id(inst: InstanceData, face_index: int) -> str:
    fid = _fid(face_index)
    for boss in inst.ap.part.bosses:
        if fid in boss.face_ids:
            return boss.id
    return f"cylinder face {fid}"


# ------------------------------------------------------------------------------ all pairs
def find_mates(instances: list[InstanceData], faces: dict[str, PartFaces]) -> list[Mate]:
    """The mating features of every pair of instances whose boxes are within 2 mm of each other."""
    if len(instances) < 2:
        return []
    lo = np.array([i.bounds[0] for i in instances]) - MATE_RANGE_MM
    hi = np.array([i.bounds[1] for i in instances]) + MATE_RANGE_MM
    pairs = [
        (i, j)
        for i in range(len(instances))
        for j in range(i + 1, len(instances))
        if not (np.any(lo[i] > hi[j]) or np.any(lo[j] > hi[i]))
    ][:MAX_PAIRS]
    raw: list[_Raw] = []
    for i, j in pairs:
        a, b = instances[i], instances[j]
        fa, fb = faces[a.part_id], faces[b.part_id]
        raw += _groove_rib(a, fa, b, fb) + _groove_rib(b, fb, a, fa)
        raw += _pin_hole(a, fa, b, fb)
    raw.sort(
        key=lambda r: (id_key(r.female.id), id_key(r.male.id), r.kind, r.feature_a, r.feature_b)
    )
    out = []
    for n, r in enumerate(raw[:MAX_MATES], 1):
        out.append(
            Mate(
                id=f"MT{n:03d}",
                kind=r.kind,
                instance_a=r.female.id,
                instance_b=r.male.id,
                feature_a=r.feature_a,
                feature_b=r.feature_b,
                clearance_mm=round(r.clearance, 4),
                gap_a_mm=None if r.sides is None else round(r.sides[0], 4),
                gap_b_mm=None if r.sides is None else round(r.sides[1], 4),
                fit=fit_class(r.clearance),
            )
        )
    return out


def mate_sentence(m: Mate, parts: dict[str, str] | None = None) -> str:
    """One plain line for a mate; *parts* maps an instance ID to its part ID."""
    from stepscribe.describe.phrases import fmt

    def who(instance: str) -> str:
        part = (parts or {}).get(instance)
        return f"{instance} ({part})" if part else instance

    if m.kind == "groove_rib":
        sides = (
            f"; {fmt(m.gap_a_mm, 2)} and {fmt(m.gap_b_mm, 2)} mm on the two sides"
            if m.gap_a_mm is not None and m.gap_b_mm is not None
            else ""
        )
        return (
            f"{m.id}: groove {m.feature_a} of {who(m.instance_a)} holds a rib or tab ({m.feature_b}) of "
            f"{who(m.instance_b)}: width clearance {fmt(m.clearance_mm, 2)} mm{sides} ({m.fit})"
        )
    return (
        f"{m.id}: bore {m.feature_a} of {who(m.instance_a)} holds {m.feature_b} of {who(m.instance_b)}: "
        f"diametral clearance {fmt(m.clearance_mm, 2)} mm ({m.fit})"
    )
