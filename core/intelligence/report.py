"""Markdown export formatter for PII-free OSINT intelligence briefings."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from core.constants import METHODOLOGY_DISCLAIMER


def _append_hotspot_table(lines: list[str], hotspots: Sequence[Mapping[str, Any]]) -> None:
    if not hotspots:
        return
    lines.extend(["", "| Land | Accounts | Verdächtig | Bot-Anteil | Lift vs. Baseline |", "|---|---:|---:|---:|---:|"])
    for row in hotspots[:8]:
        lines.append(
            f"| {row['country']} ({row['iso2']}) | {row['accounts']} | {row['suspicious']} "
            f"| {row['bot_rate_pct']:.1f} % | {row['lift']:.2f}× |"
        )


def _append_goals_section(lines: list[str], goals: Mapping[str, Any]) -> None:
    lines.extend(
        [
            "",
            "## 3. Verfolgte Ziele & Motive",
            "",
            f"- **Zusammenfassung:** {goals['goals_summary']}",
            "",
            "| Motiv-Kategorie | Accounts | Anteil |",
            "|---|---:|---:|",
        ]
    )
    for motive in goals["motives"]:
        lines.append(f"| {motive['label']} | {motive['count']} | {motive['share_pct']:.1f} % |")

    if goals["top_targets"]:
        lines.extend(["", "### Meistbetroffene Ziele", ""])
        for tgt in goals["top_targets"][:5]:
            lines.append(
                f"- **{tgt['label']}** ({tgt['platform'].upper()}): {tgt['suspicious']} auffällige / "
                f"{tgt['accounts']} Accounts ({tgt['bot_rate_pct']:.1f} %)"
            )
    if goals["top_domains"]:
        doms = ", ".join(f"`{d['domain']}` ({d['count']})" for d in goals["top_domains"][:6])
        lines.extend(["", f"**Häufigste verlinkte Domains (defanged):** {doms}"])


def render_intelligence_markdown(
    briefing: Mapping[str, Any],
    *,
    active_pills: Sequence[str] = (),
) -> str:
    """Render a shareable, PII-free German Markdown OSINT briefing report."""
    summary = briefing["summary"]
    origin = briefing["origin"]
    geo_cov = origin["geo_coverage"]
    tz = origin["timezone_profile"]

    scope_line = " · ".join(active_pills) if active_pills else "Gesamter Datensatz"
    lines: list[str] = [
        "# Bot Detector — Automatisches Lage- & Herkunfts-Briefing",
        "",
        f"**Filter-Umfang:** {scope_line}  ",
        f"**Risikoeinstufung:** {summary['risk_level']} · **Daten-Konfidenz:** {summary['confidence_level']}",
        "",
        "## 1. Zentrale Rückschlüsse (Executive Findings)",
        "",
        *(f"- {finding}" for finding in summary["key_findings"]),
        "",
        "## 2. Herkunft der Netzwerke (Multi-Indikator-Analyse)",
        "",
        f"- **Zusammenfassung:** {origin['origin_summary']}",
        f"- **Geo-Abdeckung:** {geo_cov['with_country']} von {geo_cov['total']} Accounts ({geo_cov['coverage_pct']:.1f} %) über {geo_cov['countries_count']} Länder.",
        f"- **Zeitzonen-Korridor (UTC):** {tz['plausible_corridor']}",
        *(f"- **Plausibilitäts-Hinweis:** {disc}" for disc in tz["geo_time_discrepancies"]),
    ]
    _append_hotspot_table(lines, origin["country_hotspots"])
    _append_goals_section(lines, briefing["goals"])
    _append_narratives_and_trends_section(lines, briefing.get("narratives") or {}, briefing.get("trends") or {})
    lines.extend(["", "---", f"*{METHODOLOGY_DISCLAIMER}*", ""])
    return "\n".join(lines)


def _append_narratives_and_trends_section(
    lines: list[str],
    narratives: Mapping[str, Any],
    trends: Mapping[str, Any],
) -> None:
    conflicts = narratives.get("conflict_breakdown") or []
    active_narrs = narratives.get("active_narratives") or []
    if not conflicts and not active_narrs and not trends.get("days_covered"):
        return

    lines.extend(["", "## 4. Themenfelder, aktive Narrative & Verlauf", ""])
    if trends.get("days_covered"):
        lines.append(
            f"- **Aktivitätstrend ({trends['days_covered']} Tage):** {trends['direction']} "
            f"(Delta: {trends['delta_pp']:+.1f} Pp., Peak-Tag: {trends.get('peak_day') or '-'})"
        )
    if conflicts:
        lines.extend(["", "| Themen-/Konfliktfeld | Accounts | Verdächtig | Bot-Anteil |", "|---|---:|---:|---:|"])
        for row in conflicts[:6]:
            lines.append(
                f"| {row['topic']} | {row['accounts']} | {row['suspicious']} | {row['bot_rate_pct']:.1f} % |"
            )
    if active_narrs:
        lines.extend(["", "### Aktive Narrative (PII-freie Schlüsselbegriffe)", ""])
        for n in active_narrs[:6]:
            lines.append(
                f"- **{n['label']}** ({n['conflict_topic']} · {n['platform'].upper()}): "
                f"{n['accounts']} Accounts / {n['posts']} Posts"
            )
