# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Moved to :mod:`stepscribe.geometry.tessellate` (the analysis must not import the renderer); kept for old imports."""

from stepscribe.geometry.tessellate import *  # noqa: F401,F403
from stepscribe.geometry.tessellate import Mesh, tessellate  # noqa: F401

__all__ = ["Mesh", "tessellate"]
