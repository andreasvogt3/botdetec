"""Interactive 60fps 3D Earth Globe Command Center HTML5/Canvas stage for botdetec.

Renders a zero-CDN, self-contained Cloudflare-Radar / Cybermap-inspired 3D rotating Earth
globe with real spherical dot-matrix continents, glowing coastlines, orbital city lights,
animated 3D geodesic telemetry arcs, pulsing conflict hotspots, and floating frosted-glass
HUD panels driven 100% by live Neon PostgreSQL intelligence data.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from ui.dashboard_data import (
    FILTER_ALL_TOPICS,
    VIEW_INVESTIGATION,
    VIEW_NETWORKS,
    VIEW_OVERVIEW,
    VIEW_SYSTEM,
)
from ui.globe_data import EARTH_DOTS_B64, NIGHT_CITY_HUBS
from ui.visuals import severity_accent_color, topic_rate_accent

_CONFLICT_ANCHORS: dict[str, tuple[float, float, str]] = {
    "Ukraine / Russland": (49.4, 31.4, "Ukraine / RU"),
    "Nahost / Israel-Gaza": (31.5, 34.8, "Nahost"),
    "Iran": (33.2, 52.8, "Iran"),
    "Taiwan / China": (23.7, 121.0, "Taiwan / CN"),
    "Innenpolitik & Medien": (51.2, 10.4, "Innenpolitik"),
    "Krypto / Finanzen": (40.7, -74.0, "Krypto"),
}

_ORIGIN_HUBS: dict[str, tuple[float, float]] = {
    "DE": (51.2, 10.4),
    "US": (39.5, -98.4),
    "RU": (56.5, 42.0),
    "GB": (54.0, -2.5),
    "FR": (46.6, 2.2),
    "UA": (49.0, 31.2),
    "IL": (31.5, 34.8),
    "IR": (32.8, 53.5),
    "CN": (35.0, 104.0),
    "TR": (39.0, 35.2),
    "PL": (52.1, 19.1),
    "NL": (52.2, 5.3),
    "CA": (56.1, -106.3),
    "BR": (-14.2, -51.9),
    "IN": (21.1, 78.9),
    "AU": (-25.3, 133.8),
    "AT": (47.6, 14.5),
    "CH": (46.8, 8.2),
}


def _safe_json_for_script(data: Any) -> str:
    """Serialize JSON safely for inline <script> injection without closing-tag XSS vectors."""
    return json.dumps(data, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e")


def _build_globe_arcs(
    conflicts: Sequence[Mapping[str, Any]],
    origin_hotspots: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Build 3D geodesic telemetry arcs linking origin hotspots and active conflict theaters."""
    arcs: list[dict[str, Any]] = []
    if not conflicts:
        return arcs

    origin_coords: list[tuple[str, float, float]] = []
    for orig in list(origin_hotspots)[:6]:
        iso2 = str(orig.get("iso2") or "").upper()
        pos = _ORIGIN_HUBS.get(iso2)
        if pos:
            origin_coords.append((iso2, pos[0], pos[1]))

    for idx, c in enumerate(conflicts[:4]):
        tgt_lat, tgt_lon = float(c["lat"]), float(c["lon"])
        col = str(c["color"])
        added_for_conflict = 0
        for iso2, olat, olon in origin_coords:
            if abs(olat - tgt_lat) + abs(olon - tgt_lon) < 6.0:
                continue
            arcs.append(
                {
                    "fromLat": olat,
                    "fromLon": olon,
                    "toLat": tgt_lat,
                    "toLon": tgt_lon,
                    "topic": c["topic"],
                    "fromIso": iso2,
                    "color": col,
                    "speed": round(0.14 + (len(arcs) % 4) * 0.035, 3),
                    "phase": round((len(arcs) * 0.23) % 1.0, 2),
                }
            )
            added_for_conflict += 1
            if added_for_conflict >= (3 if idx == 0 else 2):
                break

    # Supplement with inter-theater coordination arcs if origin countries are sparse (e.g. Reddit-only)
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
                    "color": str(dst["color"]),
                    "speed": round(0.15 + i * 0.03, 3),
                    "phase": round(i * 0.31, 2),
                }
            )
    return arcs[:14]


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
    ordered_conflicts = [c for c in raw_conflicts if str(c.get("topic") or "") != "Sonstiges"]
    if not ordered_conflicts:
        ordered_conflicts = raw_conflicts

    conflicts: list[dict[str, Any]] = []
    for row in ordered_conflicts[:6]:
        topic = str(row.get("topic") or "Sonstiges")
        lat, lon, short_lbl = _CONFLICT_ANCHORS.get(topic, (48.0, 15.0, topic[:14]))
        bot_rate = float(row.get("bot_rate_pct") or 0.0)
        conflicts.append(
            {
                "topic": topic,
                "shortLabel": short_lbl,
                "lat": lat,
                "lon": lon,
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

    plat_short = {"youtube": "YT", "reddit": "RD", "x": "X"}
    narratives: list[dict[str, Any]] = []
    for item in list(narr.get("active_narratives") or ())[:3]:
        avg_sc = float(item.get("avg_bot_score") or item.get("threat_pct") or 0.0)
        raw_plat = str(item.get("platform") or "x").lower()
        narratives.append(
            {
                "label": str(item.get("label") or "-")[:34],
                "topic": str(item.get("conflict_topic") or "Sonstiges"),
                "platform": plat_short.get(raw_plat, raw_plat.upper()[:2]),
                "accounts": int(item.get("accounts") or 0),
                "posts": int(item.get("posts") or 0),
                "avgScore": round(avg_sc, 0),
                "summary": str(item.get("summary") or "")[:135],
                "color": severity_accent_color(avg_sc),
            }
        )

    susp_rate = float(summary.get("suspicious_rate_pct") or 0.0)
    high_rate = float(summary.get("high_risk_rate_pct") or 0.0)
    camps_cnt = int(summary.get("campaigns_count") or 0)
    threat_index = round(min(100.0, max(8.0, susp_rate * 1.15 + high_rate * 1.4 + min(22.0, camps_cnt * 3.0))), 0)
    if int(summary.get("suspicious_count") or 0) == 0:
        threat_index = 0.0

    topic_pills = [FILTER_ALL_TOPICS, *[t for t in available_topics if t != "Sonstiges"][:5]]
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
        "allTopicsLabel": FILTER_ALL_TOPICS,
        "topicPills": topic_pills,
        "conflicts": conflicts,
        "arcs": _build_globe_arcs(conflicts, origin_hotspots),
        "narratives": narratives,
        "navViews": [
            {"label": "Lagebild", "view": VIEW_OVERVIEW, "active": active_view == VIEW_OVERVIEW},
            {"label": "Netzwerke", "view": VIEW_NETWORKS, "active": active_view == VIEW_NETWORKS},
            {"label": "Ermittlung", "view": VIEW_INVESTIGATION, "active": active_view == VIEW_INVESTIGATION},
            {"label": "System", "view": VIEW_SYSTEM, "active": active_view == VIEW_SYSTEM},
        ],
    }


def build_globe_command_stage_html(payload: Mapping[str, Any]) -> str:
    """Build the self-contained 60fps 3D Earth Globe Command Center HTML document."""
    payload_json = _safe_json_for_script(payload)
    cities_json = _safe_json_for_script(list(NIGHT_CITY_HUBS))
    dots_b64 = EARTH_DOTS_B64

    return f"""<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: 100%; height: 100%; overflow: hidden;
    background: #030711;
    color: #E2E8F0;
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
    -webkit-font-smoothing: antialiased;
    user-select: none;
  }}
  .mono {{ font-family: 'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, monospace; font-variant-numeric: tabular-nums; }}

  .stage {{
    position: relative;
    width: 100%; height: 100%;
    border-radius: 18px;
    overflow: hidden;
    background:
      radial-gradient(circle at 50% 50%, rgba(14, 55, 102, 0.34) 0%, rgba(5, 13, 30, 0.92) 48%, #030711 100%);
    border: 1px solid rgba(56, 189, 248, 0.22);
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.06), inset 0 0 80px rgba(3,7,17,0.85);
  }}
  #globeCanvas {{
    position: absolute; inset: 0; width: 100%; height: 100%;
    cursor: grab;
  }}
  #globeCanvas:active {{ cursor: grabbing; }}

  /* Floating Top Command Bar */
  .top-hud {{
    position: absolute; top: 14px; left: 16px; right: 16px;
    display: flex; align-items: center; justify-content: space-between; gap: 12px;
    z-index: 10; pointer-events: none;
  }}
  .top-hud > * {{ pointer-events: auto; }}
  .brand-pill {{
    display: flex; align-items: center; gap: 8px; flex-shrink: 0; white-space: nowrap;
    background: rgba(6, 13, 28, 0.76);
    backdrop-filter: blur(14px); -webkit-backdrop-filter: blur(14px);
    border: 1px solid rgba(56, 189, 248, 0.24);
    border-radius: 999px;
    padding: 5px 11px 5px 7px;
    box-shadow: 0 8px 28px rgba(0, 0, 0, 0.45);
  }}
  .brand-logo {{
    width: 28px; height: 28px; border-radius: 50%; flex-shrink: 0;
    filter: drop-shadow(0 0 10px rgba(56, 189, 248, 0.45));
  }}
  .brand-name {{ font-size: 12px; font-weight: 800; letter-spacing: 0.05em; color: #F8FAFC; white-space: nowrap; }}
  .live-chip {{
    display: inline-flex; align-items: center; gap: 5px; white-space: nowrap;
    font-size: 10px; font-weight: 600; color: #6EE7B7;
    background: rgba(16, 185, 129, 0.14);
    border: 1px solid rgba(16, 185, 129, 0.34);
    border-radius: 999px; padding: 2px 8px;
  }}
  .pulse-dot {{
    width: 6px; height: 6px; border-radius: 50%; flex-shrink: 0;
    background: var(--dot, #10B981);
    box-shadow: 0 0 8px var(--dot, #10B981);
    animation: pulse 2s ease-in-out infinite;
  }}
  @keyframes pulse {{
    0%, 100% {{ opacity: 1; transform: scale(1); }}
    50% {{ opacity: 0.45; transform: scale(1.3); }}
  }}

  .topic-bar {{
    display: flex; align-items: center; gap: 3px;
    background: rgba(6, 13, 28, 0.76);
    backdrop-filter: blur(14px); -webkit-backdrop-filter: blur(14px);
    border: 1px solid rgba(148, 163, 184, 0.18);
    border-radius: 999px; padding: 3px;
    min-width: 0; overflow-x: auto; scrollbar-width: none;
    box-shadow: 0 8px 28px rgba(0, 0, 0, 0.45);
  }}
  .topic-bar::-webkit-scrollbar {{ display: none; }}
  .topic-pill {{
    border: 1px solid transparent; background: transparent;
    color: #94A3B8; font-size: 11px; font-weight: 600;
    padding: 4px 10px; border-radius: 999px; cursor: pointer;
    white-space: nowrap; transition: all 0.18s ease;
  }}
  .topic-pill:hover {{ color: #F8FAFC; background: rgba(56, 189, 248, 0.10); }}
  .topic-pill.active {{
    color: #F8FAFC;
    background: rgba(56, 189, 248, 0.18);
    border-color: rgba(56, 189, 248, 0.52);
    box-shadow: 0 0 14px rgba(56, 189, 248, 0.25);
  }}

  .status-cluster {{
    display: flex; align-items: center; gap: 6px; flex-shrink: 0;
  }}
  .hud-mini-pill {{
    display: inline-flex; align-items: center; gap: 6px; white-space: nowrap;
    background: rgba(6, 13, 28, 0.76);
    backdrop-filter: blur(14px); -webkit-backdrop-filter: blur(14px);
    border: 1px solid rgba(148, 163, 184, 0.18);
    border-radius: 999px; padding: 5px 10px;
    font-size: 10.5px; color: #CBD5E1;
  }}

  /* Left Floating Glass HUD */
  .left-hud {{
    position: absolute; left: 16px; top: 76px; width: 248px;
    z-index: 10;
    background: linear-gradient(165deg, rgba(9, 17, 34, 0.76) 0%, rgba(5, 10, 22, 0.72) 100%);
    backdrop-filter: blur(16px); -webkit-backdrop-filter: blur(16px);
    border: 1px solid rgba(56, 189, 248, 0.18);
    border-radius: 16px; padding: 14px;
    box-shadow: 0 14px 40px rgba(0, 0, 0, 0.52), inset 0 1px 0 rgba(255,255,255,0.06);
  }}
  .gauge-wrap {{
    display: flex; flex-direction: column; align-items: center;
    padding-bottom: 12px; margin-bottom: 12px;
    border-bottom: 1px solid rgba(148, 163, 184, 0.12);
  }}
  .hud-kicker {{
    font-size: 10px; font-weight: 700; letter-spacing: 0.10em;
    text-transform: uppercase; color: #7DD3FC; margin-bottom: 8px;
    display: flex; justify-content: space-between; align-items: center;
  }}
  .narr-list {{ display: flex; flex-direction: column; gap: 7px; }}
  .narr-item {{
    background: rgba(4, 9, 20, 0.62);
    border: 1px solid rgba(148, 163, 184, 0.12);
    border-radius: 10px; padding: 7px 9px;
    transition: border-color 0.16s ease, transform 0.16s ease;
    cursor: pointer;
  }}
  .narr-item:hover {{
    border-color: rgba(56, 189, 248, 0.42);
    transform: translateX(2px);
  }}
  .narr-top {{ display: flex; align-items: center; justify-content: space-between; gap: 6px; }}
  .narr-lbl {{
    display: flex; align-items: center; gap: 6px; min-width: 0;
    font-size: 11.5px; font-weight: 600; color: #F1F5F9;
  }}
  .narr-lbl span:last-child {{ white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .narr-dot {{ width: 6px; height: 6px; border-radius: 50%; flex-shrink: 0; }}
  .narr-sub {{
    display: flex; justify-content: space-between; margin-top: 3px;
    font-size: 9.8px; color: #94A3B8;
  }}
  .narr-desc {{
    font-size: 9.8px; color: #94A3B8; line-height: 1.32;
    margin-top: 3px;
    display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
  }}

  /* Right Floating Conflict Brennpunkte Deck */
  .right-hud {{
    position: absolute; right: 16px; top: 76px; width: 294px;
    z-index: 10;
    background: linear-gradient(165deg, rgba(9, 17, 34, 0.76) 0%, rgba(5, 10, 22, 0.72) 100%);
    backdrop-filter: blur(16px); -webkit-backdrop-filter: blur(16px);
    border: 1px solid rgba(56, 189, 248, 0.18);
    border-radius: 16px; padding: 14px;
    box-shadow: 0 14px 40px rgba(0, 0, 0, 0.52), inset 0 1px 0 rgba(255,255,255,0.06);
  }}
  .conflict-stack {{ display: flex; flex-direction: column; gap: 9px; }}
  .c-card {{
    background: linear-gradient(145deg, rgba(12, 22, 42, 0.80) 0%, rgba(5, 11, 24, 0.78) 100%);
    border: 1px solid rgba(148, 163, 184, 0.14);
    border-left: 3px solid var(--sev, #38BDF8);
    border-radius: 12px; padding: 9px 11px;
    cursor: pointer; position: relative; overflow: hidden;
    transition: all 0.18s ease;
  }}
  .c-card:hover, .c-card.active {{
    border-color: var(--sev, #38BDF8);
    box-shadow: 0 0 20px color-mix(in srgb, var(--sev, #38BDF8) 26%, transparent);
    transform: translateY(-1px);
  }}
  .c-head {{ display: flex; justify-content: space-between; align-items: baseline; gap: 6px; }}
  .c-title {{ font-size: 12.5px; font-weight: 700; color: #F8FAFC; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .c-rate {{ font-size: 12.5px; font-weight: 700; color: var(--sev, #38BDF8); flex-shrink: 0; }}
  .c-spark {{ margin: 5px 0 4px 0; display: block; width: 100%; height: 28px; }}
  .c-foot {{ display: flex; justify-content: space-between; align-items: center; gap: 6px; font-size: 10px; color: #94A3B8; }}
  .c-plats {{ display: flex; gap: 7px; align-items: center; }}
  .c-plat {{ display: inline-flex; align-items: center; gap: 3px; font-weight: 600; }}
  .c-plat i {{ width: 5px; height: 5px; border-radius: 50%; display: inline-block; }}
  .c-open {{ color: #7DD3FC; font-weight: 600; opacity: 0.85; }}

  /* Floating Focus Callout Banner (when a conflict is locked on globe) */
  .focus-banner {{
    position: absolute; bottom: 72px; left: 50%; transform: translateX(-50%);
    z-index: 12; display: none; align-items: center; gap: 12px;
    background: rgba(7, 15, 32, 0.86);
    backdrop-filter: blur(16px); -webkit-backdrop-filter: blur(16px);
    border: 1px solid rgba(56, 189, 248, 0.44);
    border-radius: 999px; padding: 7px 10px 7px 16px;
    box-shadow: 0 12px 34px rgba(0, 0, 0, 0.60), 0 0 24px rgba(56, 189, 248, 0.18);
    white-space: nowrap;
  }}
  .focus-banner.visible {{ display: inline-flex; }}
  .focus-cta {{
    background: linear-gradient(135deg, #38BDF8 0%, #3B82F6 100%);
    color: #030711; font-weight: 700; font-size: 11.5px;
    border: none; border-radius: 999px; padding: 5px 13px;
    cursor: pointer; transition: filter 0.15s ease;
  }}
  .focus-cta:hover {{ filter: brightness(1.12); }}

  /* Bottom Floating Glass Dock */
  .bottom-dock {{
    position: absolute; bottom: 14px; left: 50%; transform: translateX(-50%);
    z-index: 10; display: flex; align-items: center; gap: 4px;
    background: rgba(6, 13, 28, 0.78);
    backdrop-filter: blur(16px); -webkit-backdrop-filter: blur(16px);
    border: 1px solid rgba(56, 189, 248, 0.22);
    border-radius: 14px; padding: 5px;
    box-shadow: 0 12px 36px rgba(0, 0, 0, 0.55);
  }}
  .dock-btn {{
    background: transparent; border: 1px solid transparent;
    color: #94A3B8; font-size: 12px; font-weight: 600;
    padding: 6px 14px; border-radius: 10px; cursor: pointer;
    transition: all 0.16s ease;
  }}
  .dock-btn:hover {{ color: #F8FAFC; background: rgba(56, 189, 248, 0.10); }}
  .dock-btn.active {{
    color: #F8FAFC; background: rgba(56, 189, 248, 0.18);
    border-color: rgba(56, 189, 248, 0.46);
    box-shadow: 0 0 14px rgba(56, 189, 248, 0.20);
  }}

  .corner-meta {{
    position: absolute; bottom: 18px; z-index: 9;
    font-size: 10px; letter-spacing: 0.08em; color: rgba(148, 163, 184, 0.62);
    pointer-events: none;
  }}
  .corner-left {{ left: 18px; }}
  .corner-right {{ right: 18px; }}

  /* Floating Globe Hover Tooltip */
  .globe-tip {{
    position: absolute; z-index: 20; pointer-events: none; display: none;
    background: rgba(5, 11, 24, 0.92);
    backdrop-filter: blur(12px);
    border: 1px solid rgba(56, 189, 248, 0.42);
    border-radius: 11px; padding: 9px 12px; min-width: 190px;
    box-shadow: 0 12px 30px rgba(0, 0, 0, 0.65);
  }}
  .globe-tip.visible {{ display: block; }}

  @media (max-width: 980px) {{
    .left-hud {{ width: 205px; padding: 10px; }}
    .right-hud {{ width: 235px; padding: 10px; }}
    .status-cluster {{ display: none; }}
    .corner-meta {{ display: none; }}
  }}
  @media (max-width: 740px) {{
    .left-hud {{ display: none; }}
    .right-hud {{ width: 210px; top: 64px; }}
    .topic-bar {{ max-width: 65%; }}
  }}
</style>
</head>
<body>
<div class="stage" id="stage">
  <canvas id="globeCanvas"></canvas>

  <div class="top-hud">
    <div class="brand-pill">
      <img id="brandLogo" class="brand-logo" alt="Bot Detector" />
      <span class="brand-name">BOT DETECTOR</span>
      <span class="live-chip mono" id="liveCountChip"><span class="pulse-dot"></span>LIVE</span>
    </div>
    <div class="topic-bar" id="topicBar"></div>
    <div class="status-cluster">
      <div class="hud-mini-pill mono" id="utcClock">--:--:-- UTC</div>
      <div class="hud-mini-pill mono"><span class="pulse-dot" style="--dot:#10B981;"></span>NETZWERK: OK</div>
    </div>
  </div>

  <div class="left-hud">
    <div class="gauge-wrap" id="gaugeWrap" title="Lage-Index (0–100): Heuristik aus Verdachtsrate, Hochrisiko-Anteil (Score >= 70) und aktiven Kampagnen."></div>
    <div class="hud-kicker">
      <span>Aktive Narrative</span>
      <span class="mono" style="color:#94A3B8; font-size:9px;" title="Durchschnittlicher Heuristik-Bot-Score (0–100) der beteiligten Accounts">Ø SCORE (0–100)</span>
    </div>
    <div class="narr-list" id="narrList"></div>
  </div>

  <div class="right-hud">
    <div class="hud-kicker">
      <span>Konflikt-Brennpunkte</span>
      <span class="mono" style="color:#94A3B8; font-size:9px;" title="Prozent = Anteil auffälliger Accounts (Bot-Score >= 40) im Konfliktfeld">% = AUFFÄLLIG</span>
    </div>
    <div class="conflict-stack" id="conflictStack"></div>
  </div>

  <div class="focus-banner" id="focusBanner">
    <span class="pulse-dot" id="focusDot"></span>
    <span id="focusText" style="font-size:12px; font-weight:600; color:#F8FAFC;"></span>
    <button class="focus-cta" id="focusDossierBtn">Themen-Dossier öffnen →</button>
  </div>

  <div class="bottom-dock" id="bottomDock"></div>
  <div class="corner-meta corner-left mono">BOTDETEC 3D COMMAND · DRAG ZUM DREHEN</div>
  <div class="corner-meta corner-right mono" id="cornerRight"></div>
  <div class="globe-tip" id="globeTip"></div>
</div>

<script>
(function() {{
  const DATA = {payload_json};
  const CITIES = {cities_json};
  const DOTS_B64 = "{dots_b64}";

  function fmtNum(n) {{
    return String(Math.round(Number(n) || 0)).replace(/\\B(?=(\\d{{3}})+(?!\\d))/g, ".");
  }}
  function esc(str) {{
    return String(str || "").replace(/[&<>"']/g, s => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[s]));
  }}
  function navigateParent(params) {{
    try {{
      const topLoc = window.top.location;
      const url = new URL(topLoc.href);
      Object.entries(params).forEach(([k, v]) => {{
        if (v === null || v === undefined) url.searchParams.delete(k);
        else url.searchParams.set(k, v);
      }});
      topLoc.assign(url.toString());
    }} catch (err) {{
      // Fallback if sandbox blocks top navigation
    }}
  }}

  // 1. Decode 2,027 spherical real-world Earth dots from compact Base64
  const rawBin = atob(DOTS_B64);
  const earthDots = [];
  for (let i = 0; i + 2 < rawBin.length; i += 3) {{
    const v = (rawBin.charCodeAt(i) << 16) | (rawBin.charCodeAt(i + 1) << 8) | rawBin.charCodeAt(i + 2);
    const coast = v & 1;
    const lon = ((v >> 1) & 0x7FF) / 5.0 - 180.0;
    const lat = ((v >> 12) & 0x3FF) / 5.0 - 90.0;
    const lr = lat * Math.PI / 180.0;
    const nr = lon * Math.PI / 180.0;
    const cl = Math.cos(lr);
    earthDots.push({{
      x: cl * Math.sin(nr),
      y: Math.sin(lr),
      z: cl * Math.cos(nr),
      coast: coast
    }});
  }}
  const cityPts = CITIES.map(([lat, lon]) => {{
    const lr = lat * Math.PI / 180.0, nr = lon * Math.PI / 180.0, cl = Math.cos(lr);
    return {{ x: cl * Math.sin(nr), y: Math.sin(lr), z: cl * Math.cos(nr) }};
  }});

  function latLonToVec(lat, lon) {{
    const lr = lat * Math.PI / 180.0, nr = lon * Math.PI / 180.0, cl = Math.cos(lr);
    return {{ x: cl * Math.sin(nr), y: Math.sin(lr), z: cl * Math.cos(nr) }};
  }}

  // 2. Populate HUD Elements
  const logoEl = document.getElementById("brandLogo");
  if (DATA.logoUri) {{ logoEl.src = DATA.logoUri; }} else {{ logoEl.style.display = "none"; }}
  document.getElementById("liveCountChip").innerHTML =
    `<span class="pulse-dot"></span>${{fmtNum(DATA.totalAccounts)}} ACC · ${{fmtNum(DATA.totalPosts)}} POSTS · LIVE`;
  document.getElementById("cornerRight").textContent =
    `KAMPAGNEN: ${{DATA.campaignsCount}} · KONFIDENZ: ${{String(DATA.confidence).toUpperCase()}}`;

  // UTC Clock
  function tickClock() {{
    const d = new Date();
    const pad = n => String(n).padStart(2, "0");
    document.getElementById("utcClock").textContent =
      `${{pad(d.getUTCHours())}}:${{pad(d.getUTCMinutes())}}:${{pad(d.getUTCSeconds())}} UTC`;
  }}
  tickClock();
  setInterval(tickClock, 1000);

  // Circular Threat Gauge SVG
  (function renderGauge() {{
    const val = Math.max(0, Math.min(100, Number(DATA.threatIndex) || 0));
    const col = DATA.riskColor || "#F59E0B";
    const r = 57, c = 2 * Math.PI * r, dash = (c * val / 100).toFixed(1);
    let ticks = "";
    for (let i = 0; i < 36; i++) {{
      const ang = i * 10;
      const major = i % 3 === 0;
      ticks += `<line x1="76" y1="${{major ? 4 : 7}}" x2="76" y2="11" stroke="rgba(148,163,184,${{major ? 0.36 : 0.16}})" stroke-width="${{major ? 1.4 : 0.9}}" transform="rotate(${{ang}} 76 76)"/>`;
    }}
    document.getElementById("gaugeWrap").innerHTML = `
      <svg width="152" height="152" viewBox="0 0 152 152">
        <defs>
          <linearGradient id="tgGrad" x1="0%" y1="0%" x2="100%" y2="100%">
            <stop offset="0%" stop-color="${{col}}"/>
            <stop offset="100%" stop-color="#38BDF8"/>
          </linearGradient>
        </defs>
        ${{ticks}}
        <circle cx="76" cy="76" r="${{r}}" fill="rgba(4,10,24,0.68)" stroke="rgba(148,163,184,0.14)" stroke-width="7.5"/>
        <circle cx="76" cy="76" r="${{r}}" fill="none" stroke="url(#tgGrad)" stroke-width="7.5"
                stroke-linecap="round" stroke-dasharray="${{dash}} ${{c.toFixed(1)}}"
                transform="rotate(-90 76 76)" style="filter:drop-shadow(0 0 8px ${{col}});"/>
        <text x="76" y="56" text-anchor="middle" fill="${{col}}" font-family="JetBrains Mono,monospace" font-size="8.4" font-weight="700" letter-spacing="0.7">LAGE: ${{esc(DATA.riskLevel)}}</text>
        <text x="76" y="88" text-anchor="middle" fill="#F8FAFC" font-family="JetBrains Mono,monospace" font-size="30" font-weight="800">${{val}}<tspan font-size="11" fill="#94A3B8" font-weight="500">/100</tspan></text>
        <text x="76" y="108" text-anchor="middle" fill="#94A3B8" font-family="JetBrains Mono,monospace" font-size="9">${{fmtNum(DATA.scopedSuspicious)}} AUFFÄLLIG</text>
      </svg>`;
  }})();

  // Active Narratives list (with honest Ø Bot-Score and plain-German explanation)
  const narrEl = document.getElementById("narrList");
  if (DATA.narratives && DATA.narratives.length) {{
    narrEl.innerHTML = DATA.narratives.map(n => `
      <div class="narr-item" data-topic="${{esc(n.topic)}}" title="${{esc(n.summary || n.label)}}">
        <div class="narr-top">
          <div class="narr-lbl">
            <span class="narr-dot" style="background:${{n.color}}; box-shadow:0 0 8px ${{n.color}};"></span>
            <span title="${{esc(n.label)}}">${{esc(n.label)}}</span>
          </div>
          <span class="mono" style="font-size:10px; color:${{n.color}}; font-weight:700; flex-shrink:0;" title="Durchschnittlicher Bot-Score (0–100) der beteiligten Accounts">Ø ${{n.avgScore}}</span>
        </div>
        ${{n.summary ? `<div class="narr-desc">${{esc(n.summary)}}</div>` : ""}}
        <div class="narr-sub mono">
          <span>${{esc(n.topic)}}</span>
          <span>${{n.accounts}} Acc · ${{esc(n.platform)}}</span>
        </div>
      </div>`).join("");
  }} else {{
    narrEl.innerHTML = `<div style="font-size:11px; color:#64748B;">Keine koordinierten Narrative im aktiven Filter.</div>`;
  }}

  // Sparkline helper for right HUD cards
  function buildMiniSpark(vals, color, idx) {{
    const pts = (vals && vals.length >= 2) ? vals : [0, 1, 0, 2, 1, 3];
    const w = 248, h = 28, px = 3, py = 4;
    const maxV = Math.max(...pts, 1);
    const coords = pts.map((v, i) => [
      (px + (i / (pts.length - 1)) * (w - px * 2)).toFixed(1),
      (h - py - (v / maxV) * (h - py * 2)).toFixed(1)
    ]);
    const poly = coords.map(c => c.join(",")).join(" ");
    const area = `${{coords[0][0]}},${{h - 1}} ${{poly}} ${{coords[coords.length - 1][0]}},${{h - 1}}`;
    const last = coords[coords.length - 1];
    return `<svg class="c-spark" viewBox="0 0 ${{w}} ${{h}}" preserveAspectRatio="none">
      <defs>
        <linearGradient id="cg${{idx}}" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="${{color}}" stop-opacity="0.35"/>
          <stop offset="100%" stop-color="${{color}}" stop-opacity="0.0"/>
        </linearGradient>
      </defs>
      <polygon points="${{area}}" fill="url(#cg${{idx}})"/>
      <polyline points="${{poly}}" fill="none" stroke="${{color}}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
      <circle cx="${{last[0]}}" cy="${{last[1]}}" r="2.4" fill="${{color}}"/>
    </svg>`;
  }}

  // State & Camera Controller
  let selectedTopic = DATA.activeTopic || DATA.allTopicsLabel;
  let rotLon = -34.0 * Math.PI / 180.0; // Facing Europe / Ukraine / Middle East
  let rotLat = 28.0 * Math.PI / 180.0;
  let targetLon = null, targetLat = null;
  let velLon = 0.0018, dragging = false, lastX = 0, lastY = 0;
  let hoveredConflict = null;

  function flyToConflict(topic) {{
    selectedTopic = topic;
    updateActiveUI();
    const match = (DATA.conflicts || []).find(c => c.topic === topic);
    if (match) {{
      targetLon = -match.lon * Math.PI / 180.0;
      targetLat = Math.max(-0.9, Math.min(1.05, match.lat * Math.PI / 180.0));
      velLon = 0;
      const banner = document.getElementById("focusBanner");
      document.getElementById("focusDot").style.setProperty("--dot", match.color);
      document.getElementById("focusText").textContent =
        `${{match.topic}} · ${{match.botRate.toFixed(1)}}% Bot-Rate · ${{match.suspicious}} auffällige Acc`;
      banner.classList.add("visible");
    }} else {{
      targetLon = null; targetLat = null; velLon = 0.0018;
      document.getElementById("focusBanner").classList.remove("visible");
    }}
  }}

  document.getElementById("focusDossierBtn").addEventListener("click", () => {{
    if (selectedTopic && selectedTopic !== DATA.allTopicsLabel) {{
      navigateParent({{ topic: selectedTopic, view: "Lagebild" }});
    }}
  }});

  // Top Topic Pills
  const topicBar = document.getElementById("topicBar");
  topicBar.innerHTML = (DATA.topicPills || []).map(t =>
    `<button class="topic-pill ${{t === selectedTopic ? 'active' : ''}}" data-topic="${{esc(t)}}">${{esc(t)}}</button>`
  ).join("");
  topicBar.addEventListener("click", e => {{
    const btn = e.target.closest(".topic-pill");
    if (!btn) return;
    const t = btn.getAttribute("data-topic");
    if (t === DATA.allTopicsLabel) {{
      flyToConflict(t);
      if (DATA.activeTopic !== DATA.allTopicsLabel) navigateParent({{ topic: t }});
    }} else if (t === selectedTopic) {{
      navigateParent({{ topic: t, view: "Lagebild" }});
    }} else {{
      flyToConflict(t);
    }}
  }});

  // Right Conflict Deck
  const stackEl = document.getElementById("conflictStack");
  stackEl.innerHTML = (DATA.conflicts || []).slice(0, 4).map((c, idx) => `
    <div class="c-card" style="--sev:${{c.color}};" data-topic="${{esc(c.topic)}}">
      <div class="c-head">
        <div class="c-title">${{esc(c.topic)}}</div>
        <div class="c-rate mono">${{c.botRate.toFixed(1)}}%</div>
      </div>
      ${{buildMiniSpark(c.sparkline, c.color, idx)}}
      <div class="c-foot mono">
        <div class="c-plats">
          <span class="c-plat" style="color:#38BDF8;"><i style="background:#38BDF8;"></i>YT ${{c.platforms.youtube}}</span>
          <span class="c-plat" style="color:#A78BFA;"><i style="background:#A78BFA;"></i>X ${{c.platforms.x}}</span>
          <span class="c-plat" style="color:#F472B6;"><i style="background:#F472B6;"></i>RD ${{c.platforms.reddit}}</span>
        </div>
        <span class="c-open">Dossier →</span>
      </div>
    </div>`).join("");

  stackEl.querySelectorAll(".c-card").forEach(card => {{
    const t = card.getAttribute("data-topic");
    card.addEventListener("mouseenter", () => flyToConflict(t));
    card.addEventListener("click", () => navigateParent({{ topic: t, view: "Lagebild" }}));
  }});
  narrEl.querySelectorAll(".narr-item").forEach(item => {{
    const t = item.getAttribute("data-topic");
    item.addEventListener("click", () => flyToConflict(t));
  }});

  // Bottom Dock Navigation
  const dockEl = document.getElementById("bottomDock");
  dockEl.innerHTML = (DATA.navViews || []).map(v =>
    `<button class="dock-btn ${{v.active ? 'active' : ''}}" data-view="${{esc(v.view)}}">${{esc(v.label)}}</button>`
  ).join("");
  dockEl.addEventListener("click", e => {{
    const btn = e.target.closest(".dock-btn");
    if (!btn) return;
    navigateParent({{ view: btn.getAttribute("data-view"), topic: null }});
  }});

  function updateActiveUI() {{
    topicBar.querySelectorAll(".topic-pill").forEach(b =>
      b.classList.toggle("active", b.getAttribute("data-topic") === selectedTopic)
    );
    stackEl.querySelectorAll(".c-card").forEach(c =>
      c.classList.toggle("active", c.getAttribute("data-topic") === selectedTopic)
    );
  }}

  // 3. 60fps 3D Orthographic Globe Engine
  const canvas = document.getElementById("globeCanvas");
  const ctx = canvas.getContext("2d");
  const tipEl = document.getElementById("globeTip");
  let W = 0, H = 0, CX = 0, CY = 0, R = 220;

  // Starfield
  const stars = Array.from({{ length: 130 }}, () => ({{
    x: Math.random(), y: Math.random(),
    r: Math.random() * 1.2 + 0.3,
    a: Math.random() * 0.45 + 0.12,
    tw: Math.random() * Math.PI * 2
  }}));

  function resize() {{
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const rect = canvas.parentElement.getBoundingClientRect();
    W = rect.width; H = rect.height;
    canvas.width = Math.round(W * dpr);
    canvas.height = Math.round(H * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    CX = W * 0.485;
    CY = H * 0.505;
    R = Math.min(W * 0.275, H * 0.355);
    if (W < 980) R = Math.min(W * 0.32, H * 0.34);
  }}
  resize();
  window.addEventListener("resize", resize);

  function project(vx, vy, vz, alt = 1.0) {{
    const cosL = Math.cos(rotLon), sinL = Math.sin(rotLon);
    const x1 = vx * cosL + vz * sinL;
    const z1 = -vx * sinL + vz * cosL;
    const cosA = Math.cos(rotLat), sinA = Math.sin(rotLat);
    const y2 = vy * cosA - z1 * sinA;
    const z2 = vy * sinA + z1 * cosA;
    return {{ sx: CX + x1 * R * alt, sy: CY - y2 * R * alt, z: z2 }};
  }}

  const conflictNodes = (DATA.conflicts || []).map(c => ({{
    ...c, vec: latLonToVec(c.lat, c.lon), sx: 0, sy: 0, z: -1
  }}));
  const arcObjs = (DATA.arcs || []).map(a => ({{
    ...a, v0: latLonToVec(a.fromLat, a.fromLon), v1: latLonToVec(a.toLat, a.toLon)
  }}));

  function slerpVec(a, b, t) {{
    let dot = Math.max(-1, Math.min(1, a.x*b.x + a.y*b.y + a.z*b.z));
    const omega = Math.acos(dot);
    if (omega < 0.001) return a;
    const so = Math.sin(omega);
    const s0 = Math.sin((1 - t) * omega) / so;
    const s1 = Math.sin(t * omega) / so;
    return {{ x: s0*a.x + s1*b.x, y: s0*a.y + s1*b.y, z: s0*a.z + s1*b.z }};
  }}

  canvas.addEventListener("pointerdown", e => {{
    dragging = true; targetLon = null; targetLat = null;
    lastX = e.clientX; lastY = e.clientY;
    canvas.setPointerCapture(e.pointerId);
  }});
  canvas.addEventListener("pointermove", e => {{
    const rect = canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left, my = e.clientY - rect.top;
    if (dragging) {{
      const dx = e.clientX - lastX, dy = e.clientY - lastY;
      rotLon += dx * 0.0065;
      rotLat = Math.max(-1.15, Math.min(1.15, rotLat + dy * 0.0055));
      velLon = dx * 0.0012;
      lastX = e.clientX; lastY = e.clientY;
      tipEl.classList.remove("visible");
      return;
    }}
    let found = null, bestD = 26;
    for (const c of conflictNodes) {{
      if (c.z < 0.05) continue;
      const d = Math.hypot(mx - c.sx, my - c.sy);
      if (d < bestD) {{ bestD = d; found = c; }}
    }}
    hoveredConflict = found;
    if (found) {{
      canvas.style.cursor = "pointer";
      tipEl.innerHTML = `
        <div style="font-size:12px; font-weight:700; color:#F8FAFC; margin-bottom:4px;">${{esc(found.topic)}}</div>
        <div class="mono" style="font-size:11px; color:${{found.color}}; font-weight:700;">${{found.botRate.toFixed(1)}}% Bot-Rate · ${{found.suspicious}}/${{found.accounts}} Acc</div>
        <div class="mono" style="font-size:10.5px; color:#94A3B8; margin-top:3px;">Kampagnen: ${{found.campaigns}} · Hochverd.: ${{found.highRisk}}</div>
        <div style="font-size:10px; color:#7DD3FC; margin-top:4px;">Klicken für Konflikt-Dossier →</div>`;
      tipEl.style.left = Math.min(W - 220, mx + 16) + "px";
      tipEl.style.top = Math.max(66, my - 18) + "px";
      tipEl.classList.add("visible");
    }} else {{
      canvas.style.cursor = "grab";
      tipEl.classList.remove("visible");
    }}
  }});
  canvas.addEventListener("pointerup", e => {{
    if (dragging) {{ dragging = false; canvas.releasePointerCapture(e.pointerId); }}
  }});
  canvas.addEventListener("click", () => {{
    if (hoveredConflict) {{
      flyToConflict(hoveredConflict.topic);
      navigateParent({{ topic: hoveredConflict.topic, view: "Lagebild" }});
    }}
  }});

  function drawFrame(now) {{
    const t = now * 0.001;
    ctx.clearRect(0, 0, W, H);

    // Smooth camera update
    if (!dragging) {{
      if (targetLon !== null && targetLat !== null) {{
        let dLon = targetLon - rotLon;
        while (dLon > Math.PI) dLon -= Math.PI * 2;
        while (dLon < -Math.PI) dLon += Math.PI * 2;
        rotLon += dLon * 0.075;
        rotLat += (targetLat - rotLat) * 0.075;
      }} else {{
        rotLon += velLon;
        velLon += (0.0016 - velLon) * 0.03;
      }}
    }}

    // Subtle cosmic starfield
    for (const s of stars) {{
      const alpha = s.a * (0.65 + 0.35 * Math.sin(t * 1.4 + s.tw));
      ctx.fillStyle = `rgba(186, 230, 253, ${{alpha.toFixed(2)}})`;
      ctx.beginPath(); ctx.arc(s.x * W, s.y * H, s.r, 0, Math.PI * 2); ctx.fill();
    }}

    // Outer atmospheric cyan limb glow
    const halo = ctx.createRadialGradient(CX, CY, R * 0.86, CX, CY, R * 1.24);
    halo.addColorStop(0, "rgba(56, 189, 248, 0.24)");
    halo.addColorStop(0.45, "rgba(37, 99, 235, 0.11)");
    halo.addColorStop(1, "rgba(3, 7, 17, 0)");
    ctx.fillStyle = halo;
    ctx.beginPath(); ctx.arc(CX, CY, R * 1.24, 0, Math.PI * 2); ctx.fill();

    // Globe ocean sphere body
    const sphereGrad = ctx.createRadialGradient(CX - R * 0.28, CY - R * 0.28, R * 0.12, CX, CY, R);
    sphereGrad.addColorStop(0, "#10284B");
    sphereGrad.addColorStop(0.58, "#07152D");
    sphereGrad.addColorStop(1, "#030918");
    ctx.fillStyle = sphereGrad;
    ctx.beginPath(); ctx.arc(CX, CY, R, 0, Math.PI * 2); ctx.fill();

    // Subtle graticule lines (clipped to sphere)
    ctx.save();
    ctx.beginPath(); ctx.arc(CX, CY, R, 0, Math.PI * 2); ctx.clip();
    ctx.strokeStyle = "rgba(56, 189, 248, 0.075)";
    ctx.lineWidth = 0.8;
    for (let lat = -60; lat <= 60; lat += 30) {{
      ctx.beginPath();
      let started = false;
      for (let lon = -180; lon <= 180; lon += 6) {{
        const v = latLonToVec(lat, lon);
        const p = project(v.x, v.y, v.z);
        if (p.z > 0) {{
          if (!started) {{ ctx.moveTo(p.sx, p.sy); started = true; }}
          else ctx.lineTo(p.sx, p.sy);
        }} else started = false;
      }}
      ctx.stroke();
    }}
    for (let lon = -180; lon < 180; lon += 30) {{
      ctx.beginPath();
      let started = false;
      for (let lat = -84; lat <= 84; lat += 6) {{
        const v = latLonToVec(lat, lon);
        const p = project(v.x, v.y, v.z);
        if (p.z > 0) {{
          if (!started) {{ ctx.moveTo(p.sx, p.sy); started = true; }}
          else ctx.lineTo(p.sx, p.sy);
        }} else started = false;
      }}
      ctx.stroke();
    }}

    // Real-world spherical Earth dot-matrix continents
    for (const d of earthDots) {{
      const p = project(d.x, d.y, d.z);
      if (p.z < -0.15) {{
        // Subtle holographic back-hemisphere ghosting
        ctx.fillStyle = "rgba(56, 189, 248, 0.055)";
        ctx.fillRect(p.sx, p.sy, 1.3, 1.3);
        continue;
      }}
      if (p.z >= 0) {{
        const depth = 0.35 + 0.65 * p.z;
        if (d.coast) {{
          ctx.fillStyle = `rgba(147, 229, 255, ${{(0.85 * depth).toFixed(2)}})`;
          ctx.beginPath(); ctx.arc(p.sx, p.sy, 1.55, 0, Math.PI * 2); ctx.fill();
        }} else {{
          ctx.fillStyle = `rgba(74, 144, 206, ${{(0.58 * depth).toFixed(2)}})`;
          ctx.beginPath(); ctx.arc(p.sx, p.sy, 1.25, 0, Math.PI * 2); ctx.fill();
        }}
      }}
    }}

    // Warm orbital night-city sparkle clusters
    for (const c of cityPts) {{
      const p = project(c.x, c.y, c.z);
      if (p.z > 0.12) {{
        ctx.fillStyle = `rgba(253, 224, 71, ${{(0.42 * p.z).toFixed(2)}})`;
        ctx.beginPath(); ctx.arc(p.sx, p.sy, 2.0, 0, Math.PI * 2); ctx.fill();
      }}
    }}
    ctx.restore();

    // Crisp illuminated Fresnel rim stroke
    ctx.strokeStyle = "rgba(125, 211, 252, 0.38)";
    ctx.lineWidth = 1.4;
    ctx.beginPath(); ctx.arc(CX, CY, R, 0, Math.PI * 2); ctx.stroke();

    // 3D Elevated Geodesic Telemetry Arcs with animated light packets
    for (const arc of arcObjs) {{
      const dimmed = selectedTopic !== DATA.allTopicsLabel && arc.topic !== selectedTopic;
      const steps = 36;
      const pts = [];
      for (let i = 0; i <= steps; i++) {{
        const u = i / steps;
        const v = slerpVec(arc.v0, arc.v1, u);
        const alt = 1.0 + Math.sin(Math.PI * u) * 0.24;
        pts.push(project(v.x, v.y, v.z, alt));
      }}
      ctx.beginPath();
      let seg = false;
      for (const p of pts) {{
        if (p.z > -0.18) {{
          if (!seg) {{ ctx.moveTo(p.sx, p.sy); seg = true; }}
          else ctx.lineTo(p.sx, p.sy);
        }} else seg = false;
      }}
      ctx.strokeStyle = arc.color;
      ctx.globalAlpha = dimmed ? 0.12 : 0.44;
      ctx.lineWidth = dimmed ? 1.0 : 1.75;
      ctx.stroke();

      // Animated flying energy packet + comet tail along arc
      if (!dimmed) {{
        const prog = (t * arc.speed + arc.phase) % 1.0;
        const tailSteps = 8;
        for (let k = 0; k < tailSteps; k++) {{
          const u = Math.max(0, prog - k * 0.022);
          const v = slerpVec(arc.v0, arc.v1, u);
          const alt = 1.0 + Math.sin(Math.PI * u) * 0.24;
          const pp = project(v.x, v.y, v.z, alt);
          if (pp.z <= -0.05) continue;
          ctx.globalAlpha = (1.0 - k / tailSteps) * 0.92;
          ctx.fillStyle = k === 0 ? "#FFFFFF" : arc.color;
          ctx.beginPath(); ctx.arc(pp.sx, pp.sy, k === 0 ? 3.2 : 2.3 - k * 0.2, 0, Math.PI * 2); ctx.fill();
        }}
      }}
      ctx.globalAlpha = 1.0;
    }}

    // Pulsing Multi-Ring Concentric Radar Hotspots on 3D Globe
    for (let i = 0; i < conflictNodes.length; i++) {{
      const c = conflictNodes[i];
      const p = project(c.vec.x, c.vec.y, c.vec.z, 1.005);
      c.sx = p.sx; c.sy = p.sy; c.z = p.z;
      if (p.z < 0.02) continue;

      const isSel = selectedTopic === c.topic;
      const baseR = Math.min(11, 5.2 + Math.sqrt(Math.max(1, c.suspicious)) * 0.55) * (isSel ? 1.25 : 1.0);
      const pulse1 = ((t * 0.72 + i * 0.27) % 1.0);
      const pulse2 = ((t * 0.72 + i * 0.27 + 0.5) % 1.0);

      for (const pr of [pulse1, pulse2]) {{
        ctx.strokeStyle = c.color;
        ctx.globalAlpha = (1 - pr) * 0.72 * Math.min(1, p.z * 2.2);
        ctx.lineWidth = isSel ? 2.0 : 1.35;
        ctx.beginPath(); ctx.arc(p.sx, p.sy, baseR + pr * 24, 0, Math.PI * 2); ctx.stroke();
      }}
      ctx.globalAlpha = 1.0;

      // Glowing radial core
      const glow = ctx.createRadialGradient(p.sx, p.sy, 0, p.sx, p.sy, baseR * 2.4);
      glow.addColorStop(0, c.color);
      glow.addColorStop(1, "rgba(0,0,0,0)");
      ctx.fillStyle = glow;
      ctx.beginPath(); ctx.arc(p.sx, p.sy, baseR * 2.4, 0, Math.PI * 2); ctx.fill();

      ctx.fillStyle = "#FFFFFF";
      ctx.beginPath(); ctx.arc(p.sx, p.sy, Math.max(3.2, baseR * 0.48), 0, Math.PI * 2); ctx.fill();

      // Crisp floating label
      if (p.z > 0.22) {{
        ctx.font = "600 10.5px 'JetBrains Mono', monospace";
        ctx.fillStyle = isSel ? "#FFFFFF" : "rgba(241, 245, 249, 0.88)";
        ctx.textAlign = "center";
        ctx.fillText(c.shortLabel, p.sx, p.sy - baseR - 7);
      }}
    }}

    requestAnimationFrame(drawFrame);
  }}
  requestAnimationFrame(drawFrame);
}})();
</script>
</body>
</html>"""
