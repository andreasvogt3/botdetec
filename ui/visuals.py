"""Pure inline SVG telemetry visuals and glassmorphic HTML cards for Theater Command UI.

Zero Streamlit, Plotly, or ML dependencies so every renderer stays fast, deterministic,
and directly unit-testable with the Python standard library.
"""

from __future__ import annotations

import html
import math
from collections.abc import Mapping, Sequence
from typing import Any

from core.constants import RISK_CRITICAL_THRESHOLD, RISK_WARNING_THRESHOLD
from core.text_signals import is_geopolitical_conflict

_PLAT_BAR_SPEC: tuple[tuple[str, str, str], ...] = (
    ("youtube", "YT", "#38BDF8"),
    ("x", "X", "#A78BFA"),
    ("reddit", "RD", "#F472B6"),
)


def severity_accent_color(score: float) -> str:
    """Return crimson/amber/teal accent hex matching botdetec severity thresholds."""
    val = float(score or 0.0)
    if val >= RISK_CRITICAL_THRESHOLD:
        return "#EF4444"
    if val >= RISK_WARNING_THRESHOLD:
        return "#F59E0B"
    return "#14B8A6"


def topic_rate_accent(bot_rate_pct: float) -> str:
    """Return severity color for a conflict topic's bot-rate percentage."""
    val = float(bot_rate_pct or 0.0)
    if val >= 30.0:
        return "#EF4444"
    if val >= 12.0:
        return "#F59E0B"
    return "#38BDF8"


def build_sparkline_svg(
    values: Sequence[int | float],
    *,
    color: str = "#EF4444",
    width: int = 112,
    height: int = 34,
    grad_id: str = "bdsp",
) -> str:
    """Build a crisp inline SVG area + line sparkline with glowing end-point marker."""
    pts = [max(0.0, float(v)) for v in values]
    if len(pts) < 2:
        pts = [0.0, pts[0] if pts else 0.0]

    pad_x = 4.0
    pad_y = 5.0
    inner_w = max(1.0, width - 2 * pad_x)
    inner_h = max(1.0, height - 2 * pad_y)
    max_v = max(pts)
    denom = max_v if max_v > 0.0 else 1.0

    coords: list[tuple[float, float]] = []
    step_x = inner_w / max(1, len(pts) - 1)
    for idx, val in enumerate(pts):
        x = pad_x + idx * step_x
        y = height - pad_y - (val / denom) * inner_h if max_v > 0.0 else height - pad_y - 2.0
        coords.append((round(x, 1), round(y, 1)))

    poly_points = " ".join(f"{x},{y}" for x, y in coords)
    area_points = f"{coords[0][0]},{height - 2} {poly_points} {coords[-1][0]},{height - 2}"
    last_x, last_y = coords[-1]
    safe_grad = html.escape(grad_id, quote=True)
    safe_col = html.escape(color, quote=True)

    return (
        f'<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
        f'fill="none" xmlns="http://www.w3.org/2000/svg" class="bd-sparkline" aria-hidden="true">'
        f"<defs>"
        f'<linearGradient id="{safe_grad}" x1="0" y1="0" x2="0" y2="1">'
        f'<stop offset="0%" stop-color="{safe_col}" stop-opacity="0.38"/>'
        f'<stop offset="100%" stop-color="{safe_col}" stop-opacity="0.0"/>'
        f"</linearGradient>"
        f"</defs>"
        f'<polygon points="{area_points}" fill="url(#{safe_grad})"/>'
        f'<polyline points="{poly_points}" fill="none" stroke="{safe_col}" '
        f'stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>'
        f'<circle cx="{last_x}" cy="{last_y}" r="3.4" fill="{safe_col}" opacity="0.28"/>'
        f'<circle cx="{last_x}" cy="{last_y}" r="2.1" fill="{safe_col}"/>'
        f"</svg>"
    )


def build_radial_gauge_svg(
    score: float,
    *,
    level_label: str,
    color: str,
    size: int = 128,
) -> str:
    """Build a dramatic glowing circular SVG threat gauge (0–100) for Theater Hero headers."""
    clamped = max(0.0, min(100.0, float(score or 0.0)))
    cx = size / 2.0
    cy = size / 2.0
    radius = size * 0.39
    circumference = 2.0 * math.pi * radius
    filled = circumference * (clamped / 100.0)
    dash = f"{filled:.1f} {circumference:.1f}"
    safe_col = html.escape(color, quote=True)
    safe_lvl = html.escape(level_label)

    return (
        f'<svg width="{size}" height="{size}" viewBox="0 0 {size} {size}" '
        f'xmlns="http://www.w3.org/2000/svg" class="bd-radial-gauge">'
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{radius + 6:.1f}" fill="none" '
        f'stroke="{safe_col}" stroke-width="1" opacity="0.22"/>'
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{radius:.1f}" fill="rgba(6,11,22,0.72)" '
        f'stroke="rgba(148,163,184,0.16)" stroke-width="8"/>'
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{radius:.1f}" fill="none" '
        f'stroke="{safe_col}" stroke-width="8" stroke-linecap="round" '
        f'stroke-dasharray="{dash}" transform="rotate(-90 {cx:.1f} {cy:.1f})" '
        f'style="filter:drop-shadow(0 0 8px {safe_col});"/>'
        f'<text x="{cx:.1f}" y="{cy - 2:.1f}" text-anchor="middle" '
        f'fill="#F8FAFC" font-family="JetBrains Mono, monospace" font-size="24" font-weight="700">'
        f"{clamped:.0f}</text>"
        f'<text x="{cx:.1f}" y="{cy + 13:.1f}" text-anchor="middle" '
        f'fill="#94A3B8" font-family="JetBrains Mono, monospace" font-size="10">/ 100</text>'
        f'<text x="{cx:.1f}" y="{cy + 27:.1f}" text-anchor="middle" '
        f'fill="{safe_col}" font-family="JetBrains Mono, monospace" font-size="9.5" '
        f'font-weight="700" letter-spacing="0.8">{safe_lvl}</text>'
        f"</svg>"
    )


def build_mini_arc_gauge_svg(
    pct: float,
    *,
    color: str,
    width: int = 56,
    height: int = 32,
    suffix: str = "%",
) -> str:
    """Build a compact semicircular SVG meter for narrative cards and campaign briefings."""
    clamped = max(0.0, min(100.0, float(pct or 0.0)))
    cx = width / 2.0
    cy = height - 4.0
    r = min(cx - 5.0, cy - 4.0)
    semi_len = math.pi * r
    filled = semi_len * (clamped / 100.0)
    path_d = f"M {cx - r:.1f} {cy:.1f} A {r:.1f} {r:.1f} 0 0 1 {cx + r:.1f} {cy:.1f}"
    safe_col = html.escape(color, quote=True)
    safe_suf = html.escape(suffix)

    return (
        f'<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
        f'fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">'
        f'<path d="{path_d}" stroke="rgba(148,163,184,0.18)" stroke-width="5" stroke-linecap="round"/>'
        f'<path d="{path_d}" stroke="{safe_col}" stroke-width="5" stroke-linecap="round" '
        f'stroke-dasharray="{filled:.1f} {semi_len:.1f}"/>'
        f'<text x="{cx:.1f}" y="{cy - 1:.1f}" text-anchor="middle" fill="#F8FAFC" '
        f'font-family="JetBrains Mono, monospace" font-size="10.5" font-weight="700">{clamped:.0f}{safe_suf}</text>'
        f"</svg>"
    )


def build_platform_split_bar_html(
    platform_counts: Mapping[str, int],
    fallback_totals: Mapping[str, int] | None = None,
) -> str:
    """Build a proportional YT/X/RD color micro-bar and compact legend tags."""
    counts = {k: max(0, int(platform_counts.get(k, 0))) for k, _, _ in _PLAT_BAR_SPEC}
    total = sum(counts.values())
    if total == 0 and fallback_totals:
        counts = {k: max(0, int(fallback_totals.get(k, 0))) for k, _, _ in _PLAT_BAR_SPEC}
        total = sum(counts.values())
    if total == 0:
        return ""

    segs: list[str] = []
    tags: list[str] = []
    for key, label, col in _PLAT_BAR_SPEC:
        cnt = counts[key]
        if cnt <= 0:
            continue
        pct = cnt / total * 100.0
        segs.append(f'<span style="width:{pct:.1f}%; background:{col};"></span>')
        tags.append(
            f'<span class="bd-plat-micro" style="color:{col};">{label} {cnt}</span>'
        )
    return (
        f'<div class="bd-plat-bar">{"".join(segs)}</div>'
        f'<div class="bd-plat-micro-row">{"".join(tags)}</div>'
    )


def build_orientation_strip_html() -> str:
    """Build a slim 1-row top orientation strip explaining purpose and recommended starting action."""
    return (
        '<div class="bd-intro-strip">'
        '  <div class="bd-intro-lead">'
        '    <span class="bd-pulse-dot" style="--dot:#38BDF8;"></span>'
        '    <span><strong>Bot Detector</strong> erkennt Bot-Muster &amp; koordinierte Kampagnen auf YouTube, X und Reddit.</span>'
        "  </div>"
        '  <div class="bd-intro-steps mono">'
        '    <span class="bd-intro-step"><b>①</b> Konflikt wählen → <b>②</b> Dossier prüfen</span>'
        '    <span class="bd-intro-arrow">·</span>'
        '    <span class="bd-intro-step">Menü &amp; Filter links oben (»)</span>'
        "  </div>"
        "</div>"
    )


def build_conflict_card_html(
    conflict_row: Mapping[str, Any],
    *,
    is_active: bool = False,
    card_idx: int = 0,
) -> str:
    """Build a glassmorphic Conflict Brennpunkt card with sparkline, platform bar, and tags."""
    topic = str(conflict_row.get("topic") or "Sonstiges")
    bot_rate = float(conflict_row.get("bot_rate_pct") or 0.0)
    susp = int(conflict_row.get("suspicious") or 0)
    accounts = int(conflict_row.get("accounts") or 0)
    campaigns = int(conflict_row.get("campaigns") or 0)
    accent = topic_rate_accent(bot_rate)

    spark_svg = build_sparkline_svg(
        conflict_row.get("daily_sparkline") or (),
        color=accent,
        width=106,
        height=32,
        grad_id=f"bdsp_{card_idx}",
    )
    plat_html = build_platform_split_bar_html(
        conflict_row.get("platforms") or {},
        conflict_row.get("platform_totals") or {},
    )
    kws = [str(k).strip() for k in (conflict_row.get("top_keywords") or ()) if str(k).strip()][:3]
    kw_html = (
        f'<div class="bd-conflict-tags">{" · ".join(f"#{html.escape(k)}" for k in kws)}</div>'
        if kws
        else ""
    )
    active_cls = " bd-conflict-card-active" if is_active else ""
    camp_txt = f" · {campaigns} Kamp." if campaigns else ""

    return (
        f'<div class="bd-conflict-card{active_cls}" style="--sev:{accent};">'
        f'  <div class="bd-conflict-top">'
        f'    <div class="bd-conflict-info">'
        f'      <div class="bd-conflict-title">{html.escape(topic)}</div>'
        f'      <div class="bd-conflict-rate" style="color:{accent};" '
        f'           title="Anteil der Accounts mit Bot-Score >= 40 in diesem Themenfeld">{bot_rate:.1f}% '
        f'        <span class="bd-conflict-sub">auffällig · {susp}/{accounts} Acc{camp_txt}</span>'
        f"      </div>"
        f"    </div>"
        f'    <div class="bd-conflict-spark">{spark_svg}</div>'
        f"  </div>"
        f"  {kw_html}"
        f"  {plat_html}"
        f"</div>"
    )


def build_narrative_pulse_cards_html(
    narratives: Sequence[Mapping[str, Any]],
    *,
    limit: int = 6,
    title_overrides: Mapping[str, str] | None = None,
) -> str:
    """Build a responsive 3-column grid of PII-free Narrative Pulse cards with Ø Bot-Score and summary."""
    items = list(narratives)[:limit]
    if not items:
        return ""
    overrides = title_overrides or {}
    cards: list[str] = []
    for item in items:
        raw_label = str(item.get("label") or "-")
        display_title = str(overrides.get(raw_label) or "").strip() or raw_label
        topic = str(item.get("conflict_topic") or "Sonstiges")
        plat = str(item.get("platform") or "").lower()
        accs = int(item.get("accounts") or 0)
        posts = int(item.get("posts") or 0)
        avg_score = float(item.get("avg_bot_score") or item.get("threat_pct") or 0.0)
        summary = str(item.get("summary") or "").strip()
        accent = severity_accent_color(avg_score)
        gauge_svg = build_mini_arc_gauge_svg(avg_score, color=accent, suffix="")
        plat_cls = "bd-plat-yt" if plat == "youtube" else ("bd-plat-rd" if plat == "reddit" else "bd-plat-x")
        plat_lbl = "YT" if plat == "youtube" else ("RD" if plat == "reddit" else "X")
        kw_sub_html = (
            f'<div class="bd-narr-kw-sub" title="{html.escape(raw_label)}">Begriffe: {html.escape(raw_label)}</div>'
            if display_title != raw_label
            else ""
        )
        summary_html = (
            f'<div class="bd-narr-card-desc">{html.escape(summary)}</div>'
            if summary
            else ""
        )
        cards.append(
            f'<div class="bd-narr-card" style="--sev:{accent};">'
            f'  <div class="bd-narr-card-top">'
            f'    <div class="bd-narr-card-head">'
            f'      <span class="bd-plat {plat_cls}">{plat_lbl}</span>'
            f'      <span class="bd-narr-topic">{html.escape(topic)}</span>'
            f"    </div>"
            f'    <div class="bd-narr-card-gauge" title="Durchschnittlicher Heuristik-Bot-Score (0–100) der beteiligten Accounts">'
            f"      {gauge_svg}"
            f'      <div class="bd-narr-gauge-lbl">Ø Score</div>'
            f"    </div>"
            f"  </div>"
            f'  <div class="bd-narr-card-title" title="{html.escape(display_title)}">{html.escape(display_title)}</div>'
            f"  {kw_sub_html}"
            f"  {summary_html}"
            f'  <div class="bd-narr-card-meta">{accs} Acc · {posts} Posts · {html.escape(str(item.get("source") or "Cluster"))}</div>'
            f"</div>"
        )
    return f'<div class="bd-narr-card-grid">{"".join(cards)}</div>'


def build_content_insight_card_html(insight: Mapping[str, Any]) -> str:
    """Build an obsidian-glass editorial Content, Argumentation & Framing insight card (100% PII-free)."""
    mode = str(insight.get("mode") or "deterministic")
    is_llm = mode == "hybrid_llm"
    is_meta = mode == "metadata_live"
    accent = "#A78BFA" if is_llm else ("#14B8A6" if is_meta else "#38BDF8")
    model_lbl = str(insight.get("model_name") or "Gemini").split("/")[-1]
    if is_llm:
        badge_txt = f"KI-Synthese · {model_lbl}"
    elif is_meta:
        badge_txt = "Live-Themenanalyse · Titel, Hashtags & Cluster"
    else:
        badge_txt = "Inhalts- & Argumentationsanalyse"
    susp_cnt = int(insight.get("suspicious_posts") or 0)
    sample_cnt = int(insight.get("sample_posts") or 0)
    conf = str(insight.get("confidence") or "Gering")
    unit_lbl = "Kontexte" if is_meta else "Texte"
    meta_txt = f"Basis: {susp_cnt} auffällige / {sample_cnt} {unit_lbl} · Konfidenz: {conf}"

    headline = str(insight.get("headline") or "Inhaltliche Auswertung")
    summary = str(insight.get("summary") or "")
    theses = [str(t).strip() for t in (insight.get("key_theses") or ()) if str(t).strip()][:4]
    theses_html = (
        '<ul class="bd-content-theses">'
        + "".join(f"<li>{html.escape(t)}</li>" for t in theses)
        + "</ul>"
        if theses
        else ""
    )

    chips: list[str] = []
    for term_row in list(insight.get("distinctive_terms") or ())[:5]:
        term = str(term_row.get("term") or "").strip()
        lift = float(term_row.get("lift") or 1.0)
        if term:
            lift_txt = f" {lift:.1f}×" if lift >= 1.2 else ""
            chips.append(f'<span class="bd-chip bd-chip-lift">#{html.escape(term)}{lift_txt}</span>')
    for phrase_row in list(insight.get("key_phrases") or ())[:3]:
        phrase = str(phrase_row.get("phrase") or "").strip()
        if phrase:
            chips.append(f'<span class="bd-chip">«{html.escape(phrase)}»</span>')
    chips.extend(
        f'<span class="bd-chip">{html.escape(str(rh["label"]))} ({int(rh.get("count") or 0)}×)</span>'
        for rh in list(insight.get("rhetoric_signals") or ())[:3]
        if rh.get("label")
    )
    chip_row = f'<div class="bd-chip-row">{"".join(chips[:8])}</div>' if chips else ""

    return (
        f'<div class="bd-content-panel" style="--ci-accent:{accent};">'
        f'  <div class="bd-content-head">'
        f'    <span class="bd-content-badge"><span class="bd-pulse-dot" style="--dot:{accent};"></span>{html.escape(badge_txt)}</span>'
        f'    <span class="bd-content-meta">{html.escape(meta_txt)}</span>'
        f"  </div>"
        f'  <div class="bd-content-headline">{html.escape(headline)}</div>'
        f'  <div class="bd-content-summary">{html.escape(summary)}</div>'
        f"  {theses_html}"
        f"  {chip_row}"
        f"</div>"
    )


def build_topic_context_brief_html(topic_brief: Mapping[str, Any] | None) -> str:
    """Build a calm editorial context card explaining the topic's 2026 background and OSINT vectors."""
    if not topic_brief or not str(topic_brief.get("overview") or "").strip():
        return ""
    subtitle = str(topic_brief.get("subtitle") or "").strip()
    overview = str(topic_brief.get("overview") or "").strip()
    vectors = [str(v).strip() for v in (topic_brief.get("disinfo_vectors") or ()) if str(v).strip()][:3]
    vec_html = (
        '<div class="bd-subpanel-subhead">Typische Manipulations- &amp; Narrativ-Vektoren</div>'
        '<ul class="bd-content-theses">'
        + "".join(f"<li>{html.escape(v)}</li>" for v in vectors)
        + "</ul>"
        if vectors
        else ""
    )
    sub_html = f'<div class="bd-subpanel-sub">{html.escape(subtitle)}</div>' if subtitle else ""
    return (
        '<div class="bd-subpanel">'
        '  <div class="bd-subpanel-kicker">Themen-Einordnung &amp; Kontext</div>'
        f"  {sub_html}"
        f'  <div class="bd-content-summary" style="margin-bottom:0.5rem;">{html.escape(overview)}</div>'
        f"  {vec_html}"
        "</div>"
    )


def build_argument_axes_card_html(argument_profile: Sequence[Mapping[str, Any]]) -> str:
    """Build a visual breakdown of substantive topic argumentation lines (suspicious vs. baseline)."""
    if not argument_profile:
        return ""
    rows_html: list[str] = []
    for axis in list(argument_profile)[:5]:
        label = str(axis.get("label") or "").strip()
        if not label:
            continue
        desc = str(axis.get("description") or "").strip()
        color = str(axis.get("color") or "#38BDF8")
        s_pct = float(axis.get("suspicious_pct") or 0.0)
        b_pct = float(axis.get("baseline_pct") or 0.0)
        delta = float(axis.get("delta_pp") or 0.0)
        s_cnt = int(axis.get("suspicious_count") or 0)
        b_cnt = int(axis.get("baseline_count") or 0)
        delta_cls = "bd-delta-pos" if delta >= 4.0 else ("bd-delta-neg" if delta <= -4.0 else "bd-delta-flat")
        delta_txt = f"{delta:+.1f} Pp." if (s_cnt > 0 or b_cnt > 0) else "keine Treffer"
        rows_html.append(
            '<div class="bd-axis-row">'
            '  <div class="bd-axis-head">'
            f'    <span class="bd-axis-label">{html.escape(label)}</span>'
            f'    <span class="bd-axis-nums mono">{s_pct:.0f}% <span class="bd-axis-base">vs. {b_pct:.0f}%</span> '
            f'      <span class="bd-axis-delta {delta_cls}">{html.escape(delta_txt)}</span></span>'
            "  </div>"
            f'  <div class="bd-axis-desc">{html.escape(desc)}</div>'
            '  <div class="bd-axis-bars">'
            f'    <div class="bd-axis-track"><span style="width:{min(100.0, s_pct):.1f}%; background:{color};"></span></div>'
            f'    <div class="bd-axis-track bd-axis-track-base"><span style="width:{min(100.0, b_pct):.1f}%;"></span></div>'
            "  </div>"
            "</div>"
        )
    if not rows_html:
        return ""
    return (
        '<div class="bd-subpanel">'
        '  <div class="bd-subpanel-kicker">Inhaltliche Stoßrichtungen (Auffällig vs. Baseline)</div>'
        f'  <div class="bd-axis-list">{"".join(rows_html)}</div>'
        "</div>"
    )


def build_discussed_triggers_card_html(discussed_contexts: Sequence[Mapping[str, Any]]) -> str:
    """Build a compact card listing the concrete public news videos / Reddit threads driving activity."""
    if not discussed_contexts:
        return ""
    items_html: list[str] = []
    for row in list(discussed_contexts)[:5]:
        title = str(row.get("title") or "").strip()
        if not title:
            continue
        plat = str(row.get("platform") or "").lower()
        plat_cls = "bd-plat-yt" if plat == "youtube" else ("bd-plat-rd" if plat == "reddit" else "bd-plat-x")
        plat_lbl = "YT" if plat == "youtube" else ("RD" if plat == "reddit" else ("X" if plat == "x" else "SRC"))
        susp_p = int(row.get("suspicious_posts") or 0)
        tot_p = int(row.get("total_posts") or 0)
        share = float(row.get("suspicious_share_pct") or 0.0)
        accent = topic_rate_accent(share)
        items_html.append(
            '<div class="bd-trigger-row">'
            '  <div class="bd-trigger-top">'
            f'    <span class="bd-plat {plat_cls}">{plat_lbl}</span>'
            f'    <span class="bd-trigger-title" title="{html.escape(title)}">{html.escape(title)}</span>'
            f'    <span class="bd-trigger-stat mono" style="color:{accent};">{susp_p}/{tot_p}</span>'
            "  </div>"
            f'  <div class="bd-axis-track"><span style="width:{min(100.0, share):.1f}%; background:{accent};"></span></div>'
            "</div>"
        )
    if not items_html:
        return ""
    return (
        '<div class="bd-subpanel">'
        '  <div class="bd-subpanel-kicker">Meistdiskutierte Auslöser (Videos &amp; Threads · auffällige/ges. Posts)</div>'
        f'  <div class="bd-trigger-list">{"".join(items_html)}</div>'
        "</div>"
    )


def build_theater_hero_banner_html(
    topic: str,
    summary: Mapping[str, Any],
    conflict_row: Mapping[str, Any] | None,
    trends: Mapping[str, Any],
) -> str:
    """Build the immersive Conflict Theater Hero Banner with Radial Threat Gauge and glass telemetry."""
    threat_score = (
        float(conflict_row["threat_score"])
        if conflict_row and "threat_score" in conflict_row
        else min(100.0, float(summary.get("suspicious_rate_pct") or 0.0) * 1.6)
    )
    risk_level = str(summary.get("risk_level") or "MODERAT")
    accent = severity_accent_color(threat_score)
    gauge_svg = build_radial_gauge_svg(threat_score, level_label=risk_level, color=accent, size=124)

    susp_cnt = int(summary.get("suspicious_count") or 0)
    total_acc = int(summary.get("total_accounts") or 0)
    high_cnt = int(summary.get("high_risk_count") or 0)
    susp_rate = float(summary.get("suspicious_rate_pct") or 0.0)
    camp_cnt = int(summary.get("campaigns_count") or 0)
    posts_fmt = f"{int(summary.get('total_posts') or 0):,}".replace(",", ".")
    direction = str(trends.get("direction") or "Stabil")
    delta_pp = float(trends.get("delta_pp") or 0.0)
    trend_val = f"{delta_pp:+.1f} Pp." if direction != "Unzureichende Historie" else f"Ø {float(summary.get('avg_score') or 0.0):.1f}"
    trend_sub = f"{direction} ({int(trends.get('days_covered') or 0)} T.)" if direction != "Unzureichende Historie" else "Ø Bot-Score"
    rate_sub = f"{susp_cnt}/{total_acc} Acc im Fokus" if total_acc > 0 else "im Themenfeld"

    kws = list(conflict_row.get("top_keywords") or ()) if conflict_row else []
    kw_chips = "".join(f'<span class="bd-chip">#{html.escape(str(k))}</span>' for k in kws[:4])
    kw_row = f'<div class="bd-chip-row" style="margin-top:0.55rem;">{kw_chips}</div>' if kw_chips else ""

    eyebrow = "KONFLIKTFELD-DOSSIER" if is_geopolitical_conflict(topic) else "THEMEN-DOSSIER · KEIN KONFLIKT"
    return (
        f'<div class="bd-theater-hero" style="--sev:{accent};">'
        f'  <div class="bd-theater-lead">'
        f'    <div class="bd-theater-eyebrow"><span class="bd-pulse-dot" style="--dot:{accent};"></span>{eyebrow}</div>'
        f'    <div class="bd-theater-title">{html.escape(topic)}</div>'
        f'    <div class="bd-theater-sub">Koordinierte Bot-Aktivität, Narrativ-Flüsse &amp; zeitliche Signaturen im Fokus</div>'
        f"    {kw_row}"
        f"  </div>"
        f'  <div class="bd-theater-gauge">{gauge_svg}</div>'
        f'  <div class="bd-theater-stats">'
        f'    <div class="bd-theater-stat">'
        f'      <div class="bd-mini-k">Auffällige Acc</div>'
        f'      <div class="bd-theater-stat-v">{susp_cnt}</div>'
        f'      <div class="bd-theater-stat-s">Hochverd.: {high_cnt}</div>'
        f"    </div>"
        f'    <div class="bd-theater-stat">'
        f'      <div class="bd-mini-k">Anteil auffällig</div>'
        f'      <div class="bd-theater-stat-v" style="color:{accent};">{susp_rate:.1f}%</div>'
        f'      <div class="bd-theater-stat-s">{html.escape(rate_sub)}</div>'
        f"    </div>"
        f'    <div class="bd-theater-stat">'
        f'      <div class="bd-mini-k">Kampagnen</div>'
        f'      <div class="bd-theater-stat-v">{camp_cnt}</div>'
        f'      <div class="bd-theater-stat-s">{posts_fmt} Posts</div>'
        f"    </div>"
        f'    <div class="bd-theater-stat">'
        f'      <div class="bd-mini-k">Trend</div>'
        f'      <div class="bd-theater-stat-v">{html.escape(trend_val)}</div>'
        f'      <div class="bd-theater-stat-s">{html.escape(trend_sub)}</div>'
        f"    </div>"
        f"  </div>"
        f"</div>"
    )
