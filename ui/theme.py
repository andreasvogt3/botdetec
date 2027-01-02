"""Design tokens, global CSS, Plotly styling, and HTML components for botdetec."""

from __future__ import annotations

import base64
import html
from collections.abc import Mapping, Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

import plotly.graph_objects as go
import streamlit as st

from core.constants import (
    BOT_TYPE_BENIGN,
    BOT_TYPE_CAMPAIGN,
    BOT_TYPE_CLICKBAIT,
    BOT_TYPE_CRYPTO_SPAM,
    BOT_TYPE_ENGAGEMENT,
    RISK_CRITICAL_THRESHOLD,
    RISK_WARNING_THRESHOLD,
)
from core.env import PROJECT_ROOT

LOGO_PATH = PROJECT_ROOT / "assets" / "logo.png"
LOGO_UI_PATH = PROJECT_ROOT / "assets" / "logo_ui.webp"
BANNER_PATH = PROJECT_ROOT / "assets" / "logo_banner.png"
BANNER_UI_PATH = PROJECT_ROOT / "assets" / "logo_banner_ui.webp"
FAVICON_PATH = PROJECT_ROOT / "assets" / "favicon.png"
STYLESHEET_PATH = Path(__file__).resolve().parent / "styles.css"

_IMAGE_MIME_TYPES: dict[str, str] = {
    ".webp": "image/webp",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".svg": "image/svg+xml",
}


@lru_cache(maxsize=8)
def get_logo_data_uri(path: Path | None = None) -> str:
    """Return a cached base64 image data URI, preferring compact WebP UI assets."""
    default_logo = LOGO_UI_PATH if LOGO_UI_PATH.exists() else LOGO_PATH
    target = Path(path) if path is not None else default_logo
    if not target.exists() or not target.is_file():
        return ""
    mime = _IMAGE_MIME_TYPES.get(target.suffix.lower(), "image/png")
    encoded = base64.b64encode(target.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def get_banner_data_uri(path: Path | None = None) -> str:
    """Return a cached base64 data URI for the 16:9 world-map hero banner."""
    default_banner = BANNER_UI_PATH if BANNER_UI_PATH.exists() else BANNER_PATH
    target = Path(path) if path is not None else default_banner
    return get_logo_data_uri(target)


@lru_cache(maxsize=1)
def _load_global_css() -> str:
    """Read and cache the dashboard stylesheet from ``ui/styles.css``."""
    return STYLESHEET_PATH.read_text(encoding="utf-8")


PALETTE: dict[str, str] = {
    "bg": "#090E1A",
    "surface": "#111827",
    "surface_alt": "#162033",
    "surface_hover": "#1B2740",
    "border": "rgba(148, 163, 184, 0.13)",
    "border_strong": "rgba(148, 163, 184, 0.26)",
    "text": "#E2E8F0",
    "text_muted": "#94A3B8",
    "primary": "#3B82F6",
    "cyan": "#38BDF8",
    "violet": "#A78BFA",
    "critical": "#EF4444",   # >= 70: Hohes Risiko / Bots
    "warning": "#F59E0B",    # 40-69: Mittleres Risiko
    "safe": "#14B8A6",       # < 40: Gedämpftes Smaragdgrün / Petrol
    "gold": "#FACC15",
}

PLATFORM_COLORS: dict[str, str] = {
    "youtube": "#38BDF8",
    "x": "#A78BFA",
    "reddit": "#F472B6",
}

BOT_TYPE_COLORS: dict[str, str] = {
    BOT_TYPE_CRYPTO_SPAM: "#EF4444",
    BOT_TYPE_CAMPAIGN: "#F59E0B",
    BOT_TYPE_CLICKBAIT: "#FB923C",
    BOT_TYPE_ENGAGEMENT: "#A78BFA",
    BOT_TYPE_BENIGN: "#14B8A6",
}

EDGE_TYPE_STYLE: dict[str, tuple[str, str, str]] = {
    "shared_text_cluster": ("#EF4444", "Text-Cluster (DBSCAN)", "solid"),
    "narrative_cluster": ("#C084FC", "Narrativ-Cluster (LLM)", "longdash"),
    "cross_target_coactivity": ("#10B981", "Zielübergreifende Ko-Aktivität", "dashdot"),
    "cross_target_duplicate": ("#F97316", "Zielübergreifendes Copy-Paste", "solid"),
    "sync_burst": ("#F59E0B", "Sync-Burst (<= 60s)", "dot"),
    "youtube_reply_chain": ("#38BDF8", "YouTube-Antwortkette", "dash"),
    "reddit_reply_chain": ("#F472B6", "Reddit-Antwortkette", "dash"),
}

PLOTLY_CONFIG: dict[str, Any] = {
    "displayModeBar": "hover",
    "displaylogo": False,
    "modeBarButtonsToRemove": ["lasso2d", "select2d", "autoScale2d"],
}


def risk_color(score: float) -> str:
    """Return consistent risk color: Red >= 70, Orange 40-69, muted Petrol < 40."""
    val = float(score or 0.0)
    if val >= RISK_CRITICAL_THRESHOLD:
        return PALETTE["critical"]
    if val >= RISK_WARNING_THRESHOLD:
        return PALETTE["warning"]
    return PALETTE["safe"]


def style_risk_cell(val: Any) -> str:
    """Pandas Styler callback coloring risk metrics (Bot-Score / Bot-Rate %) consistently."""
    try:
        num = float(val)
    except (TypeError, ValueError):
        return ""
    if num >= RISK_CRITICAL_THRESHOLD:
        return "background-color: rgba(239, 68, 68, 0.20); color: #FCA5A5; font-weight: 700;"
    if num >= RISK_WARNING_THRESHOLD:
        return "background-color: rgba(245, 158, 11, 0.18); color: #FCD34D; font-weight: 600;"
    return "background-color: rgba(20, 184, 166, 0.14); color: #5EEAD4; font-weight: 500;"


def render_html(markup: str) -> None:
    """Render raw HTML via Streamlit without CommonMark indented-code-block artifacts."""
    compact = "\n".join(line.lstrip() for line in markup.splitlines() if line.strip())
    st.markdown(compact, unsafe_allow_html=True)


def inject_global_css() -> None:
    """Inject refined OSINT / Threat-Intelligence CSS styling."""
    render_html(f"<style>\n{_load_global_css()}\n</style>")


def apply_plotly_theme(fig: go.Figure, *, height: int = 340, title: str | None = None) -> go.Figure:
    """Apply unified dark-slate styling and clean hover tooltips across all Plotly charts."""
    layout_kwargs: dict[str, Any] = {
        "paper_bgcolor": "rgba(0,0,0,0)",
        "plot_bgcolor": "rgba(0,0,0,0)",
        "font": {"family": "Inter, sans-serif", "color": "#CBD5E1", "size": 12},
        "height": height,
        "margin": {"t": 44 if title else 22, "b": 24, "l": 12, "r": 12},
        "hoverlabel": {
            "bgcolor": "#0F172A",
            "bordercolor": "rgba(148, 163, 184, 0.30)",
            "font": {"family": "Inter, sans-serif", "size": 12, "color": "#F8FAFC"},
        },
        "xaxis": {
            "gridcolor": "rgba(148, 163, 184, 0.08)",
            "zerolinecolor": "rgba(148, 163, 184, 0.14)",
        },
        "yaxis": {
            "gridcolor": "rgba(148, 163, 184, 0.10)",
            "zerolinecolor": "rgba(148, 163, 184, 0.14)",
        },
    }
    if title:
        layout_kwargs["title"] = {
            "text": title,
            "font": {"size": 14, "color": "#F8FAFC"},
            "x": 0.0,
        }
    fig.update_layout(**layout_kwargs)
    return fig


def render_severity_pill(score: float, label_override: str | None = None) -> str:
    """Return HTML span for a color-coded severity pill (>=70 Red, 40-69 Orange, <40 Petrol)."""
    if score >= RISK_CRITICAL_THRESHOLD:
        cls, level = "bd-sev-crit", "KRITISCH"
    elif score >= RISK_WARNING_THRESHOLD:
        cls, level = "bd-sev-warn", "AUFFÄLLIG"
    else:
        cls, level = "bd-sev-safe", "UNAUFFÄLLIG"
    text = html.escape(label_override) if label_override else f"{level} {score:.1f}"
    return f'<span class="bd-sev {cls}">{text}</span>'


def render_platform_tag(platform: str) -> str:
    """Return compact platform tag pill (YT / X / RD)."""
    if platform == "youtube":
        return '<span class="bd-plat bd-plat-yt">YT</span>'
    if platform == "reddit":
        return '<span class="bd-plat bd-plat-rd">RD</span>'
    return '<span class="bd-plat bd-plat-x">X</span>'


def render_header_bar(
    title: str,
    subtitle: str,
    context_pills: Sequence[str] = (),
    show_logo: bool = True,
) -> None:
    """Render the top workspace context header bar with optional emblem."""
    pills_html = "".join(
        f'<span class="bd-context-pill">{html.escape(p)}</span>' for p in context_pills if p
    )
    logo_uri = get_logo_data_uri() if show_logo else ""
    logo_html = (
        f'<img src="{logo_uri}" class="bd-header-logo" alt="Bot Detector Logo" />'
        if logo_uri
        else ""
    )
    render_html(
        f"""
        <div class="bd-header">
            <div class="bd-header-lead">
                {logo_html}
                <div>
                    <div class="bd-header-title">{html.escape(title)}</div>
                    <div class="bd-header-sub">{html.escape(subtitle)}</div>
                </div>
            </div>
            <div class="bd-pill-row">{pills_html}</div>
        </div>
        """
    )


def render_section_header(
    title: str,
    subtitle: str = "",
    badge: str = "",
) -> None:
    """Render a crisp, unified section header with optional subtitle and right-aligned badge."""
    sub_html = f'<div class="bd-sec-sub">{html.escape(subtitle)}</div>' if subtitle else ""
    badge_html = f'<span class="bd-sec-badge">{html.escape(badge)}</span>' if badge else ""
    render_html(
        f"""
        <div class="bd-sec-head">
            <div>
                <div class="bd-sec-title">{html.escape(title)}</div>
                {sub_html}
            </div>
            {badge_html}
        </div>
        """
    )


def render_kpi_cards(items: Sequence[Mapping[str, str]], *, columns: int = 4) -> None:
    """Render a sleek 3- or 4-column responsive KPI card strip with ⓘ tooltip explanations.

    Each item expects keys: ``label``, ``value``, ``sub``, and optional ``accent`` and ``hint``.
    """
    cards: list[str] = []
    for item in items:
        accent = item.get("accent", PALETTE["primary"])
        hint = str(item.get("hint") or "").strip()
        info_badge = (
            f'<span class="bd-kpi-info" title="{html.escape(hint)}">ⓘ</span>'
            if hint
            else ""
        )
        card_title = f' title="{html.escape(hint)}"' if hint else ""
        cards.append(
            f'<div class="bd-kpi-card" style="--accent: {accent};"{card_title}>'
            f'<div class="bd-kpi-label-row">'
            f'<span class="bd-kpi-label">{html.escape(item.get("label", ""))}</span>{info_badge}'
            f"</div>"
            f'<div class="bd-kpi-value" title="{html.escape(item.get("value", ""))}">{html.escape(item.get("value", "-"))}</div>'
            f'<div class="bd-kpi-sub" title="{html.escape(item.get("sub", ""))}">{html.escape(item.get("sub", ""))}</div>'
            f"</div>"
        )
    grid_cls = "bd-kpi-grid bd-kpi-grid-3" if columns == 3 else "bd-kpi-grid"
    render_html(f'<div class="{grid_cls}">{"".join(cards)}</div>')


def render_evidence_card(
    *,
    author: str,
    platform: str,
    score: float,
    bot_type: str,
    source: str,
    published_at: str,
    likes: int,
    text: str,
    reasons_chips: Sequence[str],
    url: str | None = None,
    country_label: str | None = None,
) -> None:
    """Render a Threat-Intel Evidence Card for a suspicious comment or post."""
    rail = risk_color(score)
    link_html = (
        f'<a class="bd-ev-link" href="{html.escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">Quelle öffnen ↗</a>'
        if url
        else ""
    )
    geo_html = (
        f'<span class="bd-geo-badge">{html.escape(country_label)}</span>'
        if country_label and country_label != "Unbekannt"
        else ""
    )
    chips_html = "".join(
        f'<span class="bd-chip">{html.escape(chip)}</span>' for chip in reasons_chips if chip
    )
    render_html(
        f"""
        <div class="bd-evidence" style="--rail: {rail};">
            <div class="bd-ev-head">
                <div class="bd-ev-author">
                    {render_platform_tag(platform)}
                    <span class="mono">{html.escape(author)}</span>
                    {render_severity_pill(score)}
                    {geo_html}
                    <span class="bd-ev-meta">{html.escape(bot_type)}</span>
                </div>
                <div class="bd-ev-meta">
                    {html.escape(published_at)} · Likes: {likes} {('· ' + link_html) if link_html else ''}
                </div>
            </div>
            <div class="bd-ev-meta" style="margin-bottom: 0.35rem;">Quelle: {html.escape(source)}</div>
            <div class="bd-ev-quote">{html.escape(text)}</div>
            <div class="bd-chip-row">{chips_html}</div>
        </div>
        """
    )


def render_empty_state(
    title: str,
    subtitle: str,
    *,
    show_logo: bool = False,
    show_banner: bool = False,
) -> None:
    """Render a clean centered empty-state card (optionally with hero banner or circular emblem)."""
    banner_uri = get_banner_data_uri() if show_banner else ""
    if banner_uri:
        visual_html = (
            f'<img src="{banner_uri}" class="bd-empty-banner" '
            f'alt="Bot Detector — Detect • Analyze • OSINT" />'
        )
    else:
        logo_uri = get_logo_data_uri() if (show_logo or show_banner) else ""
        visual_html = (
            f'<img src="{logo_uri}" alt="Bot Detector Logo" style="width:84px; height:84px; border-radius:50%; margin-bottom:0.85rem; filter:drop-shadow(0 4px 16px rgba(56,189,248,0.25));" />'
            if logo_uri
            else ""
        )
    render_html(
        f"""
        <div class="bd-empty">
            {visual_html}
            <div class="bd-empty-title">{html.escape(title)}</div>
            <div class="bd-empty-sub">{html.escape(subtitle)}</div>
        </div>
        """
    )


def segmented_selector(
    label: str,
    options: Sequence[str],
    *,
    key: str,
    default: str | None = None,
    format_func: Any = None,
) -> str:
    """Render a sleek segmented control (Streamlit >= 1.40) with horizontal radio fallback."""
    opts = list(options)
    chosen_default = default if default in opts else opts[0]
    if key in st.session_state and st.session_state[key] not in opts:
        st.session_state.pop(key, None)

    seg_fn = getattr(st, "segmented_control", None)
    if callable(seg_fn):
        kwargs: dict[str, Any] = {
            "options": opts,
            "selection_mode": "single",
            "label_visibility": "collapsed",
            "key": key,
        }
        if key not in st.session_state:
            kwargs["default"] = chosen_default
        if format_func is not None:
            kwargs["format_func"] = format_func
        selected = seg_fn(label, **kwargs)
        return str(selected) if selected in opts else chosen_default

    idx = opts.index(st.session_state[key]) if key in st.session_state else opts.index(chosen_default)
    radio_kwargs: dict[str, Any] = {
        "options": opts,
        "index": idx,
        "horizontal": True,
        "label_visibility": "collapsed",
        "key": key,
    }
    if format_func is not None:
        radio_kwargs["format_func"] = format_func
    return str(st.radio(label, **radio_kwargs))


def render_footer_disclaimer(text: str) -> None:
    """Render a single calm methodology/disclaimer footer line at the bottom of a workspace."""
    render_html(f'<div class="bd-footer-note">{html.escape(text)}</div>')
