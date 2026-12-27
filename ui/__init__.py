"""UI design system, geo utilities, comparison engine, and HTML/SVG components for botdetec.

Uses PEP 562 lazy exports so lightweight submodules (e.g. ``ui.visuals``) can be
imported without eagerly loading ``pandas``, ``plotly``, or ``streamlit``.
"""

from __future__ import annotations

import importlib
from typing import Any

_EXPORTS: dict[str, tuple[str, str]] = {
    "BANNER_PATH": (".theme", "BANNER_PATH"),
    "BOT_TYPE_COLORS": (".theme", "BOT_TYPE_COLORS"),
    "EDGE_TYPE_STYLE": (".theme", "EDGE_TYPE_STYLE"),
    "FAVICON_PATH": (".theme", "FAVICON_PATH"),
    "ISO2_TO_COUNTRY": (".geo", "ISO2_TO_COUNTRY"),
    "LOGO_PATH": (".theme", "LOGO_PATH"),
    "PALETTE": (".theme", "PALETTE"),
    "PLATFORM_COLORS": (".theme", "PLATFORM_COLORS"),
    "PLOTLY_CONFIG": (".theme", "PLOTLY_CONFIG"),
    "apply_plotly_theme": (".theme", "apply_plotly_theme"),
    "build_comparison_activity_figure": (".comparison", "build_comparison_activity_figure"),
    "build_comparison_bot_type_mix_figure": (".comparison", "build_comparison_bot_type_mix_figure"),
    "build_comparison_country_figure": (".comparison", "build_comparison_country_figure"),
    "build_comparison_distribution_figure": (".comparison", "build_comparison_distribution_figure"),
    "build_comparison_entities": (".comparison", "build_comparison_entities"),
    "build_comparison_score_rate_figure": (".comparison", "build_comparison_score_rate_figure"),
    "build_comparison_summary_df": (".comparison", "build_comparison_summary_df"),
    "build_conflict_card_html": (".visuals", "build_conflict_card_html"),
    "build_country_stats_dataframe": (".geo", "build_country_stats_dataframe"),
    "build_mini_arc_gauge_svg": (".visuals", "build_mini_arc_gauge_svg"),
    "build_narrative_pulse_cards_html": (".visuals", "build_narrative_pulse_cards_html"),
    "build_platform_split_bar_html": (".visuals", "build_platform_split_bar_html"),
    "build_radial_gauge_svg": (".visuals", "build_radial_gauge_svg"),
    "build_sparkline_svg": (".visuals", "build_sparkline_svg"),
    "build_theater_hero_banner_html": (".visuals", "build_theater_hero_banner_html"),
    "build_world_map_figure": (".geo", "build_world_map_figure"),
    "extract_account_country": (".geo", "extract_account_country"),
    "get_banner_data_uri": (".theme", "get_banner_data_uri"),
    "get_logo_data_uri": (".theme", "get_logo_data_uri"),
    "inject_global_css": (".theme", "inject_global_css"),
    "normalize_country_code": (".geo", "normalize_country_code"),
    "render_empty_state": (".theme", "render_empty_state"),
    "render_evidence_card": (".theme", "render_evidence_card"),
    "render_header_bar": (".theme", "render_header_bar"),
    "render_html": (".theme", "render_html"),
    "render_kpi_cards": (".theme", "render_kpi_cards"),
    "render_platform_tag": (".theme", "render_platform_tag"),
    "render_section_header": (".theme", "render_section_header"),
    "render_severity_pill": (".theme", "render_severity_pill"),
    "risk_color": (".theme", "risk_color"),
    "style_risk_cell": (".theme", "style_risk_cell"),
}

__all__ = list(_EXPORTS.keys())


def __getattr__(name: str) -> Any:
    if name in _EXPORTS:
        module_name, attr_name = _EXPORTS[name]
        module = importlib.import_module(module_name, __name__)
        return getattr(module, attr_name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
