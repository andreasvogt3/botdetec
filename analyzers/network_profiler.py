"""NetworkX-based coordination graph profiler and Patient-Zero campaign detector."""

from __future__ import annotations

import hashlib
import itertools
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

import networkx as nx

from core.constants import BOT_TYPE_BENIGN, BOT_TYPE_CAMPAIGN, RISK_CAMPAIGN_THRESHOLD
from core.text_signals import classify_conflict_topic, extract_topic_keywords

from .behavior_features import BehaviorFeatureExtractor, parse_iso_datetime
from .coordination_signals import detect_cross_target_duplicates


def cross_target_context(platform: str, target_contexts: Iterable[str]) -> str:
    """Build a scoped ``cross_target:<platform>:<scope_id>`` context from analyzed targets."""
    normalized = sorted({str(ctx).strip() for ctx in target_contexts if str(ctx).strip()})
    scope_src = "|".join(normalized) if normalized else platform
    scope_id = hashlib.sha1(scope_src.encode("utf-8")).hexdigest()[:8]
    return f"cross_target:{platform}:{scope_id}"

CLUSTER_LINK_MIN_BOT_SCORE = RISK_CAMPAIGN_THRESHOLD
NARRATIVE_LINK_MIN_BOT_SCORE = 35.0
NARRATIVE_MIN_ACCOUNTS = 3
CROSS_TARGET_MIN_AVG_SCORE = 35.0
CROSS_TARGET_MIN_ACCOUNTS = 3
TOP_CAMPAIGN_HASHTAGS_LIMIT = 8
_MAX_UTC_DATETIME = datetime.max.replace(tzinfo=timezone.utc)


def _add_target_edge(graph: nx.Graph, u: str, v: str, edge_type: str) -> None:
    """Add or increment a coordination signal edge between two existing graph nodes."""
    if u == v or u not in graph or v not in graph:
        return
    if graph.has_edge(u, v):
        graph[u][v]["signals"].add(edge_type)
        graph[u][v]["weight"] += 1
    else:
        graph.add_edge(u, v, signals={edge_type}, weight=1)


def _add_cross_target_edge(
    graph: nx.Graph,
    accounts: Mapping[str, Mapping[str, Any]],
    u: str,
    v: str,
    edge_type: str,
    shared_targets: Sequence[str] = (),
) -> None:
    """Ensure both nodes exist in a cross-target graph and record the coordination edge."""
    if u == v or u not in accounts or v not in accounts:
        return
    for node in (u, v):
        if node not in graph:
            graph.add_node(
                node,
                bot_score=float(accounts[node].get("bot_score") or 0.0),
                bot_type=str(accounts[node].get("bot_type") or BOT_TYPE_BENIGN),
            )
    if graph.has_edge(u, v):
        graph[u][v]["signals"].add(edge_type)
        graph[u][v]["shared_targets"].update(shared_targets)
    else:
        graph.add_edge(u, v, signals={edge_type}, shared_targets=set(shared_targets))


def _find_campaign_time_bounds(
    comp_posts: Sequence[Mapping[str, Any]],
    fallback_account_id: str,
) -> tuple[datetime | None, datetime | None, str]:
    """Return ``(earliest_dt, latest_dt, patient_zero_account_id)`` for a component's posts."""
    earliest_dt: datetime | None = None
    latest_dt: datetime | None = None
    patient_zero_id = fallback_account_id

    timed_posts = sorted(
        comp_posts,
        key=lambda p: (
            parse_iso_datetime(p.get("published_at")) or _MAX_UTC_DATETIME,
            str(p["account_id"]),
        ),
    )
    for post in timed_posts:
        dt = parse_iso_datetime(post.get("published_at"))
        if dt is None:
            continue
        if earliest_dt is None or dt < earliest_dt:
            earliest_dt = dt
            patient_zero_id = str(post["account_id"])
        if latest_dt is None or dt > latest_dt:
            latest_dt = dt

    return earliest_dt, latest_dt, patient_zero_id


def _summarize_campaign_topics(
    comp_posts: Sequence[Mapping[str, Any]],
    target_context: str,
) -> tuple[list[str], str]:
    """Extract PII-free top keywords and conflict topic for a campaign's posts."""
    texts = [str(p.get("text") or "") for p in comp_posts if p.get("text")]
    hashtags = [str(h) for p in comp_posts for h in (p.get("hashtags") or [])]
    context_hints: list[str] = [target_context]
    stored_keywords: Counter[str] = Counter()

    for post in comp_posts:
        raw_meta = post.get("raw_metadata") or {}
        context_hints.extend(
            str(raw_meta[key])
            for key in ("video_title", "post_title", "source_channel_title", "subreddit")
            if raw_meta.get(key)
        )
        nlp = post.get("nlp_metrics") or {}
        for kw in (nlp.get("narrative_keywords") or nlp.get("cluster_keywords") or ()):
            if kw:
                stored_keywords[str(kw)] += 1

    keywords = (
        extract_topic_keywords(texts, top_n=5)
        if texts
        else [kw for kw, _ in stored_keywords.most_common(5)]
    )
    topic = classify_conflict_topic(" ".join(context_hints[:12]), texts, hashtags)
    return keywords, topic


class NetworkProfiler:
    """Detects coordinated bot campaigns and Patient Zero accounts using NetworkX."""

    def __init__(
        self,
        burst_window_seconds: float = 60.0,
        min_campaign_accounts: int = 2,
        min_avg_bot_score: float = RISK_CAMPAIGN_THRESHOLD,
    ) -> None:
        self.burst_window_seconds = burst_window_seconds
        self.min_campaign_accounts = min_campaign_accounts
        self.min_avg_bot_score = min_avg_bot_score

    def detect_campaigns(
        self,
        accounts: Mapping[str, Mapping[str, Any]],
        posts: Sequence[Mapping[str, Any]],
        historical_activity: Sequence[Mapping[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        """Build coordination graphs per target AND cross-target per platform to extract campaigns.

        Links two accounts when they share:
        - a multi-account DBSCAN text cluster (Spintax / copy-paste),
        - a semantic narrative cluster (LLM-paraphrased talking points),
        - a synchronous time burst (<= 60s) under shared hashtags/suspicious URLs,
        - a suspicious YouTube or Reddit reply chain, or
        - cross-target co-activity across multiple distinct videos, subreddits, or hashtags.

        For each detected campaign component, identifies the temporally earliest
        posting account as ``patient_zero_account_id``.
        """
        campaigns = self._detect_target_campaigns(accounts=accounts, posts=posts)
        campaigns.extend(
            self._detect_cross_target_campaigns(
                accounts=accounts,
                posts=posts,
                historical_activity=historical_activity,
            )
        )
        campaigns.sort(key=lambda c: (-c["avg_bot_score"], -c["account_count"]))
        return campaigns

    def _detect_target_campaigns(
        self,
        accounts: Mapping[str, Mapping[str, Any]],
        posts: Sequence[Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        """Build per-(platform, target_context) coordination graphs and extract campaigns."""
        posts_by_scope: dict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
        for post in posts:
            posts_by_scope[(str(post["platform"]), str(post["target_context"]))].append(post)

        campaigns: list[dict[str, Any]] = []
        for (platform, target_context), scope_posts in sorted(posts_by_scope.items()):
            graph, acc_posts = self._build_target_graph(
                platform=platform,
                accounts=accounts,
                scope_posts=scope_posts,
            )
            campaigns.extend(
                self._extract_target_components(
                    graph=graph,
                    platform=platform,
                    target_context=target_context,
                    accounts=accounts,
                    acc_posts=acc_posts,
                )
            )
        return campaigns

    def _build_target_graph(
        self,
        *,
        platform: str,
        accounts: Mapping[str, Mapping[str, Any]],
        scope_posts: Sequence[Mapping[str, Any]],
    ) -> tuple[nx.Graph, dict[str, list[Mapping[str, Any]]]]:
        """Populate nodes and coordination edges for a single target scope."""
        graph = nx.Graph()
        acc_posts: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
        for post in scope_posts:
            aid = str(post["account_id"])
            acc_posts[aid].append(post)
            if aid not in graph and aid in accounts:
                graph.add_node(
                    aid,
                    bot_score=float(accounts[aid].get("bot_score") or 0.0),
                    bot_type=str(accounts[aid].get("bot_type") or BOT_TYPE_BENIGN),
                )

        self._add_cluster_and_narrative_edges(graph, accounts, scope_posts)
        self._add_sync_burst_edges(graph, accounts, scope_posts)
        if platform in ("youtube", "reddit"):
            self._add_reply_chain_edges(graph, platform, accounts, scope_posts)
        return graph, acc_posts

    @staticmethod
    def _add_cluster_and_narrative_edges(
        graph: nx.Graph,
        accounts: Mapping[str, Mapping[str, Any]],
        scope_posts: Sequence[Mapping[str, Any]],
    ) -> None:
        """Link accounts sharing DBSCAN Spintax or semantic narrative clusters."""
        by_cluster: dict[str, set[str]] = defaultdict(set)
        by_narrative: dict[str, set[str]] = defaultdict(set)
        for post in scope_posts:
            cid = post.get("cluster_id")
            nid = (post.get("nlp_metrics") or {}).get("narrative_cluster_id")
            aid = str(post["account_id"])
            acc_score = float((accounts.get(aid) or {}).get("bot_score") or 0.0)
            if cid and acc_score >= CLUSTER_LINK_MIN_BOT_SCORE:
                by_cluster[str(cid)].add(aid)
            if nid and acc_score >= NARRATIVE_LINK_MIN_BOT_SCORE:
                by_narrative[str(nid)].add(aid)

        for members in by_cluster.values():
            if len(members) >= 2:
                for u, v in itertools.combinations(sorted(members), 2):
                    _add_target_edge(graph, u, v, "shared_text_cluster")

        for members in by_narrative.values():
            if len(members) >= NARRATIVE_MIN_ACCOUNTS:
                for u, v in itertools.combinations(sorted(members), 2):
                    _add_target_edge(graph, u, v, "narrative_cluster")

    def _add_sync_burst_edges(
        self,
        graph: nx.Graph,
        accounts: Mapping[str, Mapping[str, Any]],
        scope_posts: Sequence[Mapping[str, Any]],
    ) -> None:
        """Link accounts posting within burst_window_seconds under shared hashtags or suspicious URLs."""
        timed_posts = [
            (dt, post)
            for post in scope_posts
            if (dt := parse_iso_datetime(post.get("published_at"))) is not None
        ]
        timed_posts.sort(key=lambda item: item[0])

        for i, (dt_i, post_i) in enumerate(timed_posts):
            aid_i = str(post_i["account_id"])
            score_i = float((accounts.get(aid_i) or {}).get("bot_score") or 0.0)
            if score_i < CLUSTER_LINK_MIN_BOT_SCORE:
                continue
            tags_i = {str(t).lower() for t in (post_i.get("hashtags") or [])}
            beh_i = post_i.get("behavior_metrics") or {}

            for j in range(i + 1, len(timed_posts)):
                dt_j, post_j = timed_posts[j]
                if (dt_j - dt_i).total_seconds() > self.burst_window_seconds:
                    break
                aid_j = str(post_j["account_id"])
                if aid_j == aid_i:
                    continue
                score_j = float((accounts.get(aid_j) or {}).get("bot_score") or 0.0)
                if score_j < CLUSTER_LINK_MIN_BOT_SCORE:
                    continue
                tags_j = {str(t).lower() for t in (post_j.get("hashtags") or [])}
                beh_j = post_j.get("behavior_metrics") or {}

                if len(tags_i & tags_j) >= 2 or (
                    beh_i.get("has_suspicious_url") and beh_j.get("has_suspicious_url")
                ):
                    _add_target_edge(graph, aid_i, aid_j, "sync_burst")

    @staticmethod
    def _add_reply_chain_edges(
        graph: nx.Graph,
        platform: str,
        accounts: Mapping[str, Mapping[str, Any]],
        scope_posts: Sequence[Mapping[str, Any]],
    ) -> None:
        """Link suspicious participants inside shared YouTube or Reddit reply threads."""
        edge_label = "youtube_reply_chain" if platform == "youtube" else "reddit_reply_chain"
        post_author_by_id: dict[str, str] = {}
        for p in scope_posts:
            p_aid = str(p["account_id"])
            if p.get("post_id"):
                post_author_by_id[str(p["post_id"])] = p_aid
            if p.get("platform_post_id"):
                raw_pid = str(p["platform_post_id"])
                post_author_by_id[raw_pid] = p_aid
                post_author_by_id.setdefault(f"{platform}:{raw_pid}", p_aid)
        by_parent: dict[str, set[str]] = defaultdict(set)
        for post in scope_posts:
            parent_id = post.get("parent_post_id")
            aid = str(post["account_id"])
            beh = post.get("behavior_metrics") or {}
            acc_score = float((accounts.get(aid) or {}).get("bot_score") or 0.0)
            if post.get("is_reply") and parent_id and (
                beh.get("in_scam_reply_chain") or acc_score >= CLUSTER_LINK_MIN_BOT_SCORE
            ):
                by_parent[str(parent_id)].add(aid)
                parent_author = post_author_by_id.get(str(parent_id))
                parent_score = float((accounts.get(parent_author or "") or {}).get("bot_score") or 0.0)
                if parent_author and parent_author != aid and parent_score >= CLUSTER_LINK_MIN_BOT_SCORE:
                    by_parent[str(parent_id)].add(parent_author)

        for members in by_parent.values():
            if len(members) >= 2:
                for u, v in itertools.combinations(sorted(members), 2):
                    _add_target_edge(graph, u, v, edge_label)

    def _extract_target_components(
        self,
        *,
        graph: nx.Graph,
        platform: str,
        target_context: str,
        accounts: Mapping[str, Mapping[str, Any]],
        acc_posts: Mapping[str, Sequence[Mapping[str, Any]]],
    ) -> list[dict[str, Any]]:
        """Convert qualified connected components in a target graph into campaign records."""
        campaigns: list[dict[str, Any]] = []
        campaign_idx = 0

        for comp_nodes in nx.connected_components(graph):
            if len(comp_nodes) < self.min_campaign_accounts:
                continue
            subgraph = graph.subgraph(comp_nodes)
            if subgraph.number_of_edges() == 0:
                continue

            member_ids = sorted(comp_nodes)
            scores = [float(accounts[aid].get("bot_score") or 0.0) for aid in member_ids]
            avg_score = sum(scores) / len(scores)
            if avg_score < self.min_avg_bot_score:
                continue

            comp_posts = [p for aid in member_ids for p in acc_posts.get(aid, ())]
            earliest_dt, latest_dt, patient_zero_id = _find_campaign_time_bounds(comp_posts, member_ids[0])

            cluster_counts = Counter(str(p["cluster_id"]) for p in comp_posts if p.get("cluster_id"))
            primary_cluster = cluster_counts.most_common(1)[0][0] if cluster_counts else None
            type_counts = Counter(
                str(accounts[aid].get("bot_type") or BOT_TYPE_BENIGN)
                for aid in member_ids
                if str(accounts[aid].get("bot_type") or BOT_TYPE_BENIGN) != BOT_TYPE_BENIGN
            )
            campaign_type = type_counts.most_common(1)[0][0] if type_counts else BOT_TYPE_CAMPAIGN

            edge_signal_counts: Counter[str] = Counter()
            for _u, _v, edata in subgraph.edges(data=True):
                for sig in edata.get("signals", ()):
                    edge_signal_counts[sig] += 1

            shared_urls = sorted(
                {
                    u
                    for p in comp_posts
                    for u in ((p.get("behavior_metrics") or {}).get("suspicious_urls") or [])
                }
            )
            top_hashtags = [
                tag
                for tag, _cnt in Counter(
                    str(h) for p in comp_posts for h in (p.get("hashtags") or [])
                ).most_common(TOP_CAMPAIGN_HASHTAGS_LIMIT)
            ]

            campaign_idx += 1
            burst_span = (
                round((latest_dt - earliest_dt).total_seconds(), 2)
                if earliest_dt and latest_dt
                else None
            )
            topic_keywords, conflict_topic = _summarize_campaign_topics(comp_posts, target_context)

            campaigns.append(
                {
                    "campaign_id": f"{platform}:{target_context}:camp_{campaign_idx}",
                    "platform": platform,
                    "target_context": target_context,
                    "cluster_id": primary_cluster,
                    "campaign_type": campaign_type,
                    "patient_zero_account_id": patient_zero_id,
                    "account_ids": member_ids,
                    "account_count": len(member_ids),
                    "post_count": len(comp_posts),
                    "avg_bot_score": round(avg_score, 2),
                    "first_post_at": earliest_dt.isoformat() if earliest_dt else None,
                    "last_post_at": latest_dt.isoformat() if latest_dt else None,
                    "coordination_signals": {
                        "edge_counts": dict(edge_signal_counts),
                        "edge_type_counts": dict(edge_signal_counts),
                        "edge_count": subgraph.number_of_edges(),
                        "graph_nodes": subgraph.number_of_nodes(),
                        "graph_edges": subgraph.number_of_edges(),
                        "graph_density": round(float(nx.density(subgraph)), 4),
                        "burst_span_seconds": burst_span,
                        "clusters_involved": sorted(cluster_counts.keys()),
                        "shared_suspicious_urls": shared_urls,
                        "top_hashtags": top_hashtags,
                        "topic_keywords": topic_keywords,
                        "conflict_topic": conflict_topic,
                    },
                }
            )
        return campaigns

    def _detect_cross_target_campaigns(
        self,
        *,
        accounts: Mapping[str, Mapping[str, Any]],
        posts: Sequence[Mapping[str, Any]],
        historical_activity: Sequence[Mapping[str, Any]] | None,
    ) -> list[dict[str, Any]]:
        """Detect platform-wide brigades spanning multiple videos, subreddits, or hashtags."""
        _, coact_edges_by_plat = BehaviorFeatureExtractor.compute_cross_target_coactivity(
            posts=posts,
            historical_activity=historical_activity,
        )
        _, dup_edges_by_plat = detect_cross_target_duplicates(posts=posts)
        posts_by_plat: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
        for post in posts:
            posts_by_plat[str(post["platform"])].append(post)

        campaigns: list[dict[str, Any]] = []
        all_platforms = sorted(
            set(coact_edges_by_plat.keys()) | set(dup_edges_by_plat.keys()) | set(posts_by_plat.keys())
        )
        for platform in all_platforms:
            plat_posts = posts_by_plat.get(platform, [])
            ct_graph = self._build_cross_target_graph(
                accounts=accounts,
                plat_posts=plat_posts,
                coact_edges=coact_edges_by_plat.get(platform, []),
                duplicate_edges=dup_edges_by_plat.get(platform, []),
            )
            acc_plat_posts: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
            for post in plat_posts:
                acc_plat_posts[str(post["account_id"])].append(post)
            campaigns.extend(
                self._extract_cross_target_components(
                    ct_graph=ct_graph,
                    platform=platform,
                    accounts=accounts,
                    acc_plat_posts=acc_plat_posts,
                )
            )
        return campaigns

    @staticmethod
    def _build_cross_target_graph(
        *,
        accounts: Mapping[str, Mapping[str, Any]],
        plat_posts: Sequence[Mapping[str, Any]],
        coact_edges: Sequence[tuple[str, str, dict[str, Any]]],
        duplicate_edges: Sequence[tuple[str, str, dict[str, Any]]] = (),
    ) -> nx.Graph:
        """Build a platform-wide graph combining co-activity, duplicates, and cross-target narrative clusters."""
        ct_graph = nx.Graph()
        for u, v, edge_meta in coact_edges:
            _add_cross_target_edge(
                ct_graph, accounts, u, v, "cross_target_coactivity", edge_meta.get("shared_targets") or ()
            )
        for u, v, edge_meta in duplicate_edges:
            _add_cross_target_edge(
                ct_graph, accounts, u, v, "cross_target_duplicate", edge_meta.get("shared_targets") or ()
            )

        narr_acc_targets: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
        for post in plat_posts:
            nid = (post.get("nlp_metrics") or {}).get("narrative_cluster_id")
            if nid:
                narr_acc_targets[str(nid)][str(post["account_id"])].add(str(post.get("target_context") or ""))

        for acc_target_map in narr_acc_targets.values():
            all_targets = {t for ts in acc_target_map.values() for t in ts if t}
            if len(acc_target_map) >= NARRATIVE_MIN_ACCOUNTS and len(all_targets) >= 2:
                sorted_targets = sorted(all_targets)
                for u, v in itertools.combinations(sorted(acc_target_map.keys()), 2):
                    _add_cross_target_edge(ct_graph, accounts, u, v, "narrative_cluster", sorted_targets)
        return ct_graph

    def _extract_cross_target_components(
        self,
        *,
        ct_graph: nx.Graph,
        platform: str,
        accounts: Mapping[str, Mapping[str, Any]],
        acc_plat_posts: Mapping[str, Sequence[Mapping[str, Any]]],
    ) -> list[dict[str, Any]]:
        """Convert qualified cross-target connected components into campaign records."""
        campaigns: list[dict[str, Any]] = []
        ct_idx = 0
        min_ct_nodes = max(CROSS_TARGET_MIN_ACCOUNTS, self.min_campaign_accounts)

        for comp_nodes in nx.connected_components(ct_graph):
            if len(comp_nodes) < min_ct_nodes:
                continue
            subgraph = ct_graph.subgraph(comp_nodes)
            if subgraph.number_of_edges() == 0:
                continue
            member_ids = sorted(comp_nodes)
            scores = [float(accounts[aid].get("bot_score") or 0.0) for aid in member_ids]
            avg_score = sum(scores) / len(scores)
            # Slightly lower avg threshold (35) so subtle cross-target LLM brigades still surface
            if avg_score < CROSS_TARGET_MIN_AVG_SCORE:
                continue

            comp_posts = [p for aid in member_ids for p in acc_plat_posts.get(aid, ())]
            earliest_dt, latest_dt, patient_zero_id = _find_campaign_time_bounds(comp_posts, member_ids[0])

            edge_sig_counts: Counter[str] = Counter()
            shared_targets_all: set[str] = set()
            for _u, _v, edata in subgraph.edges(data=True):
                for sig in edata.get("signals", ()):
                    edge_sig_counts[sig] += 1
                shared_targets_all.update(edata.get("shared_targets") or ())

            ct_idx += 1
            burst_span = (
                round((latest_dt - earliest_dt).total_seconds(), 2)
                if earliest_dt and latest_dt
                else None
            )
            plat_targets = {
                str(p.get("target_context") or "")
                for p in acc_plat_posts.get(member_ids[0], ())
                if p.get("target_context")
            }
            for aid in member_ids[1:]:
                plat_targets.update(
                    str(p.get("target_context") or "")
                    for p in acc_plat_posts.get(aid, ())
                    if p.get("target_context")
                )
            scoped_ctx = cross_target_context(
                platform,
                shared_targets_all or plat_targets,
            )
            scope_id = scoped_ctx.rsplit(":", 1)[-1]
            topic_keywords, conflict_topic = _summarize_campaign_topics(comp_posts, scoped_ctx)
            campaigns.append(
                {
                    "campaign_id": f"{platform}:cross_target:{scope_id}:camp_{ct_idx}",
                    "platform": platform,
                    "target_context": scoped_ctx,
                    "cluster_id": None,
                    "campaign_type": BOT_TYPE_CAMPAIGN,
                    "patient_zero_account_id": patient_zero_id,
                    "account_ids": member_ids,
                    "account_count": len(member_ids),
                    "post_count": len(comp_posts),
                    "avg_bot_score": round(avg_score, 2),
                    "first_post_at": earliest_dt.isoformat() if earliest_dt else None,
                    "last_post_at": latest_dt.isoformat() if latest_dt else None,
                    "coordination_signals": {
                        "edge_counts": dict(edge_sig_counts),
                        "edge_type_counts": dict(edge_sig_counts),
                        "edge_count": subgraph.number_of_edges(),
                        "graph_nodes": subgraph.number_of_nodes(),
                        "graph_edges": subgraph.number_of_edges(),
                        "graph_density": round(float(nx.density(subgraph)), 4),
                        "burst_span_seconds": burst_span,
                        "shared_targets": sorted(shared_targets_all),
                        "topic_keywords": topic_keywords,
                        "conflict_topic": conflict_topic,
                    },
                }
            )
        return campaigns
