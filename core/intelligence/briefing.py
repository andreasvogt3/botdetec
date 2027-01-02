"""Executive intelligence briefing assembly: risk level, tactics, infrastructure, and key findings."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

from core.constants import RISK_CRITICAL_THRESHOLD, RISK_WARNING_THRESHOLD, SIGNAL_LABELS

from .goals import compute_goals_and_targets
from .origin import (
    build_origin_summary,
    compute_campaign_geo_profiles,
    compute_country_hotspots,
    compute_creation_cohorts,
    compute_language_signals,
    compute_timezone_profile,
)
from .trends import compute_conflict_and_narrative_insights, compute_daily_trends

_PLATFORM_DISPLAY: dict[str, str] = {"youtube": "YouTube", "x": "X", "reddit": "Reddit"}


def _account_signal_names(account: Mapping[str, Any]) -> set[str]:
    indicators = account.get("indicators") or {}
    if not isinstance(indicators, Mapping):
        return set()
    return {
        str(sig["name"])
        for sig in (indicators.get("signals") or [])
        if isinstance(sig, Mapping) and sig.get("name")
    }


def _compute_platform_breakdown(
    accounts: Sequence[Mapping[str, Any]],
    suspicious_cutoff: float,
    high_risk_cutoff: float,
) -> list[dict[str, Any]]:
    by_plat: dict[str, list[float]] = defaultdict(list)
    for acc in accounts:
        by_plat[str(acc.get("platform") or "unknown").lower()].append(float(acc.get("bot_score") or 0.0))

    rows: list[dict[str, Any]] = [
        {
            "platform": plat,
            "label": _PLATFORM_DISPLAY.get(plat, plat.upper()),
            "accounts": len(scores),
            "suspicious": (susp := sum(1 for s in scores if s >= suspicious_cutoff)),
            "high_risk": sum(1 for s in scores if s >= high_risk_cutoff),
            "bot_rate_pct": round(susp / len(scores) * 100.0, 1) if scores else 0.0,
            "avg_score": round(sum(scores) / len(scores), 1) if scores else 0.0,
        }
        for plat, scores in by_plat.items()
    ]
    rows.sort(key=lambda r: (-float(r["bot_rate_pct"]), -int(r["suspicious"]), str(r["platform"])))
    return rows


def _is_young_account(acc: Mapping[str, Any], sigs: set[str], *, days_limit: float, flag: str) -> bool:
    age = acc.get("account_age_days")
    if age is not None:
        return float(age) < days_limit
    return flag in sigs


def _classify_infra_pattern(total: int, young_cnt: int, burner_cnt: int, sleeper_cnt: int, no_sleep_cnt: int) -> str:
    if total == 0:
        return "Keine auffällige Account-Infrastruktur"
    if (young_cnt + burner_cnt) / total >= 0.45:
        return "Überwiegend junge Wegwerf-/Burner-Accounts"
    if sleeper_cnt / total >= 0.35:
        return "Gealterte Sleeper-Account-Struktur"
    if no_sleep_cnt / total >= 0.25:
        return "Daueraktive Automatisierungs-Accounts (24/7)"
    return "Gemischte Account-Infrastruktur"


def _compute_infrastructure_stats(
    suspicious_accounts: Sequence[Mapping[str, Any]],
    signal_map: Mapping[str, set[str]],
) -> dict[str, Any]:
    counts = Counter(
        {
            "young": 0,
            "very_young": 0,
            "sleeper": 0,
            "burner": 0,
            "no_sleep": 0,
            "ml_anomaly": 0,
            "fp_capped": 0,
        }
    )
    for acc in suspicious_accounts:
        sigs = signal_map.get(str(acc.get("account_id") or ""), set())
        raw_indicators = acc.get("indicators")
        indicators: Mapping[str, Any] = raw_indicators if isinstance(raw_indicators, Mapping) else {}
        counts["very_young"] += int(_is_young_account(acc, sigs, days_limit=14.0, flag="very_young_account"))
        counts["young"] += int(
            _is_young_account(acc, sigs, days_limit=30.0, flag="young_account")
            or "very_young_account" in sigs
        )
        counts["sleeper"] += int("reddit_sleeper_account" in sigs)
        counts["burner"] += int(bool(sigs & {"yt_burner_channel", "yt_zero_videos_hidden_subs"}))
        counts["no_sleep"] += int("no_sleep_window_24h" in sigs)
        counts["ml_anomaly"] += int(bool((indicators.get("ml_calibrator") or {}).get("is_anomaly")))
        counts["fp_capped"] += int(bool(indicators.get("false_positive_cap_applied")))

    return {
        "young_count": counts["young"],
        "very_young_count": counts["very_young"],
        "sleeper_count": counts["sleeper"],
        "burner_count": counts["burner"],
        "no_sleep_count": counts["no_sleep"],
        "ml_anomaly_count": counts["ml_anomaly"],
        "fp_capped_count": counts["fp_capped"],
        "dominant_pattern": _classify_infra_pattern(
            len(suspicious_accounts), counts["young"], counts["burner"], counts["sleeper"], counts["no_sleep"]
        ),
    }


def _determine_risk_level(
    suspicious_rate_pct: float,
    high_risk_rate_pct: float,
    campaigns_count: int,
) -> tuple[str, str]:
    if high_risk_rate_pct >= 20.0 or suspicious_rate_pct >= 45.0:
        return "KRITISCH", "crit"
    if high_risk_rate_pct >= 8.0 or suspicious_rate_pct >= 20.0 or campaigns_count >= 3:
        return "ERHÖHT", "warn"
    if suspicious_rate_pct >= 8.0 or campaigns_count >= 1:
        return "MODERAT", "warn"
    return "NIEDRIG", "safe"


def _determine_overall_confidence(total_accounts: int, total_posts: int) -> str:
    if total_accounts >= 100 and total_posts >= 150:
        return "Hoch"
    if total_accounts >= 25 and total_posts >= 30:
        return "Mittel"
    return "Gering"


def _format_campaign_clause(campaigns_count: int, campaign_coverage_pct: float) -> str:
    if campaigns_count > 0 and campaign_coverage_pct >= 30.0:
        return (
            f"{campaign_coverage_pct:.0f} % der auffälligen Accounts sind in {campaigns_count} koordinierten "
            "Kampagnen vernetzt — das spricht für organisierte Strukturen statt isoliertem Einzel-Spam."
        )
    if campaigns_count > 0:
        return f"{campaigns_count} koordinierte Kampagne(n) erkannt ({campaign_coverage_pct:.0f} % der auffälligen Accounts)."
    return "Aktuell wurden keine verbundenen Kampagnen-Cluster erkannt (eher vereinzelte Auffälligkeiten)."


def _build_key_findings(
    *,
    total_accounts: int,
    suspicious_count: int,
    high_risk_count: int,
    suspicious_rate_pct: float,
    campaigns_count: int,
    campaign_coverage_pct: float,
    platform_breakdown: Sequence[Mapping[str, Any]],
    top_signals: Sequence[tuple[str, int, float]],
    infrastructure: Mapping[str, Any],
    origin_summary: str,
    goals_summary: str,
) -> list[str]:
    if total_accounts == 0:
        return ["Keine Accounts im aktiven Filter vorhanden."]
    if suspicious_count == 0:
        return [
            f"Alle {total_accounts} gefilterten Accounts liegen unterhalb der Auffälligkeits-Schwelle "
            f"({int(RISK_WARNING_THRESHOLD)}). Aktuell zeigen sich keine Anzeichen koordinierter Bot-Aktivität."
        ]

    findings: list[str] = [
        f"**Belastungslage:** {suspicious_count} von {total_accounts} Accounts ({suspicious_rate_pct:.1f} %) sind "
        f"auffällig (davon {high_risk_count} hochverdächtig >= {int(RISK_CRITICAL_THRESHOLD)}). "
        + _format_campaign_clause(campaigns_count, campaign_coverage_pct)
    ]
    if len(platform_breakdown) >= 2:
        worst = platform_breakdown[0]
        findings.append(
            f"**Plattform-Hotspot:** {worst['label']} weist die höchste Auffälligkeitsrate auf "
            f"({worst['bot_rate_pct']:.1f} % bzw. {worst['suspicious']}/{worst['accounts']} Accounts, Ø Score {worst['avg_score']:.1f})."
        )
    if top_signals:
        sig_txt = ", ".join(f"{SIGNAL_LABELS.get(k, k)} ({pct:.0f} %)" for k, _, pct in top_signals[:3])
        findings.append(
            f"**Dominante Taktiken & Infrastruktur:** Häufigste Auslöser sind {sig_txt}. "
            f"Infrastruktur-Profil: {infrastructure['dominant_pattern']}."
        )
    findings.append(f"**Herkunfts-Indizien:** {origin_summary}")
    findings.append(f"**Ziele & Motive:** {goals_summary}")
    return findings


def _count_campaign_members(campaigns: Sequence[Mapping[str, Any]], suspicious_ids: set[str]) -> int:
    members = {
        str(aid)
        for camp in campaigns
        for aid in (camp.get("account_ids") or [])
        if str(aid) in suspicious_ids
    }
    return len(members)


def _extract_signal_summary(
    suspicious_accounts: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, set[str]], list[tuple[str, int, float]]]:
    signal_map = {str(a.get("account_id") or ""): _account_signal_names(a) for a in suspicious_accounts}
    signal_counter = Counter(sig for sigs in signal_map.values() for sig in sigs)
    susp_count = len(suspicious_accounts)
    top_signals = [
        (key, cnt, round(cnt / susp_count * 100.0, 1) if susp_count else 0.0)
        for key, cnt in signal_counter.most_common(6)
    ]
    return signal_map, top_signals


def _compute_score_totals(
    accounts: Sequence[Mapping[str, Any]],
    suspicious_cutoff: float,
    high_risk_cutoff: float,
) -> tuple[list[Mapping[str, Any]], int, float, float, float]:
    total = len(accounts)
    suspicious = [a for a in accounts if float(a.get("bot_score") or 0.0) >= suspicious_cutoff]
    high_risk = sum(1 for a in suspicious if float(a.get("bot_score") or 0.0) >= high_risk_cutoff)
    avg_score = round(sum(float(a.get("bot_score") or 0.0) for a in accounts) / total, 1) if total else 0.0
    susp_rate = round(len(suspicious) / total * 100.0, 1) if total else 0.0
    high_rate = round(high_risk / total * 100.0, 1) if total else 0.0
    return suspicious, high_risk, avg_score, susp_rate, high_rate


def build_dataset_intelligence(
    accounts: Sequence[Mapping[str, Any]],
    posts: Sequence[Mapping[str, Any]],
    campaigns: Sequence[Mapping[str, Any]],
    *,
    context_labels: Mapping[str, str] | None = None,
    suspicious_cutoff: float = RISK_WARNING_THRESHOLD,
    high_risk_cutoff: float = RISK_CRITICAL_THRESHOLD,
) -> dict[str, Any]:
    """Compute a complete, deterministic OSINT intelligence briefing for the scoped dataset."""
    ctx_labels = context_labels or {}
    total_accounts = len(accounts)
    accounts_by_id = {str(a.get("account_id") or ""): a for a in accounts}
    suspicious_accounts, high_risk_count, avg_score, suspicious_rate_pct, high_risk_rate_pct = (
        _compute_score_totals(accounts, suspicious_cutoff, high_risk_cutoff)
    )
    suspicious_count = len(suspicious_accounts)
    suspicious_ids = {str(a.get("account_id") or "") for a in suspicious_accounts}
    signal_map, top_signals = _extract_signal_summary(suspicious_accounts)

    campaign_member_count = _count_campaign_members(campaigns, suspicious_ids)
    campaign_coverage_pct = round(campaign_member_count / suspicious_count * 100.0, 1) if suspicious_count else 0.0
    platform_breakdown = _compute_platform_breakdown(accounts, suspicious_cutoff, high_risk_cutoff)
    infrastructure = _compute_infrastructure_stats(suspicious_accounts, signal_map)

    hotspots, geo_coverage = compute_country_hotspots(accounts, suspicious_cutoff, high_risk_cutoff)
    tz_profile = compute_timezone_profile(posts, suspicious_ids, hotspots, infrastructure["no_sleep_count"])
    lang_signals = compute_language_signals(posts, suspicious_ids, signal_map)
    cohorts = compute_creation_cohorts(accounts, suspicious_cutoff)
    campaign_geo = compute_campaign_geo_profiles(campaigns, accounts_by_id, ctx_labels)
    origin_summary, origin_confidence = build_origin_summary(hotspots, geo_coverage, tz_profile, lang_signals)

    goals = compute_goals_and_targets(
        accounts, suspicious_accounts, posts, campaigns, signal_map, ctx_labels, suspicious_cutoff, high_risk_cutoff
    )
    trends = compute_daily_trends(posts, accounts_by_id, suspicious_cutoff)
    narratives = compute_conflict_and_narrative_insights(
        posts,
        campaigns,
        accounts_by_id,
        ctx_labels,
        suspicious_cutoff,
        high_risk_cutoff=high_risk_cutoff,
        signal_map=signal_map,
    )
    risk_level, risk_severity = _determine_risk_level(suspicious_rate_pct, high_risk_rate_pct, len(campaigns))

    key_findings = _build_key_findings(
        total_accounts=total_accounts,
        suspicious_count=suspicious_count,
        high_risk_count=high_risk_count,
        suspicious_rate_pct=suspicious_rate_pct,
        campaigns_count=len(campaigns),
        campaign_coverage_pct=campaign_coverage_pct,
        platform_breakdown=platform_breakdown,
        top_signals=top_signals,
        infrastructure=infrastructure,
        origin_summary=origin_summary,
        goals_summary=goals["goals_summary"],
    )
    if suspicious_count > 0:
        _append_conflict_and_trend_finding(key_findings, narratives, trends)

    return {
        "summary": {
            "total_accounts": total_accounts,
            "suspicious_count": suspicious_count,
            "high_risk_count": high_risk_count,
            "suspicious_rate_pct": suspicious_rate_pct,
            "high_risk_rate_pct": high_risk_rate_pct,
            "avg_score": avg_score,
            "total_posts": len(posts),
            "campaigns_count": len(campaigns),
            "campaign_member_count": campaign_member_count,
            "campaign_coverage_pct": campaign_coverage_pct,
            "risk_level": risk_level,
            "risk_severity": risk_severity,
            "confidence_level": _determine_overall_confidence(total_accounts, len(posts)),
            "platform_breakdown": platform_breakdown,
            "top_signals": top_signals,
            "infrastructure": infrastructure,
            "key_findings": key_findings,
        },
        "origin": {
            "geo_coverage": geo_coverage,
            "country_hotspots": hotspots,
            "timezone_profile": tz_profile,
            "language_signals": lang_signals,
            "creation_cohorts": cohorts,
            "campaign_geo_profiles": campaign_geo,
            "origin_confidence": origin_confidence,
            "origin_summary": origin_summary,
        },
        "goals": goals,
        "trends": trends,
        "narratives": narratives,
    }


def _append_conflict_and_trend_finding(
    findings: list[str],
    narratives: Mapping[str, Any],
    trends: Mapping[str, Any],
) -> None:
    dom_conflict = narratives.get("dominant_conflict")
    parts: list[str] = []
    if dom_conflict and dom_conflict["topic"] != "Sonstiges":
        parts.append(
            f"Themen-Hotspot ist **{dom_conflict['topic']}** "
            f"({dom_conflict['suspicious']} auffällige Accounts, Bot-Anteil {dom_conflict['bot_rate_pct']:.1f} %)."
        )
    if trends["direction"] != "Unzureichende Historie":
        sign = "+" if trends["delta_pp"] > 0 else ""
        parts.append(
            f"Aktivitätstrend: **{trends['direction']}** ({sign}{trends['delta_pp']:.1f} Pp. vs. Vorperiode)."
        )
    if parts:
        findings.append("**Themenfokus & Verlauf:** " + " ".join(parts))
