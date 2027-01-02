"""Botnet motive classification, target ranking, hashtag/domain extraction, and domain defanging."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import urlparse

from core.constants import (
    BOT_TYPE_CAMPAIGN,
    BOT_TYPE_CLICKBAIT,
    BOT_TYPE_CRYPTO_SPAM,
    BOT_TYPE_ENGAGEMENT,
    SUSPICIOUS_TLDS,
    URL_SHORTENERS,
    normalize_bot_type,
)
from core.text import strip_trailing_video_id

_REDIRECT_HOSTS: frozenset[str] = URL_SHORTENERS | {"t.me"}

_MOTIVE_DEFS: tuple[tuple[str, str, str, str], ...] = (
    (
        "crypto_scam",
        "Finanz-/Krypto-Scam & Phishing",
        "Verdächtige Links, Scam-CTAs, Telegram/WhatsApp-Umleitungen oder betrügerische Antwortketten.",
        "#EF4444",
    ),
    (
        "narrative_astroturfing",
        "Narrativ-Steuerung & Astroturfing",
        "Koordinierte Text-/Narrativ-Cluster, Sync-Bursts oder zielübergreifende Kampagnen ohne Scam-URL.",
        "#F59E0B",
    ),
    (
        "clickbait_hijacking",
        "Reichweiten-Hijacking & Clickbait",
        "Hashtag-Hijacking/-Stuffing und Traffic-Umleitung über auffällige Links.",
        "#FB923C",
    ),
    (
        "engagement_farming",
        "Engagement- & Reichweiten-Farming",
        "Künstliche Interaktionsmuster, auffällige Follow-Ratios oder koordinierte Antworten.",
        "#A78BFA",
    ),
    (
        "sleeper_infra",
        "Infrastruktur- & Schläfer-Bestand",
        "Junge Wegwerf-Kanäle, gealterte Sleeper-Accounts oder Minimal-Karma-Profile im Aufbau.",
        "#38BDF8",
    ),
)

_SCAM_SIGNALS = frozenset({"suspicious_url_or_scam_cta", "scam_reply_chain"})
_NARRATIVE_SIGNALS = frozenset(
    {
        "narrative_cluster_coordination",
        "text_cluster_coordination",
        "cross_target_coactivity",
        "cross_target_duplicate",
        "rapid_upload_swarm",
        "temporal_sync_burst",
        "sync_burst",
    }
)
_CLICKBAIT_SIGNALS = frozenset({"hashtag_hijacking", "moderate_hashtag_hijacking", "hashtag_stuffing"})
_ENGAGEMENT_SIGNALS = frozenset({"suspicious_follow_ratio", "reddit_reply_chain", "regular_posting_cadence"})


def defang_domain(domain: str) -> str:
    """Defang a domain (e.g. ``example.xyz`` -> ``example[.]xyz``) so links are never clickable."""
    clean = str(domain or "").strip().lower()
    if clean.startswith("www."):
        clean = clean[4:]
    return clean.replace(".", "[.]")


def extract_url_host(raw_url: str) -> str:
    """Extract normalized host from full or schemaless URLs (e.g. ``t.me/drop`` -> ``t.me``)."""
    text = str(raw_url or "").strip()
    if not text:
        return ""
    candidate = text if "://" in text else f"https://{text}"
    try:
        parsed = urlparse(candidate)
    except ValueError:
        return ""
    host = (parsed.hostname or "").lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    return host if "." in host else ""


def classify_account_motive(account: Mapping[str, Any], signals: set[str]) -> str:
    """Assign one primary OSINT motive category to a suspicious account."""
    bot_type = normalize_bot_type(account.get("bot_type"))
    if bot_type == BOT_TYPE_CRYPTO_SPAM or bool(signals & _SCAM_SIGNALS):
        return "crypto_scam"
    if bot_type == BOT_TYPE_CAMPAIGN or bool(signals & _NARRATIVE_SIGNALS):
        return "narrative_astroturfing"
    if bot_type == BOT_TYPE_CLICKBAIT or bool(signals & _CLICKBAIT_SIGNALS):
        return "clickbait_hijacking"
    if bot_type == BOT_TYPE_ENGAGEMENT or bool(signals & _ENGAGEMENT_SIGNALS):
        return "engagement_farming"
    return "sleeper_infra"


def _aggregate_motives(
    suspicious_accounts: Sequence[Mapping[str, Any]],
    signal_map: Mapping[str, set[str]],
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    counts: Counter[str] = Counter(
        classify_account_motive(acc, signal_map.get(str(acc.get("account_id") or ""), set()))
        for acc in suspicious_accounts
    )
    susp_total = len(suspicious_accounts)
    motives: list[dict[str, Any]] = [
        {
            "key": key,
            "label": label,
            "description": desc,
            "count": counts[key],
            "share_pct": round(counts[key] / susp_total * 100.0, 1) if susp_total else 0.0,
            "color": color,
        }
        for key, label, desc, color in _MOTIVE_DEFS
    ]
    motives.sort(key=lambda m: (-int(m["count"]), str(m["label"])))
    dominant = motives[0] if (motives and int(motives[0]["count"]) > 0) else None
    return motives, dominant


def _collect_post_artifacts(
    posts: Sequence[Mapping[str, Any]],
    scoped_account_ids: set[str],
    suspicious_ids: set[str],
) -> tuple[dict[str, set[str]], dict[str, str], dict[str, set[str]], Counter[str], Counter[str]]:
    ctx_accounts: dict[str, set[str]] = defaultdict(set)
    ctx_platform: dict[str, str] = {}
    susp_contexts_by_acc: dict[str, set[str]] = defaultdict(set)
    hashtag_counter: Counter[str] = Counter()
    domain_counter: Counter[str] = Counter()

    for post in posts:
        aid = str(post.get("account_id") or "")
        if aid not in scoped_account_ids:
            continue
        ctx = str(post.get("target_context") or "").strip()
        if ctx:
            ctx_accounts[ctx].add(aid)
            ctx_platform.setdefault(ctx, str(post.get("platform") or "").lower())
        if aid not in suspicious_ids:
            continue
        if ctx:
            susp_contexts_by_acc[aid].add(ctx)
        _accumulate_post_tags_and_domains(post, hashtag_counter, domain_counter)

    return ctx_accounts, ctx_platform, susp_contexts_by_acc, hashtag_counter, domain_counter


def _accumulate_post_tags_and_domains(
    post: Mapping[str, Any],
    hashtag_counter: Counter[str],
    domain_counter: Counter[str],
) -> None:
    for tag in post.get("hashtags") or []:
        clean = str(tag).strip().lstrip("#").lower()
        if clean:
            hashtag_counter[f"#{clean}"] += 1
    for raw_url in post.get("urls") or []:
        host = extract_url_host(str(raw_url))
        if host:
            domain_counter[host] += 1


def _rank_targeted_contexts(
    ctx_accounts: Mapping[str, set[str]],
    ctx_platform: Mapping[str, str],
    acc_score_by_id: Mapping[str, float],
    campaigns: Sequence[Mapping[str, Any]],
    context_labels: Mapping[str, str],
    suspicious_cutoff: float,
    high_risk_cutoff: float,
) -> list[dict[str, Any]]:
    camp_by_ctx: Counter[str] = Counter(str(c.get("target_context") or "") for c in campaigns)
    targets: list[dict[str, Any]] = []
    for ctx, acc_ids in ctx_accounts.items():
        susp_c = sum(1 for aid in acc_ids if acc_score_by_id.get(aid, 0.0) >= suspicious_cutoff)
        if susp_c == 0:
            continue
        total_c = len(acc_ids)
        high_c = sum(1 for aid in acc_ids if acc_score_by_id.get(aid, 0.0) >= high_risk_cutoff)
        targets.append(
            {
                "target_context": ctx,
                "label": strip_trailing_video_id(context_labels.get(ctx, ctx)),
                "platform": ctx_platform.get(ctx, ""),
                "accounts": total_c,
                "suspicious": susp_c,
                "high_risk": high_c,
                "bot_rate_pct": round(susp_c / total_c * 100.0, 1) if total_c else 0.0,
                "campaigns": camp_by_ctx.get(ctx, 0),
            }
        )
    targets.sort(key=lambda t: (-t["suspicious"], -t["bot_rate_pct"], -t["campaigns"]))
    return targets[:8]


def _build_goals_summary(
    dominant_motive: Mapping[str, Any] | None,
    top_targets: Sequence[Mapping[str, Any]],
    cross_target_accounts: int,
    susp_total: int,
) -> str:
    if not dominant_motive or susp_total == 0:
        return "Im aktuellen Filter sind keine auffälligen Accounts enthalten, sodass keine Ziel- oder Motivmuster vorliegen."

    parts = [
        f"Dominantes Zielmuster ist **{dominant_motive['label']}** "
        f"({dominant_motive['count']} von {susp_total} auffälligen Accounts, {dominant_motive['share_pct']:.1f} %)."
    ]
    if top_targets:
        top_t = top_targets[0]
        parts.append(
            f"Am stärksten im Fokus steht **{top_t['label']}** "
            f"({top_t['suspicious']} auffällige Accounts, Bot-Anteil {top_t['bot_rate_pct']:.1f} %)."
        )
    if cross_target_accounts > 0:
        parts.append(
            f"**{cross_target_accounts}** auffällige Accounts agieren zielübergreifend über mehrere Kontexte hinweg."
        )
    return " ".join(parts)


def compute_goals_and_targets(
    accounts: Sequence[Mapping[str, Any]],
    suspicious_accounts: Sequence[Mapping[str, Any]],
    posts: Sequence[Mapping[str, Any]],
    campaigns: Sequence[Mapping[str, Any]],
    signal_map: Mapping[str, set[str]],
    context_labels: Mapping[str, str],
    suspicious_cutoff: float,
    high_risk_cutoff: float,
) -> dict[str, Any]:
    """Compute motive distribution, targeted contexts, cross-target reach, hashtags, and defanged domains."""
    acc_score_by_id = {str(a.get("account_id") or ""): float(a.get("bot_score") or 0.0) for a in accounts}
    suspicious_ids = {str(a.get("account_id") or "") for a in suspicious_accounts}

    motives, dominant_motive = _aggregate_motives(suspicious_accounts, signal_map)
    ctx_accounts, ctx_platform, susp_ctx_by_acc, hashtag_counter, domain_counter = _collect_post_artifacts(
        posts, set(acc_score_by_id), suspicious_ids
    )
    top_targets = _rank_targeted_contexts(
        ctx_accounts, ctx_platform, acc_score_by_id, campaigns, context_labels, suspicious_cutoff, high_risk_cutoff
    )
    cross_target_accounts = sum(
        1
        for aid in suspicious_ids
        if len(susp_ctx_by_acc.get(aid, ())) >= 2
        or "cross_target_coactivity" in signal_map.get(aid, set())
    )
    top_domains = [
        {
            "domain": defang_domain(dom),
            "count": cnt,
            "is_suspicious_tld": any(dom.endswith(tld) for tld in SUSPICIOUS_TLDS) or dom in _REDIRECT_HOSTS,
        }
        for dom, cnt in domain_counter.most_common(10)
    ]

    return {
        "motives": motives,
        "dominant_motive": dominant_motive,
        "top_targets": top_targets,
        "cross_target_accounts": cross_target_accounts,
        "top_hashtags": hashtag_counter.most_common(10),
        "top_domains": top_domains,
        "goals_summary": _build_goals_summary(
            dominant_motive, top_targets, cross_target_accounts, len(suspicious_accounts)
        ),
    }
