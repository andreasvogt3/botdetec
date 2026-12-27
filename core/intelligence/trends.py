"""Temporal trend aggregation, conflict-topic breakdown, and PII-free active narrative extraction."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

from core.constants import RISK_CRITICAL_THRESHOLD
from core.text import parse_iso_datetime, strip_trailing_video_id
from core.text_signals import classify_conflict_topic, extract_topic_keywords

from .goals import classify_account_motive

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
        hints.extend(
            str(raw_meta[key])
            for key in ("video_title", "post_title", "source_channel_title", "subreddit")
            if raw_meta.get(key)
        )
    text = str(post.get("text") or "")
    return classify_conflict_topic(
        " ".join(hints),
        [text] if text else (),
        list(post.get("hashtags") or ()),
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
        topic = str(sig.get("conflict_topic") or "").strip()
        if not topic:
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


def _resolve_post_middle_label(
    post: Mapping[str, Any],
    context_labels: Mapping[str, str],
    topic: str,
) -> str:
    """Resolve a concise middle-tier narrative/topic label for Sankey flow aggregation."""
    nlp = post.get("nlp_metrics") or {}
    if isinstance(nlp, Mapping):
        kws = [str(k).strip() for k in (nlp.get("narrative_keywords") or ()) if str(k).strip()]
        if kws:
            return " · ".join(kws[:2])[:30]
    if topic and topic != "Sonstiges":
        return topic[:30]
    ctx = str(post.get("target_context") or "")
    return strip_trailing_video_id(context_labels.get(ctx, ctx))[:30] or "Sonstiges"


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
    topic_posts: Counter[str] = Counter()
    observed_platforms: set[str] = set()
    all_days: set[str] = set()
    post_topics: dict[int, str] = {}

    for idx, post in enumerate(posts):
        aid = str(post.get("account_id") or "")
        acc = accounts_by_id.get(aid)
        if not acc:
            continue
        topic = _infer_post_conflict_topic(post, context_labels)
        post_topics[idx] = topic
        plat = str(post.get("platform") or acc.get("platform") or "").lower()
        score = float(acc.get("bot_score") or 0.0)

        topic_accounts[topic].add(aid)
        topic_posts[topic] += 1
        if plat in _PLAT_META:
            observed_platforms.add(plat)
            topic_plat_accounts[topic][plat].add(aid)

        dt = parse_iso_datetime(post.get("published_at"))
        day_key = dt.strftime("%Y-%m-%d") if dt is not None else ""
        if day_key:
            all_days.add(day_key)

        if score >= suspicious_cutoff:
            topic_susp_accounts[topic].add(aid)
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
        rows.append(
            {
                "topic": topic,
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
                "daily_sparkline": [int(metrics["topic_daily_susp"][topic].get(d, 0)) for d in spark_days],
                "top_keywords": kws[:4],
            }
        )
    rows.sort(key=lambda r: (-int(r["suspicious"]), -float(r["bot_rate_pct"]), str(r["topic"])))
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
    active_narratives = _extract_active_narratives(posts, campaigns, context_labels)
    dominant_conflict = (
        conflict_breakdown[0]
        if (conflict_breakdown and int(conflict_breakdown[0]["suspicious"]) > 0)
        else None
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
        avg_sc = round(float(camp.get("avg_bot_score") or 0.0), 1)
        narratives.append(
            {
                "label": label,
                "conflict_topic": topic,
                "platform": str(camp.get("platform") or ""),
                "accounts": int(camp.get("account_count") or 0),
                "posts": int(camp.get("post_count") or 0),
                "avg_bot_score": avg_sc,
                "threat_pct": min(100.0, max(15.0, avg_sc)),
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
        acc_cnt = len({str(p.get("account_id") or "") for p in grp})
        narratives.append(
            {
                "label": label,
                "conflict_topic": str(sample_nlp.get("conflict_topic") or "Sonstiges"),
                "platform": str(grp[0].get("platform") or ""),
                "accounts": acc_cnt,
                "posts": len(grp),
                "avg_bot_score": 0.0,
                "threat_pct": min(85.0, round(30.0 + acc_cnt * 4.5, 1)),
                "source": "Narrativ-Cluster",
            }
        )

    narratives.sort(key=lambda n: (-int(n["accounts"]), -float(n["avg_bot_score"]), str(n["label"])))
    return narratives
