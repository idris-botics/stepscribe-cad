# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Two instances of one part with the same transform: a part inserted twice at one place.

Nothing is removed and no total changes; the report says so, because the mass of both is counted.
"""

from __future__ import annotations

from collections import defaultdict

from stepscribe import config
from stepscribe.ids import id_key
from stepscribe.models.schema import Instance, Report

ROTATION_TOL = 1e-6


def _same_place(a: Instance, b: Instance) -> bool:
    if (
        abs(a.position.x - b.position.x) > config.LINEAR_TOL
        or abs(a.position.y - b.position.y) > config.LINEAR_TOL
        or abs(a.position.z - b.position.z) > config.LINEAR_TOL
    ):
        return False
    return all(
        abs(x - y) <= ROTATION_TOL
        for ra, rb in zip(a.rotation_matrix, b.rotation_matrix, strict=True)
        for x, y in zip(ra, rb, strict=True)
    )


def _groups(items: list[Instance]) -> list[list[Instance]]:
    """Sets of two or more instances (of one part) at one place; a sweep along x, not every pair."""
    ordered = sorted(items, key=lambda i: (i.position.x, id_key(i.id)))
    parent = list(range(len(ordered)))

    def find(k: int) -> int:
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    for i, a in enumerate(ordered):
        for j in range(i + 1, len(ordered)):
            b = ordered[j]
            if b.position.x - a.position.x > config.LINEAR_TOL:
                break
            if _same_place(a, b):
                parent[find(j)] = find(i)
    sets: dict[int, list[Instance]] = defaultdict(list)
    for k, inst in enumerate(ordered):
        sets[find(k)].append(inst)
    return [sorted(s, key=lambda i: id_key(i.id)) for s in sets.values() if len(s) > 1]


def duplicate_placement_warnings(report: Report) -> list[str]:
    """One line for each set of instances of one part that share a transform; sorted by the first instance ID."""
    if report.assembly is None:
        return []
    names = {p.id: p.name for p in report.parts}
    by_part: dict[str, list[Instance]] = defaultdict(list)
    for inst in report.assembly.instances:
        by_part[inst.part_id].append(inst)
    found: list[list[Instance]] = []
    for items in by_part.values():
        found.extend(_groups(items))
    found.sort(key=lambda g: id_key(g[0].id))
    out = []
    for group in found:
        part_id = group[0].part_id
        ids = ", ".join(i.id for i in group)
        out.append(
            f"{len(group)} instances of {names.get(part_id, part_id)} ({part_id}), {ids}, are at the "
            "same place; if this is a duplicate, the mass is counted twice."
        )
    return out
