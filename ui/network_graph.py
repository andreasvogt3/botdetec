"""Interactive NetworkX + Plotly coordination graph builder for campaigns."""

from __future__ import annotations

import itertools
import math
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

import networkx as nx
import plotly.graph_objects as go

from core.constants import normalize_bot_type
from core.text import parse_iso_datetime
from core.text_signals import normalize_text_fingerprint
from ui.access import format_public_handle
from ui.theme import EDGE_TYPE_STYLE, PALETTE, apply_plotly_theme

_EDGE_FILTER_TO_SIGNAL: dict[str, str | None] = {
    "Alle": None,
    "Text-Cluster": "shared_text_cluster",
    "Narrativ-Cluster": "narrative_cluster",
    "Ko-Aktivität": "cross_target_coactivity",
    "Copy-Paste": "cross_target_duplicate",
    "Sync-Burst": "sync_burst",
    "YouTube-Antwortkette": "youtube_reply_chain",
    "Reddit-Antwortkette": "reddit_reply_chain",
}

# Slight perpendicular offset when dual signals share the exact same edge (e.g. density 1.00)
_SIGNAL_OFFSET_MAP: dict[str, float] = {
    "shared_text_cluster": -0.018,
    "narrative_cluster": -0.028,
    "cross_target_coactivity": 0.028,
    "cross_target_duplicate": 0.012,
    "sync_burst": 0.018,
    "youtube_reply_chain": 0.0,
    "reddit_reply_chain": 0.0,
}


def _radial_text_position(x: float, y: float) -> str:
    """Choose outward Plotly textposition based on polar angle around origin."""
    angle_deg = math.degrees(math.atan2(y, x))
    if -22.5 <= angle_deg < 22.5:
        return "middle right"
    if 22.5 <= angle_deg < 67.5:
        return "top right"
    if 67.5 <= angle_deg < 112.5:
        return "top center"
    if 112.5 <= angle_deg < 157.5:
        return "top left"
    if angle_deg >= 157.5 or angle_deg < -157.5:
        return "middle left"
    if -157.5 <= angle_deg < -112.5:
        return "bottom left"
    if -112.5 <= angle_deg < -67.5:
        return "bottom center"
    return "bottom right"


def _add_graph_edge(graph: nx.Graph, u: str, v: str, signal: str) -> None:
    """Attach a coordination signal to edge ``(u, v)`` if both nodes exist in the graph."""
    if u == v or u not in graph or v not in graph:
        return
    if graph.has_edge(u, v):
        graph[u][v]["signals"].add(signal)
    else:
        graph.add_edge(u, v, signals={signal})


def _populate_cluster_and_coactivity_edges(
    graph: nx.Graph,
    campaign: Mapping[str, Any],
    campaign_posts: Sequence[Mapping[str, Any]],
    member_ids: Sequence[str],
) -> None:
    """Add text-cluster, narrative-cluster, and cross-target co-activity edges."""
    by_cluster: dict[str, set[str]] = defaultdict(set)
    by_narrative: dict[str, set[str]] = defaultdict(set)
    for post in campaign_posts:
        cid = post.get("cluster_id")
        if cid:
            by_cluster[str(cid)].add(str(post["account_id"]))
        nid = (post.get("nlp_metrics") or {}).get("narrative_cluster_id")
        if nid:
            by_narrative[str(nid)].add(str(post["account_id"]))

    for members in by_cluster.values():
        for u, v in itertools.combinations(sorted(members), 2):
            _add_graph_edge(graph, u, v, "shared_text_cluster")
    for members in by_narrative.values():
        if len(members) >= 3:
            for u, v in itertools.combinations(sorted(members), 2):
                _add_graph_edge(graph, u, v, "narrative_cluster")

    if str(campaign.get("target_context") or "").startswith("cross_target:"):
        targets_by_acc: dict[str, set[str]] = defaultdict(set)
        for post in campaign_posts:
            tctx = str(post.get("target_context") or "")
            if tctx:
                targets_by_acc[str(post["account_id"])].add(tctx)
        for u, v in itertools.combinations(sorted(member_ids), 2):
            if len(targets_by_acc.get(u, set()) & targets_by_acc.get(v, set())) >= 2:
                _add_graph_edge(graph, u, v, "cross_target_coactivity")
        _populate_cross_target_duplicate_edges(graph, campaign_posts)


def _populate_cross_target_duplicate_edges(
    graph: nx.Graph,
    campaign_posts: Sequence[Mapping[str, Any]],
) -> None:
    """Add cross_target_duplicate edges when >= 2 members share identical text across >= 2 targets."""
    by_fp: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for post in campaign_posts:
        fp = normalize_text_fingerprint(str(post.get("text") or ""), min_length=30)
        if not fp:
            continue
        aid = str(post.get("account_id") or "")
        ctx = str(post.get("target_context") or "")
        if aid and ctx:
            by_fp[fp].append((aid, ctx))
    for entries in by_fp.values():
        targets = {ctx for _, ctx in entries}
        accounts = sorted({aid for aid, _ in entries})
        if len(targets) >= 2 and 2 <= len(accounts) <= 80:
            for u, v in itertools.combinations(accounts, 2):
                _add_graph_edge(graph, u, v, "cross_target_duplicate")


def _populate_burst_and_reply_edges(
    graph: nx.Graph,
    campaign_posts: Sequence[Mapping[str, Any]],
    platform: str,
    burst_window_seconds: float,
) -> None:
    """Add synchronized burst edges and YouTube/Reddit reply-chain edges."""
    timed = [
        (
            dt,
            str(post["account_id"]),
            {str(t).lower() for t in (post.get("hashtags") or ())},
            bool((post.get("behavior_metrics") or {}).get("has_suspicious_url")),
        )
        for post in campaign_posts
        if (dt := parse_iso_datetime(post.get("published_at"))) is not None
    ]
    timed.sort(key=lambda item: item[0])

    for i, (dt_i, aid_i, tags_i, susp_i) in enumerate(timed):
        for j in range(i + 1, len(timed)):
            dt_j, aid_j, tags_j, susp_j = timed[j]
            if (dt_j - dt_i).total_seconds() > burst_window_seconds:
                break
            if aid_i == aid_j:
                continue
            if (susp_i and susp_j) or len(tags_i & tags_j) >= 2:
                _add_graph_edge(graph, aid_i, aid_j, "sync_burst")

    if platform in ("youtube", "reddit"):
        reply_sig = "youtube_reply_chain" if platform == "youtube" else "reddit_reply_chain"
        by_parent: dict[str, set[str]] = defaultdict(set)
        for post in campaign_posts:
            parent_id = post.get("parent_post_id")
            if post.get("is_reply") and parent_id:
                by_parent[str(parent_id)].add(str(post["account_id"]))
        for members in by_parent.values():
            for u, v in itertools.combinations(sorted(members), 2):
                _add_graph_edge(graph, u, v, reply_sig)


def _build_campaign_graph(
    campaign: Mapping[str, Any],
    accounts_by_id: Mapping[str, Mapping[str, Any]],
    campaign_posts: Sequence[Mapping[str, Any]],
    burst_window_seconds: float,
    *,
    privacy_mode: bool = False,
) -> tuple[nx.Graph, dict[str, list[Mapping[str, Any]]]]:
    """Build the campaign NetworkX graph and per-account post index."""
    member_ids = list(campaign.get("account_ids") or [])
    patient_zero_id = str(campaign.get("patient_zero_account_id") or "")
    platform = str(campaign.get("platform") or "")

    graph = nx.Graph()
    posts_by_acc: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for post in campaign_posts:
        posts_by_acc[str(post["account_id"])].append(post)

    for aid in member_ids:
        acc = accounts_by_id.get(aid) or {}
        graph.add_node(
            aid,
            handle=format_public_handle(
                aid,
                acc.get("handle"),
                str(acc.get("platform") or platform),
                privacy_mode=privacy_mode,
            ),
            bot_score=float(acc.get("bot_score") or 0.0),
            bot_type=normalize_bot_type(acc.get("bot_type")),
            post_count=len(posts_by_acc.get(aid, [])),
            is_patient_zero=(aid == patient_zero_id),
        )

    _populate_cluster_and_coactivity_edges(graph, campaign, campaign_posts, member_ids)
    _populate_burst_and_reply_edges(graph, campaign_posts, platform, burst_window_seconds)
    return graph, posts_by_acc


def _compute_graph_layout(graph: nx.Graph) -> dict[Any, Any]:
    """Compute a clean circular or spring layout based on node count and graph density."""
    n_nodes = graph.number_of_nodes()
    density = nx.density(graph) if n_nodes > 1 else 0.0
    if n_nodes <= 1:
        return {aid: (0.0, 0.0) for aid in graph.nodes()}
    if density >= 0.65 or n_nodes <= 12:
        return dict(nx.circular_layout(graph, scale=1.0))
    return dict(nx.spring_layout(graph, seed=42, k=1.25, scale=1.0))


def _build_edge_traces(
    graph: nx.Graph,
    pos: Mapping[Any, Any],
    allowed_sig: str | None,
) -> tuple[list[go.Scatter], dict[str, int]]:
    """Create Plotly line traces per coordination signal and return edge counts."""
    edge_traces: list[go.Scatter] = []
    edge_counts: Counter[str] = Counter()

    for sig_type, (color, label, dash_style) in EDGE_TYPE_STYLE.items():
        edge_x: list[float | None] = []
        edge_y: list[float | None] = []
        for u, v, edata in graph.edges(data=True):
            sigs = edata.get("signals", ())
            if sig_type not in sigs:
                continue
            edge_counts[sig_type] += 1
            if allowed_sig is not None and sig_type != allowed_sig:
                continue
            x0, y0 = float(pos[u][0]), float(pos[u][1])
            x1, y1 = float(pos[v][0]), float(pos[v][1])
            if allowed_sig is None and len(sigs) > 1:
                dx, dy = x1 - x0, y1 - y0
                length = math.hypot(dx, dy) or 1.0
                off = _SIGNAL_OFFSET_MAP.get(sig_type, 0.0)
                ox, oy = -dy / length * off, dx / length * off
                x0, y0, x1, y1 = x0 + ox, y0 + oy, x1 + ox, y1 + oy
            edge_x.extend([x0, x1, None])
            edge_y.extend([y0, y1, None])

        if edge_x:
            # Soft neon glow aura beneath the crisp signal edge
            edge_traces.append(
                go.Scatter(
                    x=edge_x,
                    y=edge_y,
                    mode="lines",
                    line={"width": 7.0, "color": color},
                    opacity=0.13,
                    hoverinfo="none",
                    showlegend=False,
                )
            )
            edge_traces.append(
                go.Scatter(
                    x=edge_x,
                    y=edge_y,
                    mode="lines",
                    name=label,
                    line={"width": 2.2 if dash_style == "solid" else 2.4, "color": color, "dash": dash_style},
                    opacity=0.78 if dash_style == "solid" else 0.90,
                    hoverinfo="none",
                )
            )

    return edge_traces, dict(edge_counts)


def _build_patient_zero_traces(
    pz_x: list[float],
    pz_y: list[float],
    pz_hover: list[str],
) -> list[go.Scatter]:
    """Build Patient Zero double focus rings and gold star marker trace."""
    return [
        go.Scatter(
            x=pz_x,
            y=pz_y,
            mode="markers",
            hoverinfo="skip",
            showlegend=False,
            marker={
                "symbol": "circle",
                "size": 66,
                "color": "rgba(56, 189, 248, 0.14)",
                "line": {"width": 1.6, "color": "rgba(56, 189, 248, 0.52)"},
            },
        ),
        go.Scatter(
            x=pz_x,
            y=pz_y,
            mode="markers",
            hoverinfo="skip",
            showlegend=False,
            marker={
                "symbol": "circle",
                "size": 48,
                "color": "rgba(250, 204, 21, 0.22)",
                "line": {"width": 1.4, "color": "rgba(250, 204, 21, 0.72)"},
            },
        ),
        go.Scatter(
            x=pz_x,
            y=pz_y,
            mode="markers",
            name="Frühester Account (Patient Zero)",
            hovertext=pz_hover,
            hoverinfo="text",
            marker={
                "symbol": "star",
                "size": 34,
                "color": PALETTE["gold"],
                "line": {"width": 2, "color": "#060B16"},
            },
        ),
    ]


def _build_node_and_label_traces(
    graph: nx.Graph,
    pos: Mapping[Any, Any],
    posts_by_acc: Mapping[str, Sequence[Mapping[str, Any]]],
    *,
    privacy_mode: bool = False,
) -> list[go.Scatter]:
    """Create luminous marker traces for campaign members, Patient Zero halo, and radial labels."""
    regular_x: list[float] = []
    regular_y: list[float] = []
    regular_hover: list[str] = []
    regular_size: list[int] = []
    regular_color: list[float] = []
    pz_x: list[float] = []
    pz_y: list[float] = []
    pz_hover: list[str] = []

    # Group radial outward labels by textposition so every handle sits cleanly outside the ring
    labels_by_pos: dict[str, tuple[list[float], list[float], list[str], list[str]]] = defaultdict(
        lambda: ([], [], [], [])
    )

    for aid, ndata in graph.nodes(data=True):
        x, y = float(pos[aid][0]), float(pos[aid][1])
        earliest = min(
            (dt for p in posts_by_acc.get(aid, []) if (dt := parse_iso_datetime(p.get("published_at"))) is not None),
            default=None,
        )
        earliest_str = earliest.strftime("%d.%m.%Y, %H:%M:%S UTC") if earliest else "-"
        degree = graph.degree(aid)
        id_line = "" if privacy_mode else f"Account-ID: {aid}<br>"
        hover_html = (
            f"<b>{ndata['handle']}</b>"
            f"{' (FRÜHESTER ACCOUNT / PATIENT ZERO)' if ndata['is_patient_zero'] else ''}<br>"
            f"{id_line}"
            f"Bot-Score: <b>{ndata['bot_score']:.1f}</b> ({ndata['bot_type']})<br>"
            f"Posts im Cluster: {ndata['post_count']} | Verbindungen: {degree}<br>"
            f"Erster Post: {earliest_str}"
        )

        # Place label radially outward beyond node marker
        dist = math.hypot(x, y)
        if dist > 1e-6:
            lx, ly = x * 1.15, y * 1.15
            tpos = _radial_text_position(x, y)
        else:
            lx, ly = 0.0, 0.16
            tpos = "top center"

        bx, by, bt, bc = labels_by_pos[tpos]
        bx.append(lx)
        by.append(ly)
        if ndata["is_patient_zero"]:
            pz_x.append(x)
            pz_y.append(y)
            pz_hover.append(hover_html)
            bt.append(f"★ {ndata['handle']}")
            bc.append("#FACC15")
        else:
            regular_x.append(x)
            regular_y.append(y)
            regular_hover.append(hover_html)
            regular_size.append(22 + min(14, ndata["post_count"] * 3))
            regular_color.append(ndata["bot_score"])
            bt.append(ndata["handle"])
            bc.append("#E2E8F0")

    traces: list[go.Scatter] = []
    if regular_x:
        # Soft radial node glow aura
        traces.append(
            go.Scatter(
                x=regular_x,
                y=regular_y,
                mode="markers",
                hoverinfo="skip",
                showlegend=False,
                marker={
                    "size": [s * 1.72 for s in regular_size],
                    "color": regular_color,
                    "colorscale": [
                        [0.0, "#14B8A6"],
                        [0.45, "#F59E0B"],
                        [0.75, "#EF4444"],
                        [1.0, "#DC2626"],
                    ],
                    "cmin": 0,
                    "cmax": 100,
                    "opacity": 0.22,
                    "line": {"width": 0},
                },
            )
        )
        traces.append(
            go.Scatter(
                x=regular_x,
                y=regular_y,
                mode="markers",
                name="Cluster-Accounts",
                hovertext=regular_hover,
                hoverinfo="text",
                marker={
                    "size": regular_size,
                    "color": regular_color,
                    "colorscale": [
                        [0.0, "#14B8A6"],
                        [0.45, "#F59E0B"],
                        [0.75, "#EF4444"],
                        [1.0, "#DC2626"],
                    ],
                    "cmin": 0,
                    "cmax": 100,
                    "showscale": True,
                    "colorbar": {"title": "Score", "thickness": 10, "len": 0.70},
                    "line": {"width": 1.8, "color": "#060B16"},
                },
            )
        )

    if pz_x:
        traces.extend(_build_patient_zero_traces(pz_x, pz_y, pz_hover))

    for tpos, (bx, by, bt, bc) in labels_by_pos.items():
        traces.append(
            go.Scatter(
                x=bx,
                y=by,
                mode="text",
                text=bt,
                textposition=tpos,
                textfont={"color": bc, "size": 11.5, "family": "JetBrains Mono, monospace"},
                hoverinfo="skip",
                showlegend=False,
            )
        )
    return traces


def build_campaign_network_figure(
    campaign: Mapping[str, Any],
    accounts_by_id: Mapping[str, Mapping[str, Any]],
    campaign_posts: Sequence[Mapping[str, Any]],
    *,
    burst_window_seconds: float = 60.0,
    edge_filter: str = "Alle",
    graph_title: str | None = None,
    privacy_mode: bool = False,
) -> tuple[go.Figure, dict[str, int]]:
    """Construct an interactive luminous constellation Plotly network graph with radial labels."""
    graph, posts_by_acc = _build_campaign_graph(
        campaign=campaign,
        accounts_by_id=accounts_by_id,
        campaign_posts=campaign_posts,
        burst_window_seconds=burst_window_seconds,
        privacy_mode=privacy_mode,
    )
    pos = _compute_graph_layout(graph)
    allowed_sig = _EDGE_FILTER_TO_SIGNAL.get(edge_filter)

    edge_traces, edge_counts = _build_edge_traces(graph, pos, allowed_sig)
    node_and_label_traces = _build_node_and_label_traces(
        graph, pos, posts_by_acc, privacy_mode=privacy_mode
    )

    fig = go.Figure(data=[*edge_traces, *node_and_label_traces])
    title_str = graph_title or f"Koordinations-Konstellation · {campaign.get('campaign_id')}"
    apply_plotly_theme(fig, height=540, title=title_str)
    fig.update_layout(
        plot_bgcolor="rgba(6, 11, 22, 0.72)",
        showlegend=True,
        hovermode="closest",
        xaxis={
            "showgrid": True,
            "gridcolor": "rgba(56, 189, 248, 0.055)",
            "gridwidth": 0.6,
            "zeroline": False,
            "showticklabels": False,
            "range": [-1.62, 1.62],
        },
        yaxis={
            "showgrid": True,
            "gridcolor": "rgba(56, 189, 248, 0.055)",
            "gridwidth": 0.6,
            "zeroline": False,
            "showticklabels": False,
            "range": [-1.42, 1.42],
            "scaleanchor": "x",
            "scaleratio": 1,
        },
        legend={"orientation": "h", "yanchor": "bottom", "y": -0.08, "xanchor": "left", "x": 0},
        margin={"t": 46, "b": 38, "l": 12, "r": 12},
    )
    return fig, edge_counts
