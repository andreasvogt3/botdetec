"""Workspace view renderers for the executive tabs of the botdetec dashboard."""

from __future__ import annotations

from .campaigns import render_campaigns_workspace
from .compare import render_compare_workspace
from .help import (
    maybe_open_welcome_dialog,
    render_help_workspace,
    render_welcome_dialog,
)
from .investigation import render_investigation_workspace
from .overview import render_overview_workspace
from .sources import render_sources_workspace

__all__ = [
    "maybe_open_welcome_dialog",
    "render_campaigns_workspace",
    "render_compare_workspace",
    "render_help_workspace",
    "render_investigation_workspace",
    "render_overview_workspace",
    "render_sources_workspace",
    "render_welcome_dialog",
]
