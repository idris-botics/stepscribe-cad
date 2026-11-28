# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Which part of one version is which part of the other (internal).

The order of the lists never changes the answer: every step sorts its candidates by name, signature and part ID
before pairing, so permuting either list gives the same set of pairs.

1. equal signature and equal name: ``same``;
2. equal signature, another name: ``renamed``;
3. equal name, the nearest by ``shape_distance``: ``changed``;
4. what is left: ``removed`` (only in A) or ``added`` (only in B).

Parts that are identical (same name, same signature) are interchangeable; they are paired by part ID.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from stepscribe.compare.signature import PartShape, part_signature, shape_distance, shape_numbers
from stepscribe.models.schema import Part, Report

Kind = Literal["same", "renamed", "changed", "added", "removed"]


@dataclass(frozen=True)
class Match:
    kind: Kind
    a: Part | None  # the part in version A (None for "added")
    b: Part | None  # the part in version B (None for "removed")
    reason: str
    distance: float | None = (
        None  # for "changed": how far apart the numbers are (orders candidates only)
    )

    @property
    def name(self) -> str:
        part = self.b if self.b is not None else self.a
        return part.name if part is not None else ""


def _order(m: Match) -> tuple[str, str, str, str]:
    return (m.name, m.kind, m.a.id if m.a else "", m.b.id if m.b else "")


def match_reports(a: Report, b: Report) -> list[Match]:
    return match_parts(a.parts, b.parts)


def match_parts(a: Sequence[Part], b: Sequence[Part]) -> list[Match]:
    """Pair the parts of A with the parts of B; every part appears in exactly one :class:`Match`."""
    sig = {id(p): part_signature(p) for p in (*a, *b)}
    free_a = list(a)
    free_b = list(b)
    out: list[Match] = []

    free_a, free_b = _pair_equal(
        free_a, free_b, lambda p: (p.name, sig[id(p)]), "same", "equal signature and name", out
    )
    free_a, free_b = _pair_equal(
        free_a, free_b, lambda p: (sig[id(p)],), "renamed", "equal signature, another name", out
    )

    shapes: dict[int, PartShape] = {id(p): shape_numbers(p) for p in (*free_a, *free_b)}
    near = sorted(
        (shape_distance(shapes[id(x)], shapes[id(y)]), x.name, x.id, y.id, i, j)
        for i, x in enumerate(free_a)
        for j, y in enumerate(free_b)
        if x.name == y.name
    )
    taken_a: set[int] = set()
    taken_b: set[int] = set()
    for dist, _name, _ia, _ib, i, j in near:
        if i in taken_a or j in taken_b:
            continue
        taken_a.add(i)
        taken_b.add(j)
        out.append(
            Match(
                "changed", free_a[i], free_b[j], "equal name, the nearest numbers", round(dist, 6)
            )
        )
    out.extend(
        Match("removed", x, None, "only in A") for i, x in enumerate(free_a) if i not in taken_a
    )
    out.extend(
        Match("added", None, y, "only in B") for j, y in enumerate(free_b) if j not in taken_b
    )
    return sorted(out, key=_order)


def _pair_equal(
    free_a: list[Part],
    free_b: list[Part],
    key: Callable[[Part], tuple[str, ...]],
    kind: Kind,
    reason: str,
    out: list[Match],
) -> tuple[list[Part], list[Part]]:
    """Pair parts whose *key* is equal, in order of name and ID; returns what is left of each side."""
    by_a: dict[tuple[str, ...], list[Part]] = defaultdict(list)
    by_b: dict[tuple[str, ...], list[Part]] = defaultdict(list)
    for p in free_a:
        by_a[key(p)].append(p)
    for p in free_b:
        by_b[key(p)].append(p)
    left_a: list[Part] = []
    left_b: list[Part] = []
    for k in sorted(by_a.keys() | by_b.keys()):
        la = sorted(by_a.get(k, []), key=lambda p: (p.name, p.id))
        lb = sorted(by_b.get(k, []), key=lambda p: (p.name, p.id))
        n = min(len(la), len(lb))
        out.extend(Match(kind, x, y, reason) for x, y in zip(la[:n], lb[:n], strict=True))
        left_a.extend(la[n:])
        left_b.extend(lb[n:])
    return left_a, left_b
