# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Sort keys for IDs such as ``PRT007`` or ``F0012``: by the number, so order survives past 999 items.

The ID format itself (``PRT{i:03d}``) is not changed; only the sort of a list of IDs reads the number.
"""

from __future__ import annotations

import re

_ID = re.compile(r"^(\D*)(\d+)")


def id_key(text: str) -> tuple[str, int, str]:
    """``("PRT", 7, "PRT007")`` for ``"PRT007"``. A text with no digits sorts as ``(text, -1, text)``.

    The whole text is the last element, so two IDs with the same prefix and number still sort the same way
    every time.
    """
    m = _ID.match(text)
    if m is None:
        return (text, -1, text)
    return (m.group(1), int(m.group(2)), text)
