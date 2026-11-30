"""NetworkX-based coordination graph profiler and Patient-Zero campaign detector."""

from __future__ import annotations

import itertools
from collections import Counter, defaultdict
from typing import Any, Mapping, Optional, Sequence

import networkx as nx

from .behavior_features import BehaviorFeatureExtractor, parse_iso_datetime


class NetworkProfiler:
    """Detects coordinated bot campaigns and Patient Zero accounts using NetworkX."""

    def __init__(
        self,
        burst_window_seconds: float = 60.0,
        min_campaign_accounts: int = 2,
        min_avg_bot_score: float = 45.0,
    ) -> None:
        self.burst_window_seconds = burst_window_seconds
        self.min_campaign_accounts = min_campaign_accounts
        self.min_avg_bot_score = min_avg_bot_score

    def detect_campaigns(
        self,
        accounts: Mapping[str, Mapping[str, Any]],
        posts: Sequence[Mapping[str, Any]],
        historical_activity: Optional[Sequence[Mapping[str, Any]]] = None,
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
        posts_by_scope: dict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
        for post in posts:
            posts_by_scope[(str(post["platform"]), str(post["target_context"]))].append(post)

        campaigns: list[dict[str, Any]] = []

        for (platform, target_context), scope_posts in sorted(posts_by_scope.items()):
            graph = nx.Graph()

            # Track posts per account within this scope
            acc_posts: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
            for post in scope_posts:
                aid = str(post["account_id"])
                acc_posts[aid].append(post)
                if aid not in graph and aid in accounts:
                    graph.add_node(
                        aid,
                        bot_score=float(accounts[aid].get("bot_score") or 0.0),
                        bot_type=str(accounts[aid].get("bot_type") or "Unauffällig"),
                    )

            def add_edge_signal(u: str, v: str, edge_type: str) -> None:
                if u == v or u not in graph or v not in graph:
                    return
                if graph.has_edge(u, v):
                    graph[u][v]["signals"].add(edge_type)
                    graph[u][v]["weight"] += 1
                else:
                    graph.add_edge(u, v, signals={edge_type}, weight=1)

            # 1. Shared text clusters (only link accounts with bot_score >= 45 to prevent FP)
            by_cluster: dict[str, set[str]] = defaultdict(set)
            by_narrative: dict[str, set[str]] = defaultdict(set)
            for post in scope_posts:
                cid = post.get("cluster_id")
                nid = (post.get("nlp_metrics") or {}).get("narrative_cluster_id")
                aid = str(post["account_id"])
                acc_score = float((accounts.get(aid) or {}).get("bot_score") or 0.0)
                if cid and acc_score >= 45.0:
                    by_cluster[str(cid)].add(aid)
                if nid and acc_score >= 35.0:
                    by_narrative[str(nid)].add(aid)

            for _cid, members in by_cluster.items():
                if len(members) >= 2:
                    for u, v in itertools.combinations(sorted(members), 2):
                        add_edge_signal(u, v, "shared_text_cluster")

            for _nid, members in by_narrative.items():
                if len(members) >= 3:
                    for u, v in itertools.combinations(sorted(members), 2):
                        add_edge_signal(u, v, "narrative_cluster")

            # 2. Synchronous time bursts under shared hashtags / suspicious URLs
            timed_posts = []
            for post in scope_posts:
                dt = parse_iso_datetime(post.get("published_at"))
                if dt is not None:
                    timed_posts.append((dt, post))
            timed_posts.sort(key=lambda item: item[0])

            for i, (dt_i, post_i) in enumerate(timed_posts):
                aid_i = str(post_i["account_id"])
                score_i = float((accounts.get(aid_i) or {}).get("bot_score") or 0.0)
                if score_i < 45.0:
                    continue
                tags_i = {str(t).lower() for t in (post_i.get("hashtags") or [])}
                beh_i = post_i.get("behavior_metrics") or {}

                for j in range(i + 1, len(timed_posts)):
                    dt_j, post_j = timed_posts[j]
                    gap = (dt_j - dt_i).total_seconds()
                    if gap > self.burst_window_seconds:
                        break
                    aid_j = str(post_j["account_id"])
                    if aid_j == aid_i:
                        continue
                    score_j = float((accounts.get(aid_j) or {}).get("bot_score") or 0.0)
                    if score_j < 45.0:
                        continue
                    tags_j = {str(t).lower() for t in (post_j.get("hashtags") or [])}
                    beh_j = post_j.get("behavior_metrics") or {}

                    if len(tags_i & tags_j) >= 2 or (
                        beh_i.get("has_suspicious_url") and beh_j.get("has_suspicious_url")
                    ):
                        add_edge_signal(aid_i, aid_j, "sync_burst")

            # 3. Shared suspicious YouTube / Reddit reply chains
            if platform in ("youtube", "reddit"):
                edge_label = "youtube_reply_chain" if platform == "youtube" else "reddit_reply_chain"
                post_author_by_plat_id = {
                    str(p.get("platform_post_id") or ""): str(p["account_id"])
                    for p in scope_posts
                    if p.get("platform_post_id")
                }
                by_parent: dict[str, set[str]] = defaultdict(set)
                for post in scope_posts:
                    parent_id = post.get("parent_post_id")
                    aid = str(post["account_id"])
                    beh = post.get("behavior_metrics") or {}
                    if (
                        post.get("is_reply")
                        and parent_id
                        and (
                            beh.get("in_scam_reply_chain")
                            or float((accounts.get(aid) or {}).get("bot_score") or 0.0) >= 45.0
                        )
                    ):
                        by_parent[str(parent_id)].add(aid)
                        parent_author = post_author_by_plat_id.get(str(parent_id))
                        if (
                            parent_author
                            and parent_author != aid
                            and float((accounts.get(parent_author) or {}).get("bot_score") or 0.0) >= 45.0
                        ):
                            by_parent[str(parent_id)].add(parent_author)

                for _parent, members in by_parent.items():
                    if len(members) >= 2:
                        for u, v in itertools.combinations(sorted(members), 2):
                            add_edge_signal(u, v, edge_label)

            # Extract coordinated components
            campaign_idx = 0
            for comp_nodes in nx.connected_components(graph):
                if len(comp_nodes) < self.min_campaign_accounts:
                    continue

                subgraph = graph.subgraph(comp_nodes)
                if subgraph.number_of_edges() == 0:
                    continue

                member_ids = sorted(comp_nodes)
                scores = [
                    float(accounts[aid].get("bot_score") or 0.0) for aid in member_ids
                ]
                avg_score = sum(scores) / len(scores)
                if avg_score < self.min_avg_bot_score:
                    continue

                comp_posts = [
                    p for aid in member_ids for p in acc_posts.get(aid, [])
                ]

                # Identify Patient Zero (temporally earliest post in the campaign)
                earliest_dt = None
                latest_dt = None
                patient_zero_id: str = member_ids[0]
                for post in sorted(
                    comp_posts,
                    key=lambda p: (
                        parse_iso_datetime(p.get("published_at"))
                        or parse_iso_datetime("9999-12-31T00:00:00Z"),
                        str(p["account_id"]),
                    ),
                ):
                    dt = parse_iso_datetime(post.get("published_at"))
                    if dt is None:
                        continue
                    if earliest_dt is None or dt < earliest_dt:
                        earliest_dt = dt
                        patient_zero_id = str(post["account_id"])
                    if latest_dt is None or dt > latest_dt:
                        latest_dt = dt

                # Dominant cluster and campaign type
                cluster_counts = Counter(
                    str(p["cluster_id"]) for p in comp_posts if p.get("cluster_id")
                )
                primary_cluster = (
                    cluster_counts.most_common(1)[0][0] if cluster_counts else None
                )
                type_counts = Counter(
                    str(accounts[aid].get("bot_type") or "Unauffällig")
                    for aid in member_ids
                    if str(accounts[aid].get("bot_type") or "Unauffällig") != "Unauffällig"
                )
                campaign_type = (
                    type_counts.most_common(1)[0][0]
                    if type_counts
                    else "Koordinierte Kampagne / Astroturfing"
                )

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
                    ).most_common(8)
                ]

                campaign_idx += 1
                burst_span = (
                    round((latest_dt - earliest_dt).total_seconds(), 2)
                    if earliest_dt and latest_dt
                    else None
                )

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
                        },
                    }
                )

        # --- Cross-Target Campaign Detection (per platform across multiple videos/subreddits/hashtags) ---
        _, coact_edges_by_plat = BehaviorFeatureExtractor.compute_cross_target_coactivity(
            posts=posts,
            historical_activity=historical_activity,
        )
        posts_by_plat: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
        for p in posts:
            posts_by_plat[str(p["platform"])].append(p)

        all_platforms = sorted(set(coact_edges_by_plat.keys()) | set(posts_by_plat.keys()))
        for platform in all_platforms:
            ct_graph = nx.Graph()
            plat_posts = posts_by_plat.get(platform, [])
            acc_plat_posts: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
            for p in plat_posts:
                acc_plat_posts[str(p["account_id"])].append(p)

            def add_ct_edge(u: str, v: str, etype: str, shared_targets: Sequence[str] = ()) -> None:
                if u == v or u not in accounts or v not in accounts:
                    return
                for node in (u, v):
                    if node not in ct_graph:
                        ct_graph.add_node(
                            node,
                            bot_score=float(accounts[node].get("bot_score") or 0.0),
                            bot_type=str(accounts[node].get("bot_type") or "Unauffällig"),
                        )
                if ct_graph.has_edge(u, v):
                    ct_graph[u][v]["signals"].add(etype)
                    ct_graph[u][v]["shared_targets"].update(shared_targets)
                else:
                    ct_graph.add_edge(u, v, signals={etype}, shared_targets=set(shared_targets))

            for u, v, emeta in coact_edges_by_plat.get(platform, []):
                add_ct_edge(u, v, "cross_target_coactivity", emeta.get("shared_targets") or ())

            # Cross-target semantic narrative clusters (same narrative spanning >= 2 targets)
            narr_acc_targets: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
            for p in plat_posts:
                nid = (p.get("nlp_metrics") or {}).get("narrative_cluster_id")
                if nid:
                    narr_acc_targets[str(nid)][str(p["account_id"])].add(str(p.get("target_context") or ""))
            for _nid, acc_tmap in narr_acc_targets.items():
                all_targets = {t for ts in acc_tmap.values() for t in ts if t}
                if len(acc_tmap) >= 3 and len(all_targets) >= 2:
                    for u, v in itertools.combinations(sorted(acc_tmap.keys()), 2):
                        add_ct_edge(u, v, "narrative_cluster", sorted(all_targets))

            ct_idx = 0
            min_ct_nodes = max(3, self.min_campaign_accounts)
            for comp_nodes in nx.connected_components(ct_graph):
                if len(comp_nodes) < min_ct_nodes:
                    continue
                subg = ct_graph.subgraph(comp_nodes)
                if subg.number_of_edges() == 0:
                    continue
                member_ids = sorted(comp_nodes)
                scores = [float(accounts[aid].get("bot_score") or 0.0) for aid in member_ids]
                avg_score = sum(scores) / len(scores)
                # Slightly lower avg threshold (35) so subtle cross-target LLM brigades still surface
                if avg_score < 35.0:
                    continue

                comp_posts = [p for aid in member_ids for p in acc_plat_posts.get(aid, [])]
                earliest_dt = None
                latest_dt = None
                patient_zero_id = member_ids[0]
                for post in sorted(
                    comp_posts,
                    key=lambda p: (
                        parse_iso_datetime(p.get("published_at"))
                        or parse_iso_datetime("9999-12-31T00:00:00Z"),
                        str(p["account_id"]),
                    ),
                ):
                    dt = parse_iso_datetime(post.get("published_at"))
                    if dt is None:
                        continue
                    if earliest_dt is None or dt < earliest_dt:
                        earliest_dt = dt
                        patient_zero_id = str(post["account_id"])
                    if latest_dt is None or dt > latest_dt:
                        latest_dt = dt

                edge_sig_counts: Counter[str] = Counter()
                shared_t_all: set[str] = set()
                for _u, _v, edata in subg.edges(data=True):
                    for sig in edata.get("signals", ()):
                        edge_sig_counts[sig] += 1
                    shared_t_all.update(edata.get("shared_targets") or ())

                ct_idx += 1
                burst_span = (
                    round((latest_dt - earliest_dt).total_seconds(), 2)
                    if earliest_dt and latest_dt
                    else None
                )
                campaigns.append(
                    {
                        "campaign_id": f"{platform}:cross_target:camp_{ct_idx}",
                        "platform": platform,
                        "target_context": f"cross_target:{platform}",
                        "cluster_id": None,
                        "campaign_type": "Koordinierte Kampagne / Astroturfing",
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
                            "edge_count": subg.number_of_edges(),
                            "graph_nodes": subg.number_of_nodes(),
                            "graph_edges": subg.number_of_edges(),
                            "graph_density": round(float(nx.density(subg)), 4),
                            "burst_span_seconds": burst_span,
                            "shared_targets": sorted(shared_t_all),
                        },
                    }
                )

        campaigns.sort(key=lambda c: (-c["avg_bot_score"], -c["account_count"]))
        return campaigns
