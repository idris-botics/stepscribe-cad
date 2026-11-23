# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""The extra image types of the ``standard`` and ``full`` image sets.

Every label drawn here is an ID (PRT, H, P, W) or a number; no name from the file reaches a picture.
Each type is built from one function that returns an image, so a failure in one is a one-line note
and the pack is still written.
"""

from __future__ import annotations

import importlib
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
from PIL import Image, ImageDraw

from stepscribe import limits
from stepscribe.describe.image_captions import (
    KINDS,
    MAX_HOLE_LABELS,
    caption_for,
    hole_label,
    hole_pattern_of,
)
from stepscribe.describe.phrases import fmt
from stepscribe.geometry.part_geom import PartGeom
from stepscribe.models.schema import Hole, HolePattern, Part, Report
from stepscribe.render.overlay import Label, _font, draw_labels, draw_text, save_png, text_size
from stepscribe.render.raster import Rendered, render_scene
from stepscribe.render.scene import (
    CameraSpec,
    SceneItem,
    fit_camera,
    part_color,
    scene_bounds,
    standard_camera,
)
from stepscribe.render.tessellate import tessellate

if TYPE_CHECKING:
    from stepscribe.api import Analysis
    from stepscribe.progress import Tracker
    from stepscribe.render.plan import ImagePlan

IMAGE_SETS = ("none", "basic", "standard", "full")
DEFAULT_MAX_SIDE = limits.IMAGE_MAX_SIDE
MIN_MAX_SIDE = 400
MAX_PARTS_PER_TYPE = 20  # parts that get a per-part extra image, most important first
MAX_EXTRA_IMAGES = 60  # all extra images of one pack
MAX_FACES = (
    4000  # a part with more faces is skipped (meshing it for five more images is not worth it)
)
CIRCLE_POINTS = 48
THROUGH = (214, 39, 40)
BLIND = (31, 119, 180)
GROUP_MIN_HOLES = 3  # holes of one pattern drawn as a group (one tint, one legend line)
GROUP_TINTS = [
    (255, 214, 153),
    (173, 216, 230),
    (198, 239, 163),
    (240, 176, 208),
    (207, 190, 240),
    (255, 245, 157),
]
SEVERITY = {
    "high": (214, 39, 40),
    "medium": (255, 127, 14),
    "low": (240, 210, 40),
    "info": (31, 119, 180),
}

# image types of each set, in the order they are rendered (the basic set adds none)
STANDARD_TYPES = ("holes", "views", "weak")
FULL_ONLY_TYPES = ("features", "section", "walls", "cuts", "details", "below")
TYPES = {"standard": STANDARD_TYPES, "full": STANDARD_TYPES + FULL_ONLY_TYPES}
# image types of the whole assembly (robots and assemblies only): module with make_assembly()
STANDARD_ASSEMBLY_TYPES = ("contacts", "links", "kinematic")
FULL_ONLY_ASSEMBLY_TYPES = ("ranges", "opened")
ASSEMBLY_MODULES: dict[str, str] = {
    "contacts": "stepscribe.render.contact_view",
    "links": "stepscribe.render.link_view",
    "kinematic": "stepscribe.render.skeleton_view",
    "ranges": "stepscribe.render.range_view",
    "opened": "stepscribe.render.inside_view",
}


# ---------------------------------------------------------------- output groups (--include)
CUSTOM = "custom:"
# group: (part image types, assembly image types); the overview pictures are always drawn when
# pictures are on. "dimensions" is also the Dimensions section of each part file.
GROUPS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "dimensions": (("views",), ()),
    "holes": (("holes",), ()),
    "features": (("features",), ()),
    "details": (("details",), ()),
    "inside": (("below",), ("opened",)),
    "sections": (("section", "cuts"), ()),
    "thickness": (("walls",), ()),
    "weak": (("weak",), ()),
    "assembly": ((), STANDARD_ASSEMBLY_TYPES + ("ranges",)),
}
GROUP_NAMES = tuple(GROUPS)


def parse_groups(text: str) -> list[str]:
    """The groups in a comma list, in the canonical order without duplicates; "none" gives [].

    Raises ValueError, naming the valid groups, for a name that is not one.
    """
    names = [t.strip().lower() for t in text.split(",") if t.strip()]
    if names == ["none"]:
        return []
    for n in names:
        if n not in GROUPS:
            raise ValueError(f"unknown group '{n}'; the groups are: {', '.join(GROUP_NAMES)}")
    return [g for g in GROUP_NAMES if g in names]


def custom_set(groups: list[str]) -> str:
    """The image-set name for these groups: 'custom:holes+weak'."""
    return CUSTOM + "+".join(g for g in GROUP_NAMES if g in groups)


def groups_of(image_set: str) -> list[str]:
    return (
        [g for g in image_set[len(CUSTOM) :].split("+") if g]
        if image_set.startswith(CUSTOM)
        else []
    )


def is_extra_set(image_set: str) -> bool:
    """True when the set adds pictures beyond the basic views."""
    return image_set in ("standard", "full") or image_set.startswith(CUSTOM)


def wants_dimensions(image_set: str) -> bool:
    """The Dimensions text is written unless the chosen groups leave "dimensions" out."""
    return not image_set.startswith(CUSTOM) or "dimensions" in groups_of(image_set)


def wants_section_table(image_set: str) -> bool:
    """The Cross-sections table is written for the full set or when "sections" is chosen.

    It costs a few seconds for a part with many faces, so the quicker sets leave it out.
    """
    return image_set == "full" or (
        image_set.startswith(CUSTOM) and "sections" in groups_of(image_set)
    )


def types_for(image_set: str) -> tuple[str, ...]:
    if image_set.startswith(CUSTOM):
        chosen = {t for g in groups_of(image_set) for t in GROUPS[g][0]}
        return tuple(t for t in STANDARD_TYPES + FULL_ONLY_TYPES if t in chosen)
    return TYPES.get(image_set, ())


def assembly_types_for(image_set: str) -> tuple[str, ...]:
    if image_set.startswith(CUSTOM):
        chosen = {t for g in groups_of(image_set) for t in GROUPS[g][1]}
        return tuple(t for t in STANDARD_ASSEMBLY_TYPES + FULL_ONLY_ASSEMBLY_TYPES if t in chosen)
    if image_set == "full":
        return STANDARD_ASSEMBLY_TYPES + FULL_ONLY_ASSEMBLY_TYPES
    return STANDARD_ASSEMBLY_TYPES if image_set == "standard" else ()


class ImageSkipped(Exception):  # noqa: N818 - not an error: the picture is left out with a reason
    """Raised by an image type that cannot be drawn for a part, with the reason for the index."""


@dataclass
class ExtraResult:
    """What one run of the extra image types produced."""

    files: list[str] = field(default_factory=list)  # paths relative to the pack folder
    assembly_files: list[str] = field(default_factory=list)  # the ones of the whole assembly
    notes: list[str] = field(default_factory=list)  # one line per image type that was skipped


# ------------------------------------------------------------------ projection and label placement
def _unit(h: Hole) -> np.ndarray:
    v = np.array([h.axis.direction.x, h.axis.direction.y, h.axis.direction.z], float)
    return np.asarray(v / np.linalg.norm(v))


def _origin(h: Hole) -> np.ndarray:
    return np.array([h.axis.origin.x, h.axis.origin.y, h.axis.origin.z], float)


def hole_entry_circle(h: Hole, n: int = CIRCLE_POINTS) -> np.ndarray:
    """Points (part frame, mm) on the circle at the hole's entry: the widest of bore, counterbore
    and countersink, in the plane through the entry point perpendicular to the axis."""
    d = _unit(h)
    helper = np.array([1.0, 0, 0]) if abs(d[0]) < 0.9 else np.array([0, 1.0, 0])
    a = np.cross(d, helper)
    a /= np.linalg.norm(a)
    b = np.cross(d, a)
    radius = 0.5 * max(
        h.diameter_mm, h.counterbore_diameter_mm or 0.0, h.countersink_diameter_mm or 0.0
    )
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    circle: np.ndarray = _origin(h) + radius * (np.outer(np.cos(t), a) + np.outer(np.sin(t), b))
    return circle


def project_points(rendered: Rendered, item: SceneItem, pts: np.ndarray) -> np.ndarray:
    """Part-frame points -> pixel (x, y) in *rendered* (the item's own transform applied)."""
    world = pts @ item.matrix[:3, :3].T + item.matrix[:3, 3] + item.offset
    return np.asarray(rendered.project_many(world)[:, :2])


def hole_circle_pixels(rendered: Rendered, item: SceneItem, h: Hole) -> np.ndarray:
    """The projected entry circle of a hole, an (n, 2) polygon in pixels."""
    return project_points(rendered, item, hole_entry_circle(h))


def hole_anchor(rendered: Rendered, item: SceneItem, h: Hole) -> tuple[float, float, float]:
    """Pixel (x, y) and depth of the hole's entry centre: where its label is attached."""
    return rendered.project(item.to_world(_origin(h)))


def point_in_polygon(x: float, y: float, poly: np.ndarray) -> bool:
    """Even-odd test of a point against a polygon given as an (n, 2) array."""
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi, xj, yj = poly[i][0], poly[i][1], poly[j][0], poly[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


# ------------------------------------------------------------------ drawing helpers
def _item(part: Part, geom: PartGeom) -> SceneItem:
    return SceneItem(
        part.id, part.id, part.id, tessellate(geom), np.eye(4), part_color(part.id, part.color_rgb)
    )


def _size(max_side: int) -> tuple[int, int]:
    return max_side, round(max_side * 3 / 4)


def fit_side(image: Image.Image, max_side: int) -> Image.Image:
    """The image scaled down (never up) so that neither side exceeds *max_side* pixels."""
    if max(image.size) <= max_side:
        return image.convert("RGB")
    k = max_side / max(image.size)
    return image.convert("RGB").resize(
        (max(1, round(image.width * k)), max(1, round(image.height * k))), Image.Resampling.LANCZOS
    )


def _title(image: Image.Image, text: str) -> Image.Image:
    out = image.convert("RGB").copy()
    draw = ImageDraw.Draw(out)
    font = _font()
    w, h = text_size(draw, text, font)
    draw.rectangle([8, 8, 8 + w + 16, 8 + h + 12], fill=(255, 255, 255), outline=(0, 0, 0), width=2)
    draw_text(draw, (16, 14), text, font)
    return out


def swatch_legend(
    image: Image.Image, entries: list[tuple[tuple[int, int, int], str]]
) -> Image.Image:
    """A colour key in the lower left corner: one swatch and one line of text per entry."""
    out = image.convert("RGB").copy()
    draw = ImageDraw.Draw(out)
    font = _font()
    line_h = 28
    width = max(text_size(draw, t, font)[0] for _c, t in entries) + 56
    top = out.height - 16 - line_h * len(entries)
    draw.rectangle(
        [8, top - 6, 8 + width, out.height - 8], fill=(255, 255, 255), outline=(0, 0, 0), width=2
    )
    for i, (color, text) in enumerate(entries):
        y = top + i * line_h
        draw.rectangle([16, y + 2, 38, y + 22], fill=color, outline=(0, 0, 0), width=1)
        draw_text(draw, (46, y + 2), text, font)
    return out


def axis_camera(item: SceneItem, part: Part, up: str, front: str, aspect: float) -> CameraSpec:
    """Looking down the main hole axis (as the part's 'axis' image does), else the iso view."""
    from stepscribe.assembly.spatial import frame
    from stepscribe.render import dominant_hole_axis

    axis = dominant_hole_axis(part)
    if axis is None:
        return standard_camera("iso", [item], up, front, aspect)
    d = axis[1] / np.linalg.norm(axis[1])
    lo, hi = scene_bounds([item])
    u, _r, _f = frame(up, front)
    view_up = u - d * float(np.dot(u, d))
    if np.linalg.norm(view_up) < 1e-6:
        view_up = np.array([0.0, 1.0, 0.0]) - d * d[1]
    return fit_camera(
        0.5 * (lo + hi),
        -d,
        view_up / np.linalg.norm(view_up),
        (lo, hi),
        float(np.linalg.norm(hi - lo)) or 1.0,
        aspect,
    )


# ------------------------------------------------------------------ 1. hole map
def hole_map(
    part: Part,
    geom: PartGeom,
    up: str,
    front: str,
    max_side: int,
    notes: list[str] | None = None,
) -> Image.Image | None:
    """Looking down the main hole axis, every hole circled and labelled with ID and diameter.
    A hole that faces another way and is hidden from this view is left out and named in *notes*."""
    if not part.holes:
        return None
    w, h = _size(max_side)
    item = _item(part, geom)
    cam = axis_camera(item, part, up, front, w / h)
    rendered = render_scene([item], cam, (w, h))
    draw = ImageDraw.Draw(rendered.image)
    patterns = hole_pattern_of(part)
    by_id = {pat.id: pat for pat in part.hole_patterns}
    labels: list[Label] = []
    hidden: list[str] = []
    seen: list[tuple[Hole, float, float, np.ndarray]] = []
    view = cam.position - cam.focal
    view = view / np.linalg.norm(view)
    for hole in part.holes[:MAX_HOLE_LABELS]:
        x, y, depth = hole_anchor(rendered, item, hole)
        facing = abs(float(np.dot(_unit(hole), view))) > 0.99  # its entry is seen face on
        if not (facing or rendered.visible(x, y, depth)):
            hidden.append(hole.id)
            continue
        seen.append((hole, x, y, hole_circle_pixels(rendered, item, hole)))
    # the holes of one pattern are one group: one tint and one legend line instead of a label each
    members: dict[str, int] = {}
    for hole, *_rest in seen:
        if hole.id in patterns:
            members[patterns[hole.id]] = members.get(patterns[hole.id], 0) + 1
    grouped = [pid for pid, n in members.items() if n >= GROUP_MIN_HOLES]
    tints = {pid: GROUP_TINTS[i % len(GROUP_TINTS)] for i, pid in enumerate(sorted(grouped))}
    first: dict[str, Hole] = {}
    for hole, x, y, poly in seen:
        pid = patterns.get(hole.id)
        in_group = pid in tints
        if in_group:
            first.setdefault(str(pid), hole)
            draw.polygon([tuple(pt) for pt in poly], fill=tints[str(pid)])
        color = THROUGH if hole.is_through else BLIND
        draw.line([*map(tuple, poly), tuple(poly[0])], fill=color, width=4)
        if not in_group:
            labels.append(Label(hole_label(hole, pid), x, y))
    if hidden and notes is not None:
        shown = ", ".join(hidden[:10]) + (", ..." if len(hidden) > 10 else "")
        noun = "hole faces" if len(hidden) == 1 else "holes face"
        notes.append(
            f"hole map {part.id}: {len(hidden)} {noun} away from this view and not circled ({shown})"
        )
    image = draw_labels(rendered.image, labels)
    key = [(THROUGH, "through hole outline"), (BLIND, "blind hole outline")]
    key += [(tints[pid], pattern_summary(by_id[pid], first[pid])) for pid in sorted(tints)]
    image = swatch_legend(image, key)
    return _title(image, f"{part.id} hole map (dia in mm)")


def pattern_summary(pat: HolePattern, hole: Hole) -> str:
    """'P001  9x dia 6 thru, pitch 20': the one legend line of a group of holes."""
    depth = f"x {fmt(hole.depth_mm)} deep" if hole.depth_mm else "blind"
    text = (
        f"{pat.id}  {pat.count}x dia {fmt(pat.diameter_mm)} {'thru' if hole.is_through else depth}"
    )
    if pat.kind == "rectangular_grid" and pat.grid_rows and pat.grid_cols:
        text += f", {pat.grid_rows} x {pat.grid_cols} grid"
        if pat.col_pitch_mm and pat.row_pitch_mm:
            text += f", pitch {fmt(pat.col_pitch_mm)} x {fmt(pat.row_pitch_mm)}"
    elif pat.kind == "circular" and pat.pitch_circle_diameter_mm:
        text += f", on dia {fmt(pat.pitch_circle_diameter_mm)}"
    elif pat.pitch_mm:
        text += f", pitch {fmt(pat.pitch_mm)}"
    return text


# ------------------------------------------------------------------ driver
def write_index(
    folder: Path, report: Report, image_set: str, max_side: int, files: list[str], notes: list[str]
) -> None:
    """images/INDEX.md: each extra image, what it shows, the IDs on it and the text it pairs with.
    Only the images this module made are listed (the basic views have their own captions)."""
    lines = [
        "# Image index",
        "",
        f"Image set: {image_set}. Longest side at most {max_side} px. Labels on these images are "
        "IDs (PRT, H, P, W) and numbers only; no names from the file are drawn.",
        "",
        "| File | Shows | IDs on the image | Pairs with |",
        "|---|---|---|---|",
    ]
    for rel in files:
        cap = caption_for(rel, report)
        if cap is None:
            continue
        lines.append(
            f"| {rel.removeprefix('images/')} | {cap.what} | {', '.join(cap.ids)} | {cap.pairs} |"
        )
    if notes:
        lines += ["", "## Not drawn", ""] + [f"- {n}" for n in notes]
    (folder / "images" / "INDEX.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8", newline="\n"
    )


# the image types that live in a module of their own (the hole map is above); each module has make()
MODULES: dict[str, str] = {
    "views": "stepscribe.render.three_view",
    "weak": "stepscribe.render.weak_spot_view",
    "features": "stepscribe.render.feature_view",
    "section": "stepscribe.render.section_view",
    "walls": "stepscribe.render.wall_view",
    "cuts": "stepscribe.render.cuts_view",
    "details": "stepscribe.render.detail_view",
    "below": "stepscribe.render.inside_view",
}


def _make(
    kind: str,
    part: Part,
    geom: PartGeom,
    report: Report,
    up: str,
    front: str,
    side: int,
    notes: list[str],
) -> Image.Image | None:
    if kind == "holes":
        return hole_map(part, geom, up, front, side, notes)
    maker = importlib.import_module(MODULES[kind])
    result: Image.Image | None = maker.make(part, geom, report, up, front, side, notes)
    return result


def render_extra_images(
    analysis: Analysis,
    folder: Path,
    image_set: str,
    max_side: int,
    up: str,
    front: str,
    tracker: Tracker | None = None,
    plan: ImagePlan | None = None,
    failures: list[tuple[str, str]] | None = None,
) -> ExtraResult:
    """Write the extra images of *image_set* under ``images/parts`` and ``images/INDEX.md``.

    Each image type has as many planned slots as the plan says (the caps are applied there). A slot ends as
    a drawn image or as a skipped one, so the progress counter ends at the planned total. A part that
    gives nothing to draw is replaced by the next one, as before. A failing image is recorded in the index
    and in *failures* and the rest is still drawn."""
    from stepscribe.describe.budget import rank_parts
    from stepscribe.render import image_reason
    from stepscribe.render.plan import ASSEMBLY_TYPE_FILES, eligible_parts, plan_images

    result = ExtraResult()
    kinds = types_for(image_set)
    if not kinds and not assembly_types_for(image_set):
        return result
    report = analysis.report
    if plan is None:
        plan = plan_images(analysis, image_set)
    failed: list[tuple[str, str]] = failures if failures is not None else []
    for rel, why in failed:  # what the earlier images already could not do
        result.notes.append(f"{Path(rel).name}: not drawn ({why})")
    by_id = {ap.part.id: ap for ap in analysis.parts}
    out_dir = folder / "images" / "parts"
    out_dir.mkdir(parents=True, exist_ok=True)
    ranked = rank_parts([ap.part for ap in analysis.parts])
    t_last = time.time()

    def skip(rel: str, reason: str) -> None:
        if tracker is not None:
            tracker.image_skipped(Path(rel).name, reason)

    for kind in kinds:
        slots = plan.extra.get(kind, [])
        done = 0
        empty: list[str] = []
        pool = eligible_parts(kind, ranked, by_id, report)
        last_rank = len(ranked)  # how far down the ranking the loop looked
        order = {p.id: i for i, p in enumerate(ranked)}
        for part in pool:
            if done >= len(slots):
                last_rank = order[part.id]
                break
            ap = by_id[part.id]
            try:
                image = _make(kind, part, ap.geom, report, up, front, max_side, result.notes)
            except ImageSkipped as skip_reason:
                result.notes.append(f"{KINDS[kind]} {part.id}: not drawn, {skip_reason}")
                continue
            except Exception as exc:  # noqa: BLE001 - a picture must never stop the pack
                rel = f"images/parts/{part.id}_{kind}.png"
                result.notes.append(f"{KINDS[kind]} {part.id}: not drawn ({image_reason(exc)})")
                failed.append((rel, image_reason(exc)))
                continue
            if image is None:
                empty.append(part.id)
                continue
            rel = f"images/parts/{part.id}_{kind}.png"
            save_png(fit_side(image, max_side), str(folder / rel))
            part.images.append(rel)
            result.files.append(rel)
            done += 1
            if tracker is not None:
                now = time.time()
                tracker.image_done(Path(rel).name, now - t_last)
                t_last = now
        pool_ids = {p.id for p in pool}
        empty += [  # parts the image type has certainly nothing for, among those it looked at
            p.id
            for p in ranked
            if p.id not in pool_ids
            and len(by_id[p.id].geom.table.faces) <= MAX_FACES
            and order[p.id] < last_rank
        ]
        # slots that got no image: a cap, or no part had anything to show
        if len(pool) > len(slots) and done >= len(slots):
            result.notes.append(
                f"{KINDS[kind]}: only the {len(slots)} most important parts are drawn"
                if len(slots) < MAX_PARTS_PER_TYPE
                else f"{KINDS[kind]}: only the {MAX_PARTS_PER_TYPE} most important parts are drawn"
            )
        for rel in slots[done:]:
            skip(rel, "nothing to draw or the extra-image cap was reached")
        rest = [
            p for p in ranked if len(by_id[p.id].geom.table.faces) > MAX_FACES
        ]  # left out of the plan
        for p in rest:
            result.notes.append(f"{KINDS[kind]} {p.id}: not drawn, more than {MAX_FACES} faces")
        if empty:
            what = {
                "weak": "weak spots",
                "features": "features",
                "section": "holes, cut-outs or pockets",
            }.get(kind, "holes")
            shown = ", ".join(empty[:10]) + (", ..." if len(empty) > 10 else "")
            result.notes.append(
                f"{KINDS[kind]}: not drawn for {len(empty)} {'part' if len(empty) == 1 else 'parts'} without {what} ({shown})"
            )
    for kind in assembly_types_for(image_set):
        module = importlib.import_module(ASSEMBLY_MODULES[kind])
        planned = plan.assembly.get(kind)
        try:
            made: list[tuple[str, Image.Image]] = module.make_assembly(
                analysis, report, up, front, max_side
            )
        except ImageSkipped as skip_reason:
            result.notes.append(f"{KINDS[kind]}: not drawn, {skip_reason}")
            for rel in planned or []:
                skip(rel, str(skip_reason))
            continue
        except Exception as exc:  # noqa: BLE001 - a picture must never stop the pack
            result.notes.append(f"{KINDS[kind]}: not drawn ({image_reason(exc)})")
            for rel in planned or ASSEMBLY_TYPE_FILES[kind]:
                failed.append((rel, image_reason(exc)))
            for rel in planned or []:
                skip(rel, image_reason(exc))
            continue
        for rel, image in made:
            save_png(fit_side(image, max_side), str(folder / rel))
            result.files.append(rel)
            result.assembly_files.append(rel)
            if tracker is not None and planned is not None:
                now = time.time()
                tracker.image_done(Path(rel).name, now - t_last)
                t_last = now
        for rel in planned or []:
            if rel not in {r for r, _ in made}:
                skip(rel, "not made")
    write_index(folder, report, image_set, max_side, result.files, result.notes)
    return result
