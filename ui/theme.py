"""Design tokens, global CSS, Plotly styling, and HTML components for botdetec."""

from __future__ import annotations

import base64
import html
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

import plotly.graph_objects as go
import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOGO_PATH = PROJECT_ROOT / "assets" / "logo.png"
FAVICON_PATH = PROJECT_ROOT / "assets" / "favicon.png"


@lru_cache(maxsize=4)
def get_logo_data_uri(path: Optional[Path] = None) -> str:
    """Return a cached base64 PNG data URI for embedding the emblem crisply in HTML."""
    target = Path(path) if path is not None else LOGO_PATH
    if not target.exists() or not target.is_file():
        return ""
    encoded = base64.b64encode(target.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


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
    "Krypto/Phishing-Spam": "#EF4444",
    "Koordinierte Kampagne / Astroturfing": "#F59E0B",
    "Klick-Bait/Malware": "#FB923C",
    "Engagement-Farming": "#A78BFA",
    "Unauffällig": "#14B8A6",
}

EDGE_TYPE_STYLE: dict[str, tuple[str, str, str]] = {
    "shared_text_cluster": ("#EF4444", "Text-Cluster (DBSCAN)", "solid"),
    "narrative_cluster": ("#C084FC", "Narrativ-Cluster (LLM)", "longdash"),
    "cross_target_coactivity": ("#10B981", "Zielübergreifende Ko-Aktivität", "dashdot"),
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
    if val >= 70.0:
        return PALETTE["critical"]
    if val >= 40.0:
        return PALETTE["warning"]
    return PALETTE["safe"]


def style_risk_cell(val: Any) -> str:
    """Pandas Styler callback coloring risk metrics (Bot-Score / Bot-Rate %) consistently."""
    try:
        num = float(val)
    except (TypeError, ValueError):
        return ""
    if num >= 70.0:
        return "background-color: rgba(239, 68, 68, 0.20); color: #FCA5A5; font-weight: 700;"
    if num >= 40.0:
        return "background-color: rgba(245, 158, 11, 0.18); color: #FCD34D; font-weight: 600;"
    return "background-color: rgba(20, 184, 166, 0.14); color: #5EEAD4; font-weight: 500;"


def render_html(markup: str) -> None:
    """Render raw HTML via Streamlit without CommonMark indented-code-block artifacts."""
    compact = "\n".join(line.lstrip() for line in markup.splitlines() if line.strip())
    st.markdown(compact, unsafe_allow_html=True)


def inject_global_css() -> None:
    """Inject refined OSINT / Threat-Intelligence CSS styling."""
    render_html(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap');

        html, body, [class*="css"] {
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
            -webkit-font-smoothing: antialiased;
        }

        code, pre, .mono {
            font-family: 'JetBrains Mono', ui-monospace, SFMono-Regular, monospace !important;
        }

        /* Hide noisy Streamlit chrome while preserving sidebar toggle without clipping the top banner */
        #MainMenu { visibility: hidden; }
        footer { visibility: hidden; }
        header[data-testid="stHeader"],
        .stAppHeader,
        header.stAppHeader {
            background: transparent !important;
            background-color: transparent !important;
            backdrop-filter: none !important;
            -webkit-backdrop-filter: none !important;
            box-shadow: none !important;
            pointer-events: none;
        }
        header[data-testid="stHeader"] button,
        header[data-testid="stHeader"] a,
        .stAppHeader button,
        .stAppHeader a {
            pointer-events: auto;
        }

        /* Wide-screen executive canvas (clears fixed 3.75rem Streamlit top header bar across all versions) */
        .block-container,
        section.main .block-container,
        section[data-testid="stMain"] .block-container,
        div[data-testid="stAppViewBlockContainer"],
        div[data-testid="stMainBlockContainer"] {
            padding-top: 4rem !important;
            padding-bottom: 3rem !important;
            padding-left: 2rem !important;
            padding-right: 2rem !important;
            max-width: 1560px;
        }

        /* Sidebar surface & spacing */
        section[data-testid="stSidebar"] {
            background: linear-gradient(180deg, #0C1324 0%, #090E1A 100%);
            border-right: 1px solid rgba(148, 163, 184, 0.12);
        }
        section[data-testid="stSidebar"] .block-container,
        section[data-testid="stSidebar"] div[data-testid="stSidebarUserContent"] {
            padding-top: 1.1rem !important;
            padding-left: 1rem !important;
            padding-right: 1rem !important;
        }

        /* Sleek SaaS sidebar navigation (styled radio group) */
        section[data-testid="stSidebar"] div[role="radiogroup"] {
            gap: 0.25rem !important;
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] > label {
            background: transparent;
            border: 1px solid transparent;
            border-radius: 9px;
            padding: 0.48rem 0.72rem !important;
            margin: 0 !important;
            transition: background 0.14s ease, border-color 0.14s ease;
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] > label:hover {
            background: rgba(148, 163, 184, 0.08);
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] > label[data-checked="true"],
        section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) {
            background: rgba(59, 130, 246, 0.14);
            border-color: rgba(59, 130, 246, 0.36);
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) p {
            color: #F8FAFC !important;
            font-weight: 600 !important;
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] > label > div:first-child {
            display: none !important;
        }

        /* Brand block in sidebar */
        .bd-brand {
            padding: 0.15rem 0 0.9rem 0;
            border-bottom: 1px solid rgba(148, 163, 184, 0.12);
            margin-bottom: 0.85rem;
        }
        .bd-brand-row {
            display: flex;
            align-items: center;
            gap: 0.72rem;
        }
        .bd-brand-logo {
            width: 52px;
            height: 52px;
            flex-shrink: 0;
            border-radius: 50%;
            filter: drop-shadow(0 2px 10px rgba(56, 189, 248, 0.22));
        }
        .bd-brand-title {
            font-size: 1.08rem;
            font-weight: 700;
            letter-spacing: 0.01em;
            color: #F8FAFC;
            line-height: 1.15;
        }
        .bd-brand-tagline {
            font-size: 0.70rem;
            font-weight: 600;
            letter-spacing: 0.08em;
            text-transform: uppercase;
            color: #7DD3FC;
            margin-top: 0.15rem;
        }
        .bd-brand-sub {
            font-size: 0.73rem;
            color: #94A3B8;
            margin-top: 0.55rem;
            display: flex;
            align-items: center;
            gap: 0.42rem;
            font-family: 'JetBrains Mono', monospace;
        }
        .bd-header-lead {
            display: flex;
            align-items: center;
            gap: 0.85rem;
        }
        .bd-header-logo {
            width: 44px;
            height: 44px;
            flex-shrink: 0;
            border-radius: 50%;
            filter: drop-shadow(0 2px 8px rgba(56, 189, 248, 0.20));
        }
        .bd-dot {
            width: 7px;
            height: 7px;
            border-radius: 50%;
            background: #10B981;
            display: inline-block;
            box-shadow: 0 0 8px rgba(16, 185, 129, 0.7);
        }

        /* Sidebar watchlist mini card */
        .bd-sb-card {
            background: rgba(17, 24, 39, 0.72);
            border: 1px solid rgba(148, 163, 184, 0.12);
            border-radius: 10px;
            padding: 0.6rem 0.72rem;
            margin-bottom: 0.5rem;
        }
        .bd-sb-row {
            font-size: 0.77rem;
            color: #CBD5E1;
            padding: 0.18rem 0;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }

        /* Top workspace header bar */
        .bd-header {
            background: linear-gradient(135deg, rgba(17, 24, 39, 0.96) 0%, rgba(22, 32, 51, 0.88) 100%);
            border: 1px solid rgba(148, 163, 184, 0.14);
            border-radius: 14px;
            padding: 1.15rem 1.45rem;
            margin-bottom: 1.25rem;
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 0.8rem;
            box-shadow: 0 4px 16px rgba(0, 0, 0, 0.22), inset 0 1px 0 rgba(255, 255, 255, 0.04);
        }
        .bd-header-title {
            font-size: 1.42rem;
            font-weight: 700;
            letter-spacing: -0.025em;
            color: #F8FAFC;
            margin: 0;
            line-height: 1.2;
        }
        .bd-header-sub {
            font-size: 0.85rem;
            color: #94A3B8;
            margin-top: 0.24rem;
        }
        .bd-pill-row {
            display: flex;
            flex-wrap: wrap;
            gap: 0.42rem;
            align-items: center;
        }
        .bd-context-pill {
            font-size: 0.74rem;
            font-weight: 500;
            color: #CBD5E1;
            background: rgba(59, 130, 246, 0.11);
            border: 1px solid rgba(59, 130, 246, 0.28);
            border-radius: 999px;
            padding: 0.22rem 0.68rem;
            font-family: 'JetBrains Mono', monospace;
        }

        /* Unified section header */
        .bd-sec-head {
            display: flex;
            justify-content: space-between;
            align-items: flex-end;
            flex-wrap: wrap;
            gap: 0.5rem;
            margin: 1.45rem 0 0.75rem 0;
            padding-bottom: 0.5rem;
            border-bottom: 1px solid rgba(148, 163, 184, 0.12);
        }
        .bd-sec-title {
            font-size: 1.05rem;
            font-weight: 600;
            letter-spacing: -0.015em;
            color: #F8FAFC;
            margin: 0;
        }
        .bd-sec-sub {
            font-size: 0.80rem;
            color: #94A3B8;
            margin-top: 0.14rem;
        }
        .bd-sec-badge {
            font-family: 'JetBrains Mono', monospace;
            font-size: 0.72rem;
            color: #94A3B8;
            background: rgba(148, 163, 184, 0.09);
            border: 1px solid rgba(148, 163, 184, 0.18);
            border-radius: 999px;
            padding: 0.18rem 0.6rem;
        }

        /* KPI cards grid */
        .bd-kpi-grid {
            display: grid;
            grid-template-columns: repeat(4, minmax(0, 1fr));
            gap: 0.9rem;
            margin-bottom: 1.15rem;
        }
        .bd-kpi-grid-3 {
            grid-template-columns: repeat(3, minmax(0, 1fr));
        }
        @media (max-width: 960px) {
            .bd-kpi-grid, .bd-kpi-grid-3 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
        }
        .bd-kpi-card {
            background: linear-gradient(180deg, #121B2E 0%, #0F172A 100%);
            border: 1px solid rgba(148, 163, 184, 0.13);
            border-radius: 12px;
            padding: 1rem 1.15rem;
            position: relative;
            overflow: hidden;
            box-shadow: 0 2px 10px rgba(0, 0, 0, 0.18), inset 0 1px 0 rgba(255, 255, 255, 0.03);
        }
        .bd-kpi-card::before {
            content: "";
            position: absolute;
            top: 0; left: 0; right: 0;
            height: 2.5px;
            background: var(--accent, #3B82F6);
            opacity: 0.92;
        }
        .bd-kpi-label {
            font-size: 0.72rem;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.065em;
            color: #94A3B8;
        }
        .bd-kpi-value {
            font-family: 'JetBrains Mono', monospace;
            font-variant-numeric: tabular-nums;
            font-size: 1.62rem;
            font-weight: 700;
            color: #F8FAFC;
            margin: 0.32rem 0 0.18rem 0;
            line-height: 1.15;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }
        .bd-kpi-sub {
            font-size: 0.76rem;
            color: #94A3B8;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }

        /* Severity pills & platform tags */
        .bd-sev {
            display: inline-flex;
            align-items: center;
            gap: 0.35rem;
            font-family: 'JetBrains Mono', monospace;
            font-size: 0.72rem;
            font-weight: 600;
            padding: 0.16rem 0.54rem;
            border-radius: 999px;
            letter-spacing: 0.02em;
        }
        .bd-sev-crit { background: rgba(239,68,68,0.16); color: #FCA5A5; border: 1px solid rgba(239,68,68,0.42); }
        .bd-sev-warn { background: rgba(245,158,11,0.16); color: #FCD34D; border: 1px solid rgba(245,158,11,0.40); }
        .bd-sev-safe { background: rgba(20,184,166,0.14); color: #5EEAD4; border: 1px solid rgba(20,184,166,0.34); }

        .bd-plat {
            display: inline-block;
            font-family: 'JetBrains Mono', monospace;
            font-size: 0.69rem;
            font-weight: 600;
            padding: 0.12rem 0.44rem;
            border-radius: 6px;
            text-transform: uppercase;
        }
        .bd-plat-yt { background: rgba(56,189,248,0.14); color: #7DD3FC; border: 1px solid rgba(56,189,248,0.30); }
        .bd-plat-x  { background: rgba(167,139,250,0.14); color: #C4B5FD; border: 1px solid rgba(167,139,250,0.30); }
        .bd-plat-rd { background: rgba(244,114,182,0.14); color: #F9A8D4; border: 1px solid rgba(244,114,182,0.30); }

        .bd-geo-badge {
            display: inline-block;
            font-family: 'JetBrains Mono', monospace;
            font-size: 0.71rem;
            color: #CBD5E1;
            background: rgba(148, 163, 184, 0.10);
            border: 1px solid rgba(148, 163, 184, 0.22);
            border-radius: 6px;
            padding: 0.12rem 0.48rem;
        }

        /* 2x2 Campaign metadata mini-grid */
        .bd-mini-grid {
            display: grid;
            grid-template-columns: repeat(2, minmax(0, 1fr));
            gap: 0.55rem;
            margin-top: 0.65rem;
        }
        .bd-mini-cell {
            background: rgba(9, 14, 26, 0.62);
            border: 1px solid rgba(148, 163, 184, 0.12);
            border-radius: 9px;
            padding: 0.52rem 0.7rem;
        }
        .bd-mini-k {
            font-size: 0.68rem;
            text-transform: uppercase;
            letter-spacing: 0.06em;
            color: #94A3B8;
            font-weight: 600;
        }
        .bd-mini-v {
            font-family: 'JetBrains Mono', monospace;
            font-size: 0.94rem;
            font-weight: 700;
            color: #F8FAFC;
            margin-top: 0.14rem;
        }

        /* 24h Burst alert badge */
        .bd-burst-badge {
            display: inline-flex;
            align-items: center;
            gap: 0.4rem;
            font-family: 'JetBrains Mono', monospace;
            font-size: 0.74rem;
            font-weight: 600;
            color: #FCD34D;
            background: rgba(245, 158, 11, 0.14);
            border: 1px solid rgba(245, 158, 11, 0.36);
            border-radius: 8px;
            padding: 0.24rem 0.62rem;
            margin-bottom: 0.45rem;
        }

        /* Watchlist status pills & muted empty text */
        .bd-wl-active {
            display: inline-flex;
            align-items: center;
            gap: 0.35rem;
            font-size: 0.75rem;
            font-weight: 600;
            color: #5EEAD4;
            background: rgba(20, 184, 166, 0.12);
            border: 1px solid rgba(20, 184, 166, 0.32);
            border-radius: 999px;
            padding: 0.14rem 0.58rem;
        }
        .bd-wl-paused {
            display: inline-flex;
            align-items: center;
            gap: 0.35rem;
            font-size: 0.75rem;
            font-weight: 600;
            color: #94A3B8;
            background: rgba(148, 163, 184, 0.10);
            border: 1px solid rgba(148, 163, 184, 0.24);
            border-radius: 999px;
            padding: 0.14rem 0.58rem;
        }
        .bd-muted-ts {
            color: #64748B;
            font-size: 0.84rem;
            font-style: italic;
        }

        /* Evidence Card (Suspicious Comments & Posts) */
        .bd-evidence {
            background: #111827;
            border: 1px solid rgba(148, 163, 184, 0.14);
            border-left: 3.5px solid var(--rail, #EF4444);
            border-radius: 10px;
            padding: 0.95rem 1.15rem;
            margin-bottom: 0.8rem;
            box-shadow: 0 2px 8px rgba(0, 0, 0, 0.16);
        }
        .bd-ev-head {
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 0.5rem;
            margin-bottom: 0.5rem;
        }
        .bd-ev-author {
            display: flex;
            align-items: center;
            flex-wrap: wrap;
            gap: 0.48rem;
            font-weight: 600;
            color: #F8FAFC;
        }
        .bd-ev-meta {
            font-size: 0.76rem;
            color: #94A3B8;
            font-family: 'JetBrains Mono', monospace;
        }
        .bd-ev-quote {
            background: rgba(9, 14, 26, 0.75);
            border: 1px solid rgba(148, 163, 184, 0.11);
            border-radius: 8px;
            padding: 0.72rem 0.92rem;
            color: #E2E8F0;
            font-size: 0.89rem;
            line-height: 1.5;
            margin: 0.45rem 0 0.65rem 0;
            white-space: pre-wrap;
            word-break: break-word;
        }
        .bd-chip-row {
            display: flex;
            flex-wrap: wrap;
            gap: 0.38rem;
            align-items: center;
        }
        .bd-chip {
            font-size: 0.72rem;
            font-weight: 500;
            color: #E2E8F0;
            background: rgba(148, 163, 184, 0.10);
            border: 1px solid rgba(148, 163, 184, 0.20);
            border-radius: 6px;
            padding: 0.16rem 0.52rem;
        }
        .bd-ev-link {
            font-size: 0.78rem;
            color: #60A5FA !important;
            text-decoration: none;
            font-weight: 500;
        }
        .bd-ev-link:hover {
            text-decoration: underline;
        }

        /* Section panel & Danger zone */
        .bd-panel {
            background: #111827;
            border: 1px solid rgba(148, 163, 184, 0.13);
            border-radius: 12px;
            padding: 1rem 1.2rem;
            margin-bottom: 0.85rem;
            box-shadow: 0 2px 10px rgba(0, 0, 0, 0.15);
        }
        .bd-danger-box {
            background: rgba(239, 68, 68, 0.06);
            border: 1px solid rgba(239, 68, 68, 0.34);
            border-radius: 12px;
            padding: 1rem 1.25rem;
            margin-bottom: 1rem;
        }

        /* Empty state card */
        .bd-empty {
            background: linear-gradient(180deg, rgba(17,24,39,0.92), rgba(11,17,32,0.92));
            border: 1px dashed rgba(148, 163, 184, 0.24);
            border-radius: 14px;
            padding: 2.1rem 1.6rem;
            text-align: center;
            margin: 1rem 0;
        }
        .bd-empty-title {
            font-size: 1.1rem;
            font-weight: 600;
            color: #F8FAFC;
            margin-bottom: 0.42rem;
        }
        .bd-empty-sub {
            font-size: 0.88rem;
            color: #94A3B8;
            max-width: 560px;
            margin: 0 auto 0.3rem auto;
            line-height: 1.5;
        }

        /* Sleek tabs */
        .stTabs [data-baseweb="tab-list"] {
            gap: 0.35rem;
            border-bottom: 1px solid rgba(148, 163, 184, 0.14);
            padding-bottom: 0.2rem;
        }
        .stTabs [data-baseweb="tab"] {
            border-radius: 8px 8px 0 0;
            padding: 0.48rem 0.95rem;
            color: #94A3B8;
            font-weight: 500;
            font-size: 0.86rem;
        }
        .stTabs [aria-selected="true"] {
            color: #F8FAFC !important;
            font-weight: 600 !important;
        }

        /* Refined native metrics & buttons */
        div[data-testid="stMetric"] {
            background: #111827;
            border: 1px solid rgba(148, 163, 184, 0.13);
            border-radius: 10px;
            padding: 0.75rem 1rem;
        }
        button[kind="primary"] {
            border-radius: 8px !important;
            font-weight: 600 !important;
        }
        button[kind="secondary"] {
            border-radius: 8px !important;
            border-color: rgba(148, 163, 184, 0.22) !important;
        }
        </style>
        """
    )


def apply_plotly_theme(fig: go.Figure, *, height: int = 340, title: Optional[str] = None) -> go.Figure:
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


def render_severity_pill(score: float, label_override: Optional[str] = None) -> str:
    """Return HTML span for a color-coded severity pill (>=70 Red, 40-69 Orange, <40 Petrol)."""
    if score >= 70.0:
        cls, level = "bd-sev-crit", "KRITISCH"
    elif score >= 40.0:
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
    """Render a 3- or 4-column responsive KPI card strip.

    Each item expects keys: ``label``, ``value``, ``sub``, and optional ``accent``.
    """
    cards: list[str] = []
    for item in items:
        accent = item.get("accent", PALETTE["primary"])
        cards.append(
            f'<div class="bd-kpi-card" style="--accent: {accent};">'
            f'<div class="bd-kpi-label">{html.escape(item.get("label", ""))}</div>'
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
    url: Optional[str] = None,
    country_label: Optional[str] = None,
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


def render_empty_state(title: str, subtitle: str, *, show_logo: bool = False) -> None:
    """Render a clean centered empty-state card (optionally with centered emblem)."""
    logo_uri = get_logo_data_uri() if show_logo else ""
    logo_html = (
        f'<img src="{logo_uri}" alt="Bot Detector Logo" style="width:84px; height:84px; border-radius:50%; margin-bottom:0.85rem; filter:drop-shadow(0 4px 16px rgba(56,189,248,0.25));" />'
        if logo_uri
        else ""
    )
    render_html(
        f"""
        <div class="bd-empty">
            {logo_html}
            <div class="bd-empty-title">{html.escape(title)}</div>
            <div class="bd-empty-sub">{html.escape(subtitle)}</div>
        </div>
        """
    )
