# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Does a STEP file hold text that is not valid UTF-8?

ISO 10303-21 files are plain ASCII: a letter outside ASCII is written as an escape code (``\\X2\\00DC\\X0\\``
or ``\\X\\DC``). Some exporters write the raw bytes of a local code page instead. Those bytes are not
valid UTF-8, and the reader then shows a wrong letter (and can swallow the one after it). The file is only
checked and a warning is given; no name is repaired or rewritten.
"""

from __future__ import annotations

import codecs
from pathlib import Path

CHUNK = 1 << 20

NON_UTF8_WARNING = (
    "This STEP file contains text with non-ASCII bytes that are not valid UTF-8 (the standard stores such "
    "characters as escape codes). Some part names may therefore be wrong or have lost letters in this "
    "result, for example one letter replaced by a different one and the next one dropped. Check the names "
    "against your CAD program."
)


def has_non_utf8_text(path: str | Path) -> bool:
    """True when the file's bytes are not valid UTF-8 (plain ASCII and UTF-8 text are both fine)."""
    decoder = codecs.getincrementaldecoder("utf-8")()
    try:
        with open(path, "rb") as fh:
            while chunk := fh.read(CHUNK):
                decoder.decode(chunk)
        decoder.decode(b"", final=True)
    except UnicodeDecodeError:
        return True
    except OSError:
        return False  # an unreadable file is reported by the reader, not here
    return False


def non_utf8_warning(path: str | Path) -> str | None:
    """The warning for a file with non-UTF-8 text, else None."""
    return NON_UTF8_WARNING if has_non_utf8_text(path) else None
