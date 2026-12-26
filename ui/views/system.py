"""Workspace 4: System, Watchlist, ML Calibration & Methodology."""

from __future__ import annotations

import streamlit as st

from ui.sidebar import DashboardData
from ui.theme import render_header_bar

from .help import render_help_workspace
from .sources import render_sources_workspace


def render_system_workspace(data: DashboardData) -> None:
    """Render Workspace 4: unified Scans/Watchlist operations and Methodology documentation."""
    active_wl_count = sum(1 for w in data.watchlist_items if w.get("is_active"))
    render_header_bar(
        title="System & Methodik",
        subtitle=(
            "Live-Scans, automatische Watchlist, ML-Kalibrierung sowie transparente "
            "Dokumentation von Bot-Score und OSINT-Methodik."
        ),
        context_pills=[
            f"Watchlist: {len(data.watchlist_items)} ({active_wl_count} aktiv)",
            f"Neon: {len(data.accounts)} Acc / {len(data.posts)} Posts",
        ],
        show_logo=False,
    )

    tab_scans, tab_help = st.tabs(["Scans & Watchlist", "Hilfe & Methodik"])
    with tab_scans:
        render_sources_workspace(data, embedded=True)
    with tab_help:
        render_help_workspace(data, embedded=True)
