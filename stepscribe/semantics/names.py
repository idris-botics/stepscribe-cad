# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Which part names may be read for word hints (a bearing, a motor, a material).

A file with several unnamed solids gets part names made by the tool: ``<file name>_body<n>``. The
words in such a name come from the file name, not from the designer's naming of the part, so they
say nothing about it (F023: every solid of ``shaft_bearing.step`` was called a bearing).
"""

from __future__ import annotations

import re
from pathlib import Path

from stepscribe.text_safety import clean_name


def hint_name(name: str, source_file: str) -> str:
    """*name*, or "" when it is ``<file name>_body<n>``, a name the tool made from the file name."""
    stem = Path(source_file).stem
    for prefix in {stem, clean_name(stem)}:
        if prefix and re.fullmatch(re.escape(prefix) + r"_body\d+", name):
            return ""
    return name
