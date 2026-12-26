"""Workspace 2: Coordinated Campaigns & Cross-Platform Benchmark."""

from __future__ import annotations

from core.constants import METHODOLOGY_DISCLAIMER
from ui.sidebar import DashboardData, ScopedData
from ui.theme import render_footer_disclaimer, render_header_bar, segmented_selector

from .campaigns import render_campaigns_workspace
from .compare import render_compare_workspace

_MODE_CAMPAIGNS = "Koordinierte Kampagnen"
_MODE_BENCHMARK = "Quellen-Benchmark"


def render_networks_workspace(data: DashboardData, scoped: ScopedData) -> None:
    """Render Workspace 2: unified Campaigns Network Graph and Source Benchmark."""
    render_header_bar(
        title="Netzwerke & Vergleich",
        subtitle=(
            "Koordinierte Bot-Cluster, Narrativ-Netzwerke und direkter Quellen-Benchmark "
            "über Kanäle, Subreddits und Plattformen."
        ),
        context_pills=[
            *scoped.active_pills,
            f"{len(scoped.campaigns)} Kampagnen",
        ],
        show_logo=False,
    )

    submode = segmented_selector(
        "Ansicht",
        options=[_MODE_CAMPAIGNS, _MODE_BENCHMARK],
        default=_MODE_CAMPAIGNS,
        key="networks_submode",
    )

    if submode == _MODE_CAMPAIGNS:
        render_campaigns_workspace(data, scoped, embedded=True)
    else:
        render_compare_workspace(data, scoped, embedded=True)

    render_footer_disclaimer(METHODOLOGY_DISCLAIMER)
