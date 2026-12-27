"""Interactive 60fps HTML5 Canvas Force-Directed Neon Physics Constellation component.

Reuses the exact NetworkX coordination graph from ``ui.network_graph`` so edge signals,
privacy-mode handle redaction, and Patient Zero attribution stay 100% consistent.
Uses ``st.components.v1.declare_component`` so clicking any node opens its Account Dossier
natively inside Streamlit without iframe top-navigation errors.
"""

from __future__ import annotations

import functools
import json
import math
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from ui.network_graph import _build_campaign_graph
from ui.theme import EDGE_TYPE_STYLE
from ui.visuals import severity_accent_color

_COMPONENT_DIR = Path(__file__).resolve().parent / "components" / "constellation"


def _safe_json(data: Any) -> str:
    """Serialize JSON safely for inline <script> injection without closing-tag XSS vectors."""
    return json.dumps(data, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e")


@functools.lru_cache(maxsize=1)
def _load_component_template() -> str:
    """Read and cache the single-source-of-truth HTML/JS frontend template."""
    return (_COMPONENT_DIR / "index.html").read_text(encoding="utf-8")


@functools.lru_cache(maxsize=1)
def _get_streamlit_constellation_component() -> Any:
    """Lazily declare the bidirectional Streamlit Custom Component."""
    import streamlit.components.v1 as components

    return components.declare_component("botdetec_constellation", path=str(_COMPONENT_DIR))


def build_constellation_payload(
    campaign: Mapping[str, Any],
    accounts_by_id: Mapping[str, Mapping[str, Any]],
    campaign_posts: Sequence[Mapping[str, Any]],
    *,
    title: str = "",
    privacy_mode: bool = False,
) -> tuple[dict[str, Any], dict[str, int]]:
    """Build a compact JSON payload of nodes and edges for the 60fps Canvas Physics Constellation."""
    graph, _ = _build_campaign_graph(
        campaign=campaign,
        accounts_by_id=accounts_by_id,
        campaign_posts=campaign_posts,
        burst_window_seconds=60.0,
        privacy_mode=privacy_mode,
    )

    nodes: list[dict[str, Any]] = []
    node_idx: dict[str, int] = {}
    ordered_ids = list(graph.nodes())
    total_n = max(1, len(ordered_ids))

    for i, aid in enumerate(ordered_ids):
        ndata = graph.nodes[aid]
        is_pz = bool(ndata.get("is_patient_zero"))
        angle = (2.0 * math.pi * i) / total_n
        radius = 0.0 if is_pz else 0.72
        score = float(ndata.get("bot_score") or 0.0)
        node_idx[aid] = i
        nodes.append(
            {
                "id": aid,
                "handle": str(ndata.get("handle") or aid),
                "score": round(score, 1),
                "botType": str(ndata.get("bot_type") or ""),
                "posts": int(ndata.get("post_count") or 0),
                "degree": int(graph.degree(aid)),
                "isPz": is_pz,
                "color": "#FACC15" if is_pz else severity_accent_color(score),
                "ix": round(math.cos(angle) * radius, 4),
                "iy": round(math.sin(angle) * radius, 4),
            }
        )

    edges: list[dict[str, Any]] = []
    edge_counts: Counter[str] = Counter()
    for u, v, edata in graph.edges(data=True):
        if u not in node_idx or v not in node_idx:
            continue
        for sig in sorted(edata.get("signals") or ()):
            edge_counts[sig] += 1
            col, lbl, _ = EDGE_TYPE_STYLE.get(sig, ("#38BDF8", sig, "solid"))
            edges.append(
                {
                    "s": node_idx[u],
                    "t": node_idx[v],
                    "sig": sig,
                    "color": col,
                    "label": lbl,
                    "phase": round((len(edges) * 0.19) % 1.0, 2),
                }
            )

    legend = [
        {"sig": sig, "label": EDGE_TYPE_STYLE[sig][1], "color": EDGE_TYPE_STYLE[sig][0], "count": edge_counts[sig]}
        for sig in EDGE_TYPE_STYLE
        if edge_counts.get(sig, 0) > 0
    ]
    payload = {
        "title": title or f"Kampagnen-Konstellation · {campaign.get('campaign_id')}",
        "nodes": nodes,
        "edges": edges,
        "legend": legend,
        "privacyMode": privacy_mode,
    }
    return payload, dict(edge_counts)


def render_constellation_component(
    payload: Mapping[str, Any],
    *,
    height: int = 520,
    key: str = "camp_constellation",
) -> dict[str, Any] | None:
    """Render the interactive 60fps Physics Constellation as a bidirectional Streamlit component."""
    component_fn = _get_streamlit_constellation_component()
    result = component_fn(
        payload=dict(payload),
        height=int(height),
        key=key,
        default=None,
    )
    return result if isinstance(result, dict) else None


def build_constellation_stage_html(payload: Mapping[str, Any], *, height: int = 520) -> str:
    """Build a standalone HTML document for offline previews and unit tests."""
    standalone_args = {"payload": dict(payload), "height": int(height)}
    inject = f"<script>window.__STANDALONE_ARGS__ = {_safe_json(standalone_args)};</script>"
    return _load_component_template().replace("<!-- STANDALONE_INJECT -->", inject, 1)
