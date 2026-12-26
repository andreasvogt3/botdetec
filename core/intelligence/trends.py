"""Temporal trend aggregation, conflict-topic breakdown, and PII-free active narrative extraction."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

from core.text import parse_iso_datetime, strip_trailing_video_id
from core.text_signals import classify_conflict_topic, extract_topic_keywords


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
        dt = parse_iso_datetime(post.get("published_at"))
        if dt is None:
            continue
        day_key = dt.strftime("%Y-%m-%d")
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
    if delta >= 4.0:
        return "Steigend", delta
    if delta <= -4.0:
        return "Fallend", delta
    return "Stabil", delta


def _infer_post_conflict_topic(
    post: Mapping[str, Any],
    context_labels: Mapping[str, str],
) -> str:
    nlp = post.get("nlp_metrics") or {}
    if isinstance(nlp, Mapping) and nlp.get("conflict_topic"):
        return str(nlp["conflict_topic"])
    ctx = str(post.get("target_context") or "")
    raw_meta = post.get("raw_metadata") or {}
    hints = [context_labels.get(ctx, ctx)]
    if isinstance(raw_meta, Mapping):
        for key in ("video_title", "post_title", "source_channel_title", "subreddit"):
            if raw_meta.get(key):
                hints.append(str(raw_meta[key]))
    text = str(post.get("text") or "")
    return classify_conflict_topic(
        " ".join(hints),
        [text] if text else (),
        list(post.get("hashtags") or ()),
    )


def compute_conflict_and_narrative_insights(
    posts: Sequence[Mapping[str, Any]],
    campaigns: Sequence[Mapping[str, Any]],
    accounts_by_id: Mapping[str, Mapping[str, Any]],
    context_labels: Mapping[str, str],
    suspicious_cutoff: float,
) -> dict[str, Any]:
    """Aggregate suspicious activity by geopolitical conflict topic and extract PII-free active narratives."""
    topic_accounts: dict[str, set[str]] = defaultdict(set)
    topic_susp_accounts: dict[str, set[str]] = defaultdict(set)
    topic_posts: Counter[str] = Counter()

    for post in posts:
        aid = str(post.get("account_id") or "")
        if aid not in accounts_by_id:
            continue
        topic = _infer_post_conflict_topic(post, context_labels)
        topic_accounts[topic].add(aid)
        topic_posts[topic] += 1
        if float(accounts_by_id[aid].get("bot_score") or 0.0) >= suspicious_cutoff:
            topic_susp_accounts[topic].add(aid)

    conflict_breakdown = [
        {
            "topic": topic,
            "accounts": len(accs),
            "suspicious": len(topic_susp_accounts[topic]),
            "posts": topic_posts[topic],
            "bot_rate_pct": round(len(topic_susp_accounts[topic]) / len(accs) * 100.0, 1) if accs else 0.0,
        }
        for topic, accs in topic_accounts.items()
        if accs
    ]
    conflict_breakdown.sort(key=lambda r: (-r["suspicious"], -r["bot_rate_pct"], r["topic"]))

    active_narratives = _extract_active_narratives(posts, campaigns, context_labels)
    dominant_conflict = (
        conflict_breakdown[0]
        if (conflict_breakdown and conflict_breakdown[0]["suspicious"] > 0)
        else None
    )
    return {
        "conflict_breakdown": conflict_breakdown,
        "dominant_conflict": dominant_conflict,
        "active_narratives": active_narratives[:8],
    }


def _extract_active_narratives(
    posts: Sequence[Mapping[str, Any]],
    campaigns: Sequence[Mapping[str, Any]],
    context_labels: Mapping[str, str],
) -> list[dict[str, Any]]:
    """Build PII-free narrative cards from campaigns and clustered posts."""
    narratives: list[dict[str, Any]] = []
    seen_labels: set[str] = set()

    for camp in campaigns:
        sig = camp.get("coordination_signals") or {}
        keywords = list(sig.get("topic_keywords") or [])
        topic = str(sig.get("conflict_topic") or "Sonstiges")
        ctx = str(camp.get("target_context") or "")
        ctx_clean = (
            f"Zielübergreifend ({str(camp.get('platform') or '').upper()})"
            if ctx.startswith("cross_target:")
            else strip_trailing_video_id(context_labels.get(ctx, ctx))
        )
        label = " · ".join(keywords[:4]) if keywords else ctx_clean
        key = label.lower()
        if key in seen_labels:
            continue
        seen_labels.add(key)
        narratives.append(
            {
                "label": label,
                "conflict_topic": topic,
                "platform": str(camp.get("platform") or ""),
                "accounts": int(camp.get("account_count") or 0),
                "posts": int(camp.get("post_count") or 0),
                "avg_bot_score": round(float(camp.get("avg_bot_score") or 0.0), 1),
                "source": "Kampagne",
            }
        )

    # Supplement with narrative clusters not yet represented by a campaign
    by_narr_id: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for post in posts:
        nid = (post.get("nlp_metrics") or {}).get("narrative_cluster_id")
        if nid:
            by_narr_id[str(nid)].append(post)

    for grp in by_narr_id.values():
        sample_nlp = grp[0].get("nlp_metrics") or {}
        kws = list(sample_nlp.get("narrative_keywords") or [])
        if not kws:
            kws = extract_topic_keywords([str(p.get("text") or "") for p in grp if p.get("text")], top_n=4)
        if not kws:
            continue
        label = " · ".join(kws[:4])
        if label.lower() in seen_labels:
            continue
        seen_labels.add(label.lower())
        narratives.append(
            {
                "label": label,
                "conflict_topic": str(sample_nlp.get("conflict_topic") or "Sonstiges"),
                "platform": str(grp[0].get("platform") or ""),
                "accounts": len({str(p.get("account_id") or "") for p in grp}),
                "posts": len(grp),
                "avg_bot_score": 0.0,
                "source": "Narrativ-Cluster",
            }
        )

    narratives.sort(key=lambda n: (-n["accounts"], -n["avg_bot_score"], n["label"]))
    return narratives
