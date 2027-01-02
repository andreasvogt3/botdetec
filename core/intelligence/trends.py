"""Temporal trend aggregation, conflict-topic breakdown, and PII-free active narrative extraction."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from core.constants import RISK_CRITICAL_THRESHOLD
from core.text import parse_iso_datetime, strip_trailing_video_id
from core.text_signals import (
    CONFLICT_TOPIC_GROUPS,
    classify_conflict_topic,
    extract_topic_keywords,
    is_geopolitical_conflict,
    normalize_conflict_topic,
)

from .goals import classify_account_motive
from .origin import extract_country_iso2

_PLAT_ORDER: tuple[str, ...] = ("youtube", "x", "reddit")
_PLAT_META: dict[str, tuple[str, str, str]] = {
    "youtube": ("YouTube", "#38BDF8", "rgba(56, 189, 248, 0.34)"),
    "x": ("X", "#A78BFA", "rgba(167, 139, 250, 0.34)"),
    "reddit": ("Reddit", "#F472B6", "rgba(244, 114, 182, 0.34)"),
}
_MOTIVE_SHORT: dict[str, tuple[str, str]] = {
    "crypto_scam": ("Krypto-Scam", "#EF4444"),
    "narrative_astroturfing": ("Astroturfing", "#F59E0B"),
    "clickbait_hijacking": ("Clickbait", "#FB923C"),
    "engagement_farming": ("Engagement", "#A78BFA"),
    "sleeper_infra": ("Schläfer-Infra", "#38BDF8"),
}
_MIDDLE_COLORS: tuple[str, ...] = ("#38BDF8", "#F59E0B", "#A78BFA", "#EF4444", "#14B8A6", "#F472B6")


def _fast_day_key(raw_ts: Any) -> str:
    """Extract UTC YYYY-MM-DD quickly from datetime or ISO-8601 string with offset handling."""
    if raw_ts is None:
        return ""
    if isinstance(raw_ts, datetime):
        dt_utc = raw_ts.astimezone(timezone.utc) if raw_ts.tzinfo is not None else raw_ts
        return f"{dt_utc.year:04d}-{dt_utc.month:02d}-{dt_utc.day:02d}"
    if isinstance(raw_ts, str):
        s = raw_ts.strip()
        if (
            len(s) >= 10
            and s[4] == "-"
            and s[7] == "-"
            and s[:4].isdigit()
            and s[5:7].isdigit()
            and s[8:10].isdigit()
            and 1 <= int(s[5:7]) <= 12
            and 1 <= int(s[8:10]) <= 31
            and (len(s) == 10 or s.endswith(("Z", "z", "+00:00", "-00:00")))
        ):
            return s[:10]
    dt = parse_iso_datetime(raw_ts)
    return f"{dt.year:04d}-{dt.month:02d}-{dt.day:02d}" if dt is not None else ""


def compute_daily_trends(
    posts: Sequence[Mapping[str, Any]],
    accounts_by_id: Mapping[str, Mapping[str, Any]],
    suspicious_cutoff: float,
) -> dict[str, Any]:
    """Compute a daily time series of total vs. suspicious activity and trend direction."""
    by_day: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"total_posts": 0, "suspicious_posts": 0, "suspicious_accounts": set()}
    )

    for post in posts:
        day_key = _fast_day_key(post.get("published_at"))
        if not day_key:
            continue
        aid = str(post.get("account_id") or "")
        score = float((accounts_by_id.get(aid) or {}).get("bot_score") or 0.0)
        bucket = by_day[day_key]
        bucket["total_posts"] += 1
        if score >= suspicious_cutoff:
            bucket["suspicious_posts"] += 1
            bucket["suspicious_accounts"].add(aid)

    days = sorted(by_day.keys())[-30:]
    rows = [
        {
            "date": day,
            "total_posts": by_day[day]["total_posts"],
            "suspicious_posts": by_day[day]["suspicious_posts"],
            "suspicious_accounts": len(by_day[day]["suspicious_accounts"]),
            "suspicious_share_pct": round(
                by_day[day]["suspicious_posts"] / by_day[day]["total_posts"] * 100.0, 1
            )
            if by_day[day]["total_posts"]
            else 0.0,
        }
        for day in days
    ]

    direction, delta_pp = _compute_trend_direction(rows)
    peak_day = max(rows, key=lambda r: (r["suspicious_posts"], r["suspicious_share_pct"])) if rows else None
    return {
        "daily_rows": rows,
        "days_covered": len(rows),
        "direction": direction,
        "delta_pp": delta_pp,
        "peak_day": peak_day["date"] if peak_day and peak_day["suspicious_posts"] > 0 else None,
        "peak_suspicious_posts": peak_day["suspicious_posts"] if peak_day else 0,
    }


def _compute_trend_direction(rows: Sequence[Mapping[str, Any]]) -> tuple[str, float]:
    """Compare suspicious post share in the recent half vs. prior half of the observed window."""
    if len(rows) < 4:
        return "Unzureichende Historie", 0.0
    mid = len(rows) // 2
    earlier = rows[:mid]
    recent = rows[mid:]
    earlier_tot = sum(int(r["total_posts"]) for r in earlier)
    recent_tot = sum(int(r["total_posts"]) for r in recent)
    if earlier_tot < 5 or recent_tot < 5:
        return "Unzureichende Historie", 0.0

    early_rate = sum(int(r["suspicious_posts"]) for r in earlier) / earlier_tot * 100.0
    recent_rate = sum(int(r["suspicious_posts"]) for r in recent) / recent_tot * 100.0
    delta = round(recent_rate - early_rate, 1)
    if delta >= 2.5:
        return "Steigend", delta
    if delta <= -2.5:
        return "Fallend", delta
    return "Stabil", delta


def _infer_post_conflict_topic(
    post: Mapping[str, Any],
    context_labels: Mapping[str, str],
    *,
    ctx_cache: dict[tuple[str, str], str] | None = None,
) -> str:
    nlp = post.get("nlp_metrics")
    if isinstance(nlp, Mapping):
        stored_topic = nlp.get("conflict_topic")
        if stored_topic:
            return normalize_conflict_topic(str(stored_topic))
    ctx = str(post.get("target_context") or "")
    text = str(post.get("text") or "")
    hashtags = post.get("hashtags") or ()

    raw_meta = post.get("raw_metadata")
    if isinstance(raw_meta, Mapping):
        meta_key = (
            f"{raw_meta.get('video_title') or ''}|"
            f"{raw_meta.get('post_title') or ''}|"
            f"{raw_meta.get('source_channel_title') or ''}|"
            f"{raw_meta.get('subreddit') or ''}"
        )
    else:
        meta_key = ""

    # Fast-path memoization when text and hashtags are empty (e.g. privacy mode / standard comments)
    if ctx_cache is not None and not text and not hashtags:
        cache_key = (ctx, meta_key)
        cached = ctx_cache.get(cache_key)
        if cached is not None:
            return cached
        hints_str = f"{context_labels.get(ctx, ctx)} {meta_key.replace('|', ' ')}"
        resolved = classify_conflict_topic(hints_str, (), ())
        ctx_cache[cache_key] = resolved
        return resolved

    hints_str = f"{context_labels.get(ctx, ctx)} {meta_key.replace('|', ' ')}"
    return classify_conflict_topic(
        hints_str,
        [text] if text else (),
        list(hashtags) if hashtags else (),
    )


def _compute_topic_threat_score(
    bot_rate_pct: float,
    high_risk_count: int,
    suspicious_count: int,
    campaign_count: int,
) -> float:
    """Compute a deterministic 0–100 composite threat intensity score for a conflict topic."""
    if suspicious_count <= 0:
        return 0.0
    high_share_pct = (high_risk_count / suspicious_count) * 100.0
    raw = bot_rate_pct * 0.90 + high_share_pct * 0.35 + min(20.0, campaign_count * 5.0)
    return round(min(100.0, max(5.0, raw)), 1)


def _count_campaigns_per_topic(
    campaigns: Sequence[Mapping[str, Any]],
    context_labels: Mapping[str, str],
) -> tuple[Counter[str], dict[str, list[str]]]:
    """Count campaigns per conflict topic and gather stored campaign keywords per topic."""
    camp_counts: Counter[str] = Counter()
    topic_kws: dict[str, list[str]] = defaultdict(list)
    for camp in campaigns:
        sig = camp.get("coordination_signals") or {}
        raw_topic = str(sig.get("conflict_topic") or "").strip()
        if raw_topic:
            topic = normalize_conflict_topic(raw_topic)
        else:
            ctx = str(camp.get("target_context") or "")
            topic = classify_conflict_topic(context_labels.get(ctx, ctx), (), ())
        camp_counts[topic] += 1
        for kw in sig.get("topic_keywords") or ():
            clean = str(kw).strip()
            if clean and clean not in topic_kws[topic]:
                topic_kws[topic].append(clean)
    return camp_counts, topic_kws


def _build_conflict_platform_matrix(
    conflict_breakdown: Sequence[Mapping[str, Any]],
    observed_platforms: set[str],
) -> dict[str, Any]:
    """Assemble Conflict x Platform bot-rate matrix for heatmap visualization."""
    platforms = [p for p in _PLAT_ORDER if p in observed_platforms]
    if not platforms:
        return {"topics": [], "platforms": [], "rates": [], "suspicious": [], "accounts": []}

    top_rows = list(conflict_breakdown)[:7]
    topics = [str(r["topic"]) for r in top_rows]
    rates: list[list[float | None]] = []
    susp_grid: list[list[int]] = []
    acc_grid: list[list[int]] = []

    for row in top_rows:
        p_rates = row.get("platform_rates") or {}
        p_susp = row.get("platforms") or {}
        p_tot = row.get("platform_totals") or {}
        rates.append([float(p_rates[p]) if int(p_tot.get(p, 0)) > 0 else None for p in platforms])
        susp_grid.append([int(p_susp.get(p, 0)) for p in platforms])
        acc_grid.append([int(p_tot.get(p, 0)) for p in platforms])

    return {
        "topics": topics,
        "platforms": platforms,
        "rates": rates,
        "suspicious": susp_grid,
        "accounts": acc_grid,
    }


def _strip_platform_prefix(label: str) -> str:
    """Strip redundant leading 'YT · ' / 'RD · ' / 'X · ' tags from context titles."""
    cleaned = str(label or "").strip()
    for prefix in ("YT · ", "RD · ", "X · ", "YouTube · ", "Reddit · "):
        if cleaned.startswith(prefix):
            return cleaned[len(prefix) :].strip()
    return cleaned


def _truncate_clean(text: str, max_len: int = 40) -> str:
    """Truncate text cleanly at a word boundary with an ellipsis, avoiding trailing spaces."""
    cleaned = " ".join(str(text or "").split())
    if len(cleaned) <= max_len:
        return cleaned
    cut = cleaned[: max_len - 1].rsplit(" ", 1)[0].rstrip(" ,;:-–—«»\"'")
    if len(cut) < max_len // 2:
        cut = cleaned[: max_len - 1].rstrip(" ,;:-–—«»\"'")
    return f"{cut}…"


def _resolve_post_middle_label(
    post: Mapping[str, Any],
    context_labels: Mapping[str, str],
    topic: str,
) -> str:
    """Resolve a concise middle-tier narrative/topic label for Sankey flow aggregation."""
    if topic and topic != "Sonstiges":
        return _truncate_clean(topic, 30)
    nlp = post.get("nlp_metrics") or {}
    if isinstance(nlp, Mapping):
        kws = [str(k).strip() for k in (nlp.get("narrative_keywords") or ()) if len(str(k).strip()) >= 4]
        if kws:
            return _truncate_clean(_format_narrative_keywords(kws, limit=2), 30)
    ctx = str(post.get("target_context") or "")
    raw_lbl = _strip_platform_prefix(strip_trailing_video_id(context_labels.get(ctx, ctx)))
    return _truncate_clean(raw_lbl, 30) or "Sonstiges"


def _assemble_sankey_graph(
    plat_to_mid: Counter[tuple[str, str]],
    mid_to_mot: Counter[tuple[str, str]],
) -> dict[str, Any]:
    """Assemble node and link lists for the Platform -> Narrative/Topic -> Motive Sankey."""
    mid_totals: Counter[str] = Counter()
    for (_, mid_lbl), cnt in plat_to_mid.items():
        mid_totals[mid_lbl] += cnt
    top_mids = [lbl for lbl, _ in mid_totals.most_common(6)]
    top_mid_set = set(top_mids)
    active_plats = [p for p in _PLAT_ORDER if any(pl == p and m in top_mid_set for pl, m in plat_to_mid)]
    active_mots = [k for k in _MOTIVE_SHORT if any(m in top_mid_set and mk == k for m, mk in mid_to_mot)]

    nodes: list[dict[str, str]] = []
    plat_idx: dict[str, int] = {}
    for plat in active_plats:
        plat_idx[plat] = len(nodes)
        nodes.append({"label": _PLAT_META[plat][0], "group": "platform", "color": _PLAT_META[plat][1]})

    mid_idx: dict[str, int] = {}
    for idx, mid_lbl in enumerate(top_mids):
        mid_idx[mid_lbl] = len(nodes)
        nodes.append({"label": mid_lbl, "group": "narrative", "color": _MIDDLE_COLORS[idx % len(_MIDDLE_COLORS)]})

    mot_idx: dict[str, int] = {}
    for mot_key in active_mots:
        mot_idx[mot_key] = len(nodes)
        lbl, col = _MOTIVE_SHORT[mot_key]
        nodes.append({"label": lbl, "group": "motive", "color": col})

    links: list[dict[str, Any]] = [
        {"source": plat_idx[p], "target": mid_idx[m], "value": cnt, "color": _PLAT_META[p][2]}
        for (p, m), cnt in plat_to_mid.items()
        if p in plat_idx and m in mid_idx and cnt > 0
    ]
    links.extend(
        {"source": mid_idx[m], "target": mot_idx[mk], "value": cnt, "color": "rgba(148, 163, 184, 0.24)"}
        for (m, mk), cnt in mid_to_mot.items()
        if m in mid_idx and mk in mot_idx and cnt > 0
    )
    return {"nodes": nodes, "links": links}


def _build_narrative_sankey_flows(
    posts: Sequence[Mapping[str, Any]],
    accounts_by_id: Mapping[str, Mapping[str, Any]],
    context_labels: Mapping[str, str],
    post_topics: Mapping[int, str],
    suspicious_cutoff: float,
    signal_map: Mapping[str, set[str]],
) -> dict[str, Any]:
    """Build Platform -> Narrative/Topic -> Motive weighted flows for suspicious accounts."""
    plat_to_mid: Counter[tuple[str, str]] = Counter()
    mid_to_mot: Counter[tuple[str, str]] = Counter()
    seen_acc_mid: set[tuple[str, str]] = set()

    for idx, post in enumerate(posts):
        aid = str(post.get("account_id") or "")
        acc = accounts_by_id.get(aid)
        if not acc or float(acc.get("bot_score") or 0.0) < suspicious_cutoff:
            continue
        plat = str(post.get("platform") or acc.get("platform") or "").lower()
        if plat not in _PLAT_META:
            continue
        mid_lbl = _resolve_post_middle_label(post, context_labels, post_topics.get(idx, "Sonstiges"))
        if (aid, mid_lbl) in seen_acc_mid:
            continue
        seen_acc_mid.add((aid, mid_lbl))
        motive_key = classify_account_motive(acc, signal_map.get(aid, set()))
        plat_to_mid[(plat, mid_lbl)] += 1
        mid_to_mot[(mid_lbl, motive_key)] += 1

    if not plat_to_mid:
        return {"nodes": [], "links": []}
    return _assemble_sankey_graph(plat_to_mid, mid_to_mot)


def _accumulate_topic_post_metrics(
    posts: Sequence[Mapping[str, Any]],
    accounts_by_id: Mapping[str, Mapping[str, Any]],
    context_labels: Mapping[str, str],
    suspicious_cutoff: float,
    high_risk_cutoff: float,
) -> dict[str, Any]:
    """Single-pass post aggregation by conflict topic, platform, day, and hashtag."""
    topic_accounts: dict[str, set[str]] = defaultdict(set)
    topic_susp_accounts: dict[str, set[str]] = defaultdict(set)
    topic_high_accounts: dict[str, set[str]] = defaultdict(set)
    topic_plat_accounts: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    topic_plat_susp: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    topic_daily_susp: dict[str, Counter[str]] = defaultdict(Counter)
    topic_hashtags: dict[str, Counter[str]] = defaultdict(Counter)
    topic_origin_susp: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    topic_posts: Counter[str] = Counter()
    observed_platforms: set[str] = set()
    all_days: set[str] = set()
    post_topics: dict[int, str] = {}
    ctx_cache: dict[tuple[str, str], str] = {}

    for idx, post in enumerate(posts):
        aid = str(post.get("account_id") or "")
        acc = accounts_by_id.get(aid)
        if not acc:
            continue
        topic = _infer_post_conflict_topic(post, context_labels, ctx_cache=ctx_cache)
        post_topics[idx] = topic
        plat = str(post.get("platform") or acc.get("platform") or "").lower()
        score = float(acc.get("bot_score") or 0.0)

        topic_accounts[topic].add(aid)
        topic_posts[topic] += 1
        if plat in _PLAT_META:
            observed_platforms.add(plat)
            topic_plat_accounts[topic][plat].add(aid)

        day_key = _fast_day_key(post.get("published_at"))
        if day_key:
            all_days.add(day_key)

        if score >= suspicious_cutoff:
            topic_susp_accounts[topic].add(aid)
            iso2 = extract_country_iso2(acc)
            if iso2:
                topic_origin_susp[topic][iso2].add(aid)
            if plat in _PLAT_META:
                topic_plat_susp[topic][plat].add(aid)
            if day_key:
                topic_daily_susp[topic][day_key] += 1
            for tag in post.get("hashtags") or ():
                clean_tag = str(tag).strip().lstrip("#").lower()
                if clean_tag:
                    topic_hashtags[topic][clean_tag] += 1
        if score >= high_risk_cutoff:
            topic_high_accounts[topic].add(aid)

    return {
        "topic_accounts": topic_accounts,
        "topic_susp_accounts": topic_susp_accounts,
        "topic_high_accounts": topic_high_accounts,
        "topic_plat_accounts": topic_plat_accounts,
        "topic_plat_susp": topic_plat_susp,
        "topic_daily_susp": topic_daily_susp,
        "topic_hashtags": topic_hashtags,
        "topic_origin_susp": topic_origin_susp,
        "topic_posts": topic_posts,
        "observed_platforms": observed_platforms,
        "spark_days": sorted(all_days)[-14:],
        "post_topics": post_topics,
    }


def _assemble_conflict_breakdown(
    metrics: Mapping[str, Any],
    camp_counts: Counter[str],
    camp_kws: Mapping[str, Sequence[str]],
) -> list[dict[str, Any]]:
    """Build sorted per-topic telemetry dicts from accumulated post and campaign metrics."""
    rows: list[dict[str, Any]] = []
    spark_days: list[str] = metrics["spark_days"]
    for topic, accs in metrics["topic_accounts"].items():
        if not accs:
            continue
        susp_cnt = len(metrics["topic_susp_accounts"][topic])
        high_cnt = len(metrics["topic_high_accounts"][topic])
        bot_rate = round(susp_cnt / len(accs) * 100.0, 1)
        p_totals = {p: len(metrics["topic_plat_accounts"][topic][p]) for p in _PLAT_ORDER}
        p_susp = {p: len(metrics["topic_plat_susp"][topic][p]) for p in _PLAT_ORDER}
        p_rates = {p: round(p_susp[p] / p_totals[p] * 100.0, 1) if p_totals[p] else 0.0 for p in _PLAT_ORDER}
        kws = list(camp_kws.get(topic, ()))
        for tag, _ in metrics["topic_hashtags"][topic].most_common(4):
            if tag not in kws:
                kws.append(tag)
        camps = camp_counts.get(topic, 0)
        is_conf = is_geopolitical_conflict(topic)
        origin_countries = {
            iso2: len(aids)
            for iso2, aids in sorted(
                metrics["topic_origin_susp"][topic].items(),
                key=lambda kv: (-len(kv[1]), kv[0]),
            )
        }
        rows.append(
            {
                "topic": topic,
                "topic_group": CONFLICT_TOPIC_GROUPS.get(topic, "Sonstiges"),
                "is_conflict": is_conf,
                "accounts": len(accs),
                "suspicious": susp_cnt,
                "high_risk": high_cnt,
                "posts": metrics["topic_posts"][topic],
                "bot_rate_pct": bot_rate,
                "campaigns": camps,
                "threat_score": _compute_topic_threat_score(bot_rate, high_cnt, susp_cnt, camps),
                "platforms": p_susp,
                "platform_totals": p_totals,
                "platform_rates": p_rates,
                "origin_countries": origin_countries,
                "daily_sparkline": [int(metrics["topic_daily_susp"][topic].get(d, 0)) for d in spark_days],
                "top_keywords": kws[:4],
            }
        )
    rows.sort(
        key=lambda r: (
            0 if r["is_conflict"] else (1 if str(r["topic"]) != "Sonstiges" else 2),
            -int(r["suspicious"]),
            -float(r["bot_rate_pct"]),
            str(r["topic"]),
        )
    )
    return rows


def compute_conflict_and_narrative_insights(
    posts: Sequence[Mapping[str, Any]],
    campaigns: Sequence[Mapping[str, Any]],
    accounts_by_id: Mapping[str, Mapping[str, Any]],
    context_labels: Mapping[str, str],
    suspicious_cutoff: float,
    *,
    high_risk_cutoff: float = RISK_CRITICAL_THRESHOLD,
    signal_map: Mapping[str, set[str]] | None = None,
) -> dict[str, Any]:
    """Aggregate suspicious activity by conflict topic, platform matrix, sparklines, and Sankey flows."""
    metrics = _accumulate_topic_post_metrics(
        posts, accounts_by_id, context_labels, suspicious_cutoff, high_risk_cutoff
    )
    camp_counts, camp_kws = _count_campaigns_per_topic(campaigns, context_labels)
    conflict_breakdown = _assemble_conflict_breakdown(metrics, camp_counts, camp_kws)
    active_narratives = _extract_active_narratives(
        posts, campaigns, accounts_by_id, context_labels, suspicious_cutoff
    )
    active_conflicts = [row for row in conflict_breakdown if row.get("is_conflict") and int(row["suspicious"]) > 0]
    named_active = [
        row for row in conflict_breakdown if str(row["topic"]) != "Sonstiges" and int(row["suspicious"]) > 0
    ]
    dominant_conflict = (
        active_conflicts[0]
        if active_conflicts
        else (
            named_active[0]
            if named_active
            else (conflict_breakdown[0] if (conflict_breakdown and int(conflict_breakdown[0]["suspicious"]) > 0) else None)
        )
    )
    return {
        "conflict_breakdown": conflict_breakdown,
        "dominant_conflict": dominant_conflict,
        "active_narratives": active_narratives[:8],
        "conflict_platform_matrix": _build_conflict_platform_matrix(
            conflict_breakdown, metrics["observed_platforms"]
        ),
        "sankey_flows": _build_narrative_sankey_flows(
            posts, accounts_by_id, context_labels, metrics["post_topics"], suspicious_cutoff, signal_map or {}
        ),
    }


def _format_narrative_keywords(keywords: Sequence[str], *, limit: int = 4) -> str:
    """Normalize and deduplicate extracted narrative keywords into a readable title."""
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in keywords:
        tok = str(raw).strip().lstrip("#")
        low = tok.lower()
        if not tok or low in seen:
            continue
        seen.add(low)
        cleaned.append(tok if any(ch.isupper() for ch in tok) else tok.capitalize())
        if len(cleaned) >= limit:
            break
    return " · ".join(cleaned)


def _humanize_context_label(
    raw_ctx: str,
    context_labels: Mapping[str, str],
    raw_meta: Mapping[str, Any] | None = None,
) -> str:
    """Resolve a human-readable context label without exposing raw technical or platform prefixes."""
    ctx = str(raw_ctx or "").strip()
    mapped = str(context_labels.get(ctx) or "").strip()
    if mapped and mapped != ctx:
        return _truncate_clean(_strip_platform_prefix(strip_trailing_video_id(mapped)), 42)

    if isinstance(raw_meta, Mapping):
        for key in ("video_title", "post_title", "subreddit", "hashtag"):
            val = str(raw_meta.get(key) or "").strip()
            if val:
                if key == "subreddit" and not val.startswith("r/"):
                    val = f"r/{val}"
                elif key == "hashtag" and not val.startswith("#"):
                    val = f"#{val}"
                return _truncate_clean(_strip_platform_prefix(strip_trailing_video_id(val)), 42)

    if ctx.startswith("cross_target:"):
        return "mehreren Quellen"
    if ctx.startswith("subreddit:"):
        name = ctx.split(":", 1)[1].strip()
        return name if name.startswith("r/") else f"r/{name}"
    if ctx.startswith("hashtag:"):
        tag = ctx.split(":", 1)[1].strip()
        return tag if tag.startswith("#") else f"#{tag}"
    if ctx.startswith("video:"):
        return "einem YouTube-Video"
    if ctx.startswith("post:"):
        return "einem Reddit-Thread"
    return _truncate_clean(_strip_platform_prefix(strip_trailing_video_id(ctx)), 42)


def _summarize_cluster_context(
    grp: Sequence[Mapping[str, Any]],
    context_labels: Mapping[str, str],
) -> str:
    """Resolve the most frequent readable context title for a narrative cluster."""
    ctx_counts = Counter(str(p.get("target_context") or "").strip() for p in grp if p.get("target_context"))
    if not ctx_counts:
        return ""
    top_ctx = ctx_counts.most_common(1)[0][0]
    sample_meta = next(
        (p.get("raw_metadata") for p in grp if str(p.get("target_context") or "").strip() == top_ctx),
        None,
    )
    return _humanize_context_label(top_ctx, context_labels, sample_meta if isinstance(sample_meta, Mapping) else None)


def _platform_display_name(platform: str) -> str:
    """Return user-facing platform name for plain-German narrative explanations."""
    return (_PLAT_META.get(platform.lower()) or (platform.upper() or "Plattform", "", ""))[0]


def _build_campaign_narrative_item(
    camp: Mapping[str, Any],
    context_labels: Mapping[str, str],
) -> dict[str, Any]:
    """Build one PII-free narrative entry with a plain-German summary from a detected campaign."""
    sig = camp.get("coordination_signals") or {}
    keywords = list(sig.get("topic_keywords") or [])
    topic = normalize_conflict_topic(str(sig.get("conflict_topic") or "Sonstiges"))
    ctx = str(camp.get("target_context") or "")
    plat = str(camp.get("platform") or "")
    plat_lbl = _platform_display_name(plat)
    ctx_clean = _humanize_context_label(ctx, context_labels)
    label = _format_narrative_keywords(keywords) if keywords else (ctx_clean or topic)
    avg_sc = round(float(camp.get("avg_bot_score") or 0.0), 1)
    accs = int(camp.get("account_count") or 0)
    posts_cnt = int(camp.get("post_count") or 0)
    where_txt = (
        f" über {ctx_clean}"
        if ctx.startswith("cross_target:")
        else (f" bei «{ctx_clean}»" if ctx_clean and not ctx_clean.startswith("einem ") else (f" unter {ctx_clean}" if ctx_clean else ""))
    )
    summary = (
        f"Koordinierte {plat_lbl}-Kampagne ({accs} Accounts, {posts_cnt} Posts){where_txt} — "
        "zeitliche oder textliche Häufung rund um diese Begriffe."
    )
    return {
        "label": label,
        "conflict_topic": topic,
        "platform": plat,
        "accounts": accs,
        "posts": posts_cnt,
        "avg_bot_score": avg_sc,
        "threat_pct": avg_sc,
        "context_hint": ctx_clean or topic,
        "summary": summary,
        "source": "Kampagne",
    }


def _build_cluster_narrative_item(
    grp: Sequence[Mapping[str, Any]],
    accounts_by_id: Mapping[str, Mapping[str, Any]],
    context_labels: Mapping[str, str],
    suspicious_cutoff: float,
) -> dict[str, Any] | None:
    """Build one PII-free narrative entry with real average Bot-Score from a semantic cluster."""
    sample_nlp = grp[0].get("nlp_metrics") or {}
    kws = list(sample_nlp.get("narrative_keywords") or [])
    if not kws:
        kws = extract_topic_keywords([str(p.get("text") or "") for p in grp if p.get("text")], top_n=4)
    label = _format_narrative_keywords(kws)
    if not label:
        return None

    acc_ids = {str(p.get("account_id") or "") for p in grp if p.get("account_id")}
    scores = [float((accounts_by_id.get(aid) or {}).get("bot_score") or 0.0) for aid in acc_ids]
    avg_sc = round(sum(scores) / len(scores), 1) if scores else 0.0
    susp_cnt = sum(1 for sc in scores if sc >= suspicious_cutoff)
    plat = str(grp[0].get("platform") or "")
    plat_lbl = _platform_display_name(plat)
    ctx_short = _summarize_cluster_context(grp, context_labels)
    topic = normalize_conflict_topic(str(sample_nlp.get("conflict_topic") or "Sonstiges"))
    if ctx_short.startswith(("r/", "#")):
        where_txt = f" in {ctx_short}"
    elif ctx_short.startswith("einem "):
        where_txt = f" unter {ctx_short}"
    elif ctx_short:
        where_txt = f" bei «{ctx_short}»"
    else:
        where_txt = ""
    if susp_cnt > 0:
        summary = (
            f"{len(acc_ids)} Accounts ({susp_cnt} auffällig) nutzen auf {plat_lbl}{where_txt} "
            f"auffällig ähnliche Formulierungen ({len(grp)} Posts)."
        )
    else:
        summary = (
            f"{len(acc_ids)} Accounts (bisher unauffällig) verwenden auf {plat_lbl}{where_txt} "
            f"sehr ähnliche Formulierungen ({len(grp)} Posts)."
        )
    return {
        "label": label,
        "conflict_topic": topic,
        "platform": plat,
        "accounts": len(acc_ids),
        "posts": len(grp),
        "avg_bot_score": avg_sc,
        "threat_pct": avg_sc,
        "context_hint": ctx_short,
        "summary": summary,
        "source": "Narrativ-Cluster",
    }


def _extract_active_narratives(
    posts: Sequence[Mapping[str, Any]],
    campaigns: Sequence[Mapping[str, Any]],
    accounts_by_id: Mapping[str, Mapping[str, Any]],
    context_labels: Mapping[str, str],
    suspicious_cutoff: float,
) -> list[dict[str, Any]]:
    """Build PII-free narrative cards with honest Bot-Scores and German explanations."""
    narratives: list[dict[str, Any]] = []
    seen_labels: set[str] = set()

    for camp in campaigns:
        item = _build_campaign_narrative_item(camp, context_labels)
        key = str(item["label"]).lower()
        if key in seen_labels:
            continue
        seen_labels.add(key)
        narratives.append(item)

    by_narr_id: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for post in posts:
        nid = (post.get("nlp_metrics") or {}).get("narrative_cluster_id")
        if nid:
            by_narr_id[str(nid)].append(post)

    for grp in by_narr_id.values():
        cluster_item = _build_cluster_narrative_item(grp, accounts_by_id, context_labels, suspicious_cutoff)
        if cluster_item is None:
            continue
        key = str(cluster_item["label"]).lower()
        if key in seen_labels:
            continue
        seen_labels.add(key)
        narratives.append(cluster_item)

    narratives.sort(key=lambda n: (-float(n["avg_bot_score"]), -int(n["accounts"]), str(n["label"])))
    return narratives
