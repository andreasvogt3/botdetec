"""Interactive 60fps 3D Earth Globe Command Center bidirectional Streamlit component.

Renders a zero-CDN, self-contained 3D rotating Earth globe with real spherical dot-matrix
continents, glowing coastlines, orbital city lights, animated 3D geodesic telemetry arcs,
pulsing conflict hotspots, and floating frosted-glass HUD panels driven 100% by live
intelligence data. Uses ``st.components.v1.declare_component`` so every button inside the
globe HUD navigates natively via Streamlit without triggering iframe sandbox restrictions.
"""

from __future__ import annotations

import functools
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from core.geo_codes import ISO2_TO_COUNTRY
from core.text_signals import (
    CONFLICT_GLOBE_ANCHORS,
    CONFLICT_TOPIC_SHORT_LABELS,
    is_geopolitical_conflict,
    normalize_conflict_topic,
)
from ui.dashboard_data import (
    FILTER_ALL_TOPICS,
    VIEW_OVERVIEW,
)
from ui.globe_data import (
    COASTLINE_PATHS_B64,
    COUNTRY_BORDERS_B64,
    COUNTRY_CENTROIDS,
    EARTH_DOTS_B64,
    GLOBE_REGIONS,
    NIGHT_CITY_HUBS,
    resolve_region_for_coords,
)
from ui.visuals import severity_accent_color, topic_rate_accent

_COMPONENT_DIR = Path(__file__).resolve().parent / "components" / "globe_command"

_CONFLICT_ANCHORS: dict[str, tuple[float, float, str, int, int]] = CONFLICT_GLOBE_ANCHORS
_TOPIC_SHORT_LABELS: dict[str, str] = {
    FILTER_ALL_TOPICS: "Alle",
    **CONFLICT_TOPIC_SHORT_LABELS,
}

# Preserve compact origin hub table for backward compatibility while preferring full COUNTRY_CENTROIDS
_ORIGIN_HUBS: dict[str, tuple[float, float]] = {
    iso2: (lat, lon) for iso2, (lat, lon, _) in COUNTRY_CENTROIDS.items()
}


def _safe_json_for_script(data: Any) -> str:
    """Serialize JSON safely for inline <script> injection without closing-tag XSS vectors."""
    return json.dumps(data, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e")


@functools.lru_cache(maxsize=1)
def _load_component_template() -> str:
    """Read and cache the single-source-of-truth HTML/JS frontend template."""
    return (_COMPONENT_DIR / "index.html").read_text(encoding="utf-8")


@functools.lru_cache(maxsize=1)
def _get_streamlit_globe_component() -> Any:
    """Lazily declare the bidirectional Streamlit Custom Component."""
    import streamlit.components.v1 as components

    return components.declare_component("botdetec_globe_command", path=str(_COMPONENT_DIR))


def _build_country_nodes(
    origin_hotspots: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Build clickable OSINT origin-country nodes for Semantic Zoom on the 3D globe."""
    nodes: list[dict[str, Any]] = []
    seen: set[str] = set()
    for orig in list(origin_hotspots)[:40]:
        iso2 = str(orig.get("iso2") or "").strip().upper()
        if not iso2 or iso2 in seen:
            continue
        centroid = COUNTRY_CENTROIDS.get(iso2)
        if not centroid:
            continue
        seen.add(iso2)
        lat, lon, region_id = centroid
        country_name = str(orig.get("country") or "").strip()
        if not country_name and iso2 in ISO2_TO_COUNTRY:
            country_name = ISO2_TO_COUNTRY[iso2][1]
        bot_rate = float(orig.get("bot_rate_pct") or 0.0)
        nodes.append(
            {
                "iso2": iso2,
                "country": country_name or iso2,
                "lat": lat,
                "lon": lon,
                "regionId": region_id,
                "accounts": int(orig.get("accounts") or 0),
                "suspicious": int(orig.get("suspicious") or 0),
                "highRisk": int(orig.get("high_risk") or 0),
                "botRate": round(bot_rate, 1),
                "avgScore": round(float(orig.get("avg_score") or 0.0), 1),
                "lift": round(float(orig.get("lift") or 0.0), 2),
                "isOverrepresented": bool(orig.get("is_overrepresented")),
                "color": topic_rate_accent(bot_rate),
            }
        )
    return nodes[:36]


def _build_globe_arcs(
    conflicts: Sequence[Mapping[str, Any]],
    origin_hotspots: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Build 3D geodesic telemetry arcs linking origin hotspots and active conflict theaters."""
    arcs: list[dict[str, Any]] = []
    if not conflicts:
        return arcs

    origin_coords: list[tuple[str, str, float, float, str]] = []
    for orig in list(origin_hotspots)[:8]:
        iso2 = str(orig.get("iso2") or "").strip().upper()
        centroid = COUNTRY_CENTROIDS.get(iso2)
        if centroid:
            lat, lon, reg_id = centroid
            c_name = str(orig.get("country") or (ISO2_TO_COUNTRY[iso2][1] if iso2 in ISO2_TO_COUNTRY else iso2))
            origin_coords.append((iso2, c_name, lat, lon, reg_id))

    for idx, c in enumerate(conflicts[:5]):
        tgt_lat, tgt_lon = float(c["lat"]), float(c["lon"])
        tgt_reg = str(c.get("regionId") or resolve_region_for_coords(tgt_lat, tgt_lon))
        col = str(c["color"])
        added_for_conflict = 0
        for iso2, c_name, olat, olon, oreg in origin_coords:
            if abs(olat - tgt_lat) + abs(olon - tgt_lon) < 5.0:
                continue
            arcs.append(
                {
                    "fromLat": olat,
                    "fromLon": olon,
                    "toLat": tgt_lat,
                    "toLon": tgt_lon,
                    "topic": c["topic"],
                    "fromIso": iso2,
                    "fromCountry": c_name,
                    "fromRegion": oreg,
                    "toRegion": tgt_reg,
                    "color": col,
                    "speed": round(0.14 + (len(arcs) % 4) * 0.035, 3),
                    "phase": round((len(arcs) * 0.23) % 1.0, 2),
                }
            )
            added_for_conflict += 1
            if added_for_conflict >= (3 if idx == 0 else 2):
                break

    if len(arcs) < 3 and len(conflicts) >= 2:
        for i in range(min(4, len(conflicts) - 1)):
            src = conflicts[i + 1]
            dst = conflicts[0]
            arcs.append(
                {
                    "fromLat": float(src["lat"]),
                    "fromLon": float(src["lon"]),
                    "toLat": float(dst["lat"]),
                    "toLon": float(dst["lon"]),
                    "topic": dst["topic"],
                    "fromIso": src["shortLabel"],
                    "fromCountry": src["topic"],
                    "fromRegion": str(src.get("regionId") or ""),
                    "toRegion": str(dst.get("regionId") or ""),
                    "color": str(dst["color"]),
                    "speed": round(0.15 + i * 0.03, 3),
                    "phase": round(i * 0.31, 2),
                }
            )
    return arcs[:18]


def _build_globe_regions_summary(
    conflicts: Sequence[Mapping[str, Any]],
    country_nodes: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Aggregate live OSINT telemetry per clickable macro-region for the Sector Inspector HUD."""
    regions_out: list[dict[str, Any]] = []
    for reg in GLOBE_REGIONS:
        reg_conflicts = [c for c in conflicts if c.get("regionId") == reg.id]
        reg_countries = [cn for cn in country_nodes if cn.get("regionId") == reg.id]

        country_accounts = sum(int(cn["accounts"]) for cn in reg_countries)
        country_susp = sum(int(cn["suspicious"]) for cn in reg_countries)
        country_high = sum(int(cn["highRisk"]) for cn in reg_countries)

        conflict_accounts = sum(int(c["accounts"]) for c in reg_conflicts)
        conflict_susp = sum(int(c["suspicious"]) for c in reg_conflicts)
        conflict_high = sum(int(c["highRisk"]) for c in reg_conflicts)

        # Prefer country-level accounts when available, otherwise fall back to regional conflict counts
        accounts = country_accounts if country_accounts > 0 else conflict_accounts
        suspicious = country_susp if country_accounts > 0 else conflict_susp
        high_risk = country_high if country_accounts > 0 else conflict_high
        bot_rate = round((suspicious / accounts * 100.0), 1) if accounts > 0 else 0.0
        peak_rate = max(
            [bot_rate, *(float(c.get("botRate") or 0.0) for c in reg_conflicts)],
            default=0.0,
        )
        has_activity = bool(reg_conflicts or reg_countries)

        regions_out.append(
            {
                "id": reg.id,
                "name": reg.name,
                "shortLabel": reg.short_label,
                "lat": reg.lat,
                "lon": reg.lon,
                "zoom": reg.zoom,
                "mapPreset": reg.map_preset,
                "bounds": {
                    "latMin": reg.lat_min,
                    "latMax": reg.lat_max,
                    "lonMin": reg.lon_min,
                    "lonMax": reg.lon_max,
                },
                "accounts": accounts,
                "suspicious": suspicious,
                "highRisk": high_risk,
                "botRate": bot_rate,
                "conflictCount": len(reg_conflicts),
                "countryCount": len(reg_countries),
                "hasActivity": has_activity,
                "accent": topic_rate_accent(peak_rate) if has_activity else "#64748B",
            }
        )
    return regions_out


def build_globe_stage_payload(
    *,
    briefing: Mapping[str, Any],
    total_accounts_all: int,
    total_posts_all: int,
    available_topics: Sequence[str],
    active_topic: str = FILTER_ALL_TOPICS,
    active_view: str = VIEW_OVERVIEW,
    logo_uri: str = "",
) -> dict[str, Any]:
    """Assemble a compact, PII-free JSON payload for the 3D Globe Command Center stage."""
    summary = briefing.get("summary") or {}
    narr = briefing.get("narratives") or {}
    trends = briefing.get("trends") or {}
    origin_hotspots = (briefing.get("origin") or {}).get("country_hotspots") or []

    raw_conflicts = list(narr.get("conflict_breakdown") or ())
    geo_conflicts = [
        c
        for c in raw_conflicts
        if is_geopolitical_conflict(str(c.get("topic") or ""))
        and normalize_conflict_topic(str(c.get("topic") or "")) in _CONFLICT_ANCHORS
    ]
    non_conflict_rows = [
        c for c in raw_conflicts if not is_geopolitical_conflict(str(c.get("topic") or ""))
    ]

    conflicts: list[dict[str, Any]] = []
    for row in geo_conflicts[:5]:
        topic = normalize_conflict_topic(str(row.get("topic") or "Sonstiges"))
        lat, lon, short_lbl, ldx, ldy = _CONFLICT_ANCHORS.get(topic, (48.0, 15.0, topic[:14], 0, -14))
        bot_rate = float(row.get("bot_rate_pct") or 0.0)
        conflicts.append(
            {
                "topic": topic,
                "shortLabel": short_lbl,
                "lat": lat,
                "lon": lon,
                "regionId": resolve_region_for_coords(lat, lon),
                "labelDx": ldx,
                "labelDy": ldy,
                "botRate": round(bot_rate, 1),
                "suspicious": int(row.get("suspicious") or 0),
                "accounts": int(row.get("accounts") or 0),
                "highRisk": int(row.get("high_risk") or 0),
                "campaigns": int(row.get("campaigns") or 0),
                "threatScore": float(row.get("threat_score") or min(100.0, bot_rate * 1.6)),
                "color": topic_rate_accent(bot_rate),
                "sparkline": [int(v) for v in (row.get("daily_sparkline") or ())][-12:],
                "platforms": {
                    "youtube": int((row.get("platforms") or {}).get("youtube", 0)),
                    "x": int((row.get("platforms") or {}).get("x", 0)),
                    "reddit": int((row.get("platforms") or {}).get("reddit", 0)),
                },
                "keywords": [str(k) for k in (row.get("top_keywords") or ())[:3]],
            }
        )

    non_conflicts: list[dict[str, Any]] = []
    seen_non_conf: set[str] = set()
    for row in non_conflict_rows:
        topic = normalize_conflict_topic(str(row.get("topic") or "Sonstiges"))
        if topic in seen_non_conf:
            continue
        seen_non_conf.add(topic)
        bot_rate = float(row.get("bot_rate_pct") or 0.0)
        non_conflicts.append(
            {
                "topic": topic,
                "shortLabel": _TOPIC_SHORT_LABELS.get(topic, topic[:14]),
                "botRate": round(bot_rate, 1),
                "suspicious": int(row.get("suspicious") or 0),
                "accounts": int(row.get("accounts") or 0),
                "color": topic_rate_accent(bot_rate),
            }
        )

    plat_short = {"youtube": "YT", "reddit": "RD", "x": "X"}
    narratives: list[dict[str, Any]] = []
    for item in list(narr.get("active_narratives") or ())[:6]:
        avg_sc = float(item.get("avg_bot_score") or item.get("threat_pct") or 0.0)
        raw_plat = str(item.get("platform") or "x").lower()
        narr_topic = normalize_conflict_topic(str(item.get("conflict_topic") or "Sonstiges"))
        anchor = _CONFLICT_ANCHORS.get(narr_topic)
        narr_region = resolve_region_for_coords(anchor[0], anchor[1]) if anchor else ""
        narratives.append(
            {
                "label": str(item.get("label") or "-")[:34],
                "topic": narr_topic,
                "regionId": narr_region,
                "platform": plat_short.get(raw_plat, raw_plat.upper()[:2]),
                "accounts": int(item.get("accounts") or 0),
                "posts": int(item.get("posts") or 0),
                "avgScore": round(avg_sc, 0),
                "summary": str(item.get("summary") or "")[:135],
                "color": severity_accent_color(avg_sc),
            }
        )

    country_nodes = _build_country_nodes(origin_hotspots)
    regions = _build_globe_regions_summary(conflicts, country_nodes)

    susp_rate = float(summary.get("suspicious_rate_pct") or 0.0)
    high_rate = float(summary.get("high_risk_rate_pct") or 0.0)
    camps_cnt = int(summary.get("campaigns_count") or 0)
    threat_index = round(min(100.0, max(8.0, susp_rate * 1.15 + high_rate * 1.4 + min(22.0, camps_cnt * 3.0))), 0)
    if int(summary.get("suspicious_count") or 0) == 0:
        threat_index = 0.0

    # Keep top globe pill bar strictly focused on geopolitical conflicts; non-conflict themes live in nonConflicts
    norm_available_conflicts: list[str] = []
    for raw_t in available_topics:
        nt = normalize_conflict_topic(raw_t)
        if is_geopolitical_conflict(nt) and nt not in norm_available_conflicts:
            norm_available_conflicts.append(nt)
    prioritized_topics: list[str] = [str(c["topic"]) for c in conflicts if c["topic"] in norm_available_conflicts]
    for topic in norm_available_conflicts:
        if topic not in prioritized_topics:
            prioritized_topics.append(topic)
    topic_pills = [FILTER_ALL_TOPICS, *prioritized_topics[:6]]
    topic_pill_items = [
        {"topic": t, "short": _TOPIC_SHORT_LABELS.get(t, t[:13])}
        for t in topic_pills
    ]

    return {
        "logoUri": logo_uri,
        "totalAccounts": int(total_accounts_all),
        "totalPosts": int(total_posts_all),
        "scopedSuspicious": int(summary.get("suspicious_count") or 0),
        "scopedHighRisk": int(summary.get("high_risk_count") or 0),
        "campaignsCount": camps_cnt,
        "riskLevel": str(summary.get("risk_level") or "MODERAT"),
        "riskColor": severity_accent_color(threat_index),
        "threatIndex": int(threat_index),
        "confidence": str(summary.get("confidence_level") or "Mittel"),
        "trendDir": str(trends.get("direction") or "Stabil"),
        "trendDelta": float(trends.get("delta_pp") or 0.0),
        "activeTopic": active_topic,
        "activeView": active_view,
        "allTopicsLabel": FILTER_ALL_TOPICS,
        "topicPills": topic_pills,
        "topicPillItems": topic_pill_items,
        "conflicts": conflicts,
        "nonConflicts": non_conflicts,
        "countryNodes": country_nodes,
        "regions": regions,
        "arcs": _build_globe_arcs(conflicts, origin_hotspots),
        "narratives": narratives,
    }


def render_globe_command_component(
    payload: Mapping[str, Any],
    *,
    height: int = 580,
    key: str = "ov_globe_command",
) -> dict[str, Any] | None:
    """Render the interactive 3D Globe Command Center as a bidirectional Streamlit component."""
    component_fn = _get_streamlit_globe_component()
    result = component_fn(
        payload=dict(payload),
        earthDotsB64=EARTH_DOTS_B64,
        coastlinePathsB64=COASTLINE_PATHS_B64,
        countryBordersB64=COUNTRY_BORDERS_B64,
        cityHubs=list(NIGHT_CITY_HUBS),
        height=int(height),
        key=key,
        default=None,
    )
    return result if isinstance(result, dict) else None


def build_globe_command_stage_html(payload: Mapping[str, Any], *, height: int = 580) -> str:
    """Build a standalone HTML document for offline previews and unit tests."""
    standalone_args = {
        "payload": dict(payload),
        "earthDotsB64": EARTH_DOTS_B64,
        "coastlinePathsB64": COASTLINE_PATHS_B64,
        "countryBordersB64": COUNTRY_BORDERS_B64,
        "cityHubs": list(NIGHT_CITY_HUBS),
        "height": int(height),
    }
    inject = f"<script>window.__STANDALONE_ARGS__ = {_safe_json_for_script(standalone_args)};</script>"
    return _load_component_template().replace("<!-- STANDALONE_INJECT -->", inject, 1)
