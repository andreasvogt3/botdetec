"""Interactive 60fps HTML5 Canvas Force-Directed Neon Physics Constellation for campaigns.

Reuses the exact NetworkX coordination graph from ``ui.network_graph`` so edge signals,
privacy-mode handle redaction, and Patient Zero attribution stay 100% consistent.
"""

from __future__ import annotations

import json
import math
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from ui.network_graph import _build_campaign_graph
from ui.theme import EDGE_TYPE_STYLE
from ui.visuals import severity_accent_color


def _safe_json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e")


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


def build_constellation_stage_html(payload: Mapping[str, Any]) -> str:
    """Build the self-contained 60fps HTML5 Canvas Force-Directed Physics Constellation."""
    data_json = _safe_json(payload)
    return f"""<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="utf-8" />
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: 100%; height: 100%; overflow: hidden;
    background: #040914; color: #E2E8F0;
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
    user-select: none;
  }}
  .mono {{ font-family: 'JetBrains Mono', ui-monospace, monospace; font-variant-numeric: tabular-nums; }}
  .wrap {{
    position: relative; width: 100%; height: 100%;
    border-radius: 16px; overflow: hidden;
    background:
      radial-gradient(circle at 50% 50%, rgba(16, 40, 82, 0.36) 0%, rgba(4, 9, 20, 0.96) 72%);
    border: 1px solid rgba(56, 189, 248, 0.22);
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.05);
  }}
  canvas {{ position: absolute; inset: 0; width: 100%; height: 100%; cursor: grab; }}
  canvas:active {{ cursor: grabbing; }}
  .hud-top {{
    position: absolute; top: 12px; left: 14px; right: 14px; z-index: 10;
    display: flex; justify-content: space-between; align-items: center; gap: 10px;
    pointer-events: none; flex-wrap: wrap;
  }}
  .hud-top > * {{ pointer-events: auto; }}
  .title-pill {{
    background: rgba(5, 11, 24, 0.78); backdrop-filter: blur(12px);
    border: 1px solid rgba(56, 189, 248, 0.24); border-radius: 999px;
    padding: 5px 13px; font-size: 12px; font-weight: 700; color: #F8FAFC;
    max-width: 58%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }}
  .filter-bar {{
    display: flex; gap: 4px; flex-wrap: wrap;
    background: rgba(5, 11, 24, 0.78); backdrop-filter: blur(12px);
    border: 1px solid rgba(148, 163, 184, 0.18); border-radius: 999px; padding: 3px;
  }}
  .f-pill {{
    display: inline-flex; align-items: center; gap: 5px;
    background: transparent; border: 1px solid transparent; border-radius: 999px;
    color: #94A3B8; font-size: 10.5px; font-weight: 600;
    padding: 3px 9px; cursor: pointer; transition: all 0.15s ease;
  }}
  .f-pill:hover {{ color: #F8FAFC; background: rgba(56,189,248,0.10); }}
  .f-pill.active {{
    color: #F8FAFC; background: rgba(56,189,248,0.18); border-color: rgba(56,189,248,0.48);
  }}
  .f-dot {{ width: 6px; height: 6px; border-radius: 50%; }}
  .hud-foot {{
    position: absolute; bottom: 12px; left: 14px; right: 14px; z-index: 10;
    display: flex; justify-content: space-between; pointer-events: none;
    font-size: 10px; color: rgba(148, 163, 184, 0.72); letter-spacing: 0.06em;
  }}
  .tip {{
    position: absolute; z-index: 20; pointer-events: none; display: none;
    background: rgba(5, 11, 24, 0.94); backdrop-filter: blur(12px);
    border: 1px solid rgba(56, 189, 248, 0.44); border-radius: 11px;
    padding: 9px 12px; min-width: 195px;
    box-shadow: 0 12px 28px rgba(0,0,0,0.65);
  }}
  .tip.visible {{ display: block; }}
</style>
</head>
<body>
<div class="wrap">
  <canvas id="c"></canvas>
  <div class="hud-top">
    <div class="title-pill" id="titlePill"></div>
    <div class="filter-bar" id="filterBar"></div>
  </div>
  <div class="hud-foot mono">
    <span>KNOTEN ZIEHBAR · KLICK = DOSSIER</span>
    <span id="statFoot"></span>
  </div>
  <div class="tip" id="tip"></div>
</div>
<script>
(function() {{
  const DATA = {data_json};
  const canvas = document.getElementById("c");
  const ctx = canvas.getContext("2d");
  const tip = document.getElementById("tip");
  document.getElementById("titlePill").textContent = DATA.title;
  document.getElementById("statFoot").textContent =
    `${{DATA.nodes.length}} KNOTEN · ${{DATA.edges.length}} SIGNAL-KANTEN`;

  function esc(s) {{ return String(s || "").replace(/[&<>"']/g, m => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[m])); }}
  function openDossier(aid) {{
    try {{
      const url = new URL(window.top.location.href);
      url.searchParams.set("dossier", aid);
      window.top.location.assign(url.toString());
    }} catch (e) {{}}
  }}

  let activeSig = "ALL";
  const fBar = document.getElementById("filterBar");
  const pills = [{{ sig: "ALL", label: "Alle", color: "#38BDF8", count: DATA.edges.length }}, ...DATA.legend];
  fBar.innerHTML = pills.map(p =>
    `<button class="f-pill ${{p.sig === 'ALL' ? 'active' : ''}}" data-sig="${{esc(p.sig)}}">` +
    `<span class="f-dot" style="background:${{p.color}}; box-shadow:0 0 6px ${{p.color}};"></span>` +
    `${{esc(p.label)}} (${{p.count}})</button>`
  ).join("");
  fBar.addEventListener("click", e => {{
    const btn = e.target.closest(".f-pill");
    if (!btn) return;
    activeSig = btn.getAttribute("data-sig");
    fBar.querySelectorAll(".f-pill").forEach(b => b.classList.toggle("active", b.getAttribute("data-sig") === activeSig));
  }});

  let W = 0, H = 0, CX = 0, CY = 0, SCALE = 180;
  const nodes = DATA.nodes.map(n => ({{
    ...n,
    x: n.ix, y: n.iy, vx: 0, vy: 0,
    r: n.isPz ? 16 : Math.min(13, 7 + Math.sqrt(Math.max(1, n.posts)) * 2.1)
  }}));

  function resize() {{
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const rect = canvas.parentElement.getBoundingClientRect();
    W = rect.width; H = rect.height;
    canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    CX = W / 2; CY = H / 2 + 8;
    SCALE = Math.min(W, H) * 0.36;
    for (const n of nodes) {{
      if (Math.abs(n.x) <= 1.2 && Math.abs(n.y) <= 1.2) {{
        n.x = CX + n.ix * SCALE;
        n.y = CY + n.iy * SCALE;
      }}
    }}
  }}
  resize();
  window.addEventListener("resize", resize);

  let dragged = null, hovered = null, moved = false;
  canvas.addEventListener("pointerdown", e => {{
    const r = canvas.getBoundingClientRect();
    const mx = e.clientX - r.left, my = e.clientY - r.top;
    moved = false;
    for (const n of nodes) {{
      if (Math.hypot(mx - n.x, my - n.y) <= n.r + 8) {{
        dragged = n; canvas.setPointerCapture(e.pointerId); return;
      }}
    }}
  }});
  canvas.addEventListener("pointermove", e => {{
    const r = canvas.getBoundingClientRect();
    const mx = e.clientX - r.left, my = e.clientY - r.top;
    if (dragged) {{
      dragged.x = Math.max(36, Math.min(W - 36, mx));
      dragged.y = Math.max(60, Math.min(H - 40, my));
      dragged.vx = 0; dragged.vy = 0; moved = true;
      tip.classList.remove("visible"); return;
    }}
    let f = null;
    for (const n of nodes) {{
      if (Math.hypot(mx - n.x, my - n.y) <= n.r + 7) {{ f = n; break; }}
    }}
    hovered = f;
    if (f) {{
      canvas.style.cursor = "pointer";
      tip.innerHTML = `
        <div class="mono" style="font-size:12px; font-weight:700; color:${{f.isPz ? '#FACC15' : '#F8FAFC'}};">${{f.isPz ? '★ ' : ''}}${{esc(f.handle)}}</div>
        <div class="mono" style="font-size:11px; color:${{f.color}}; font-weight:700; margin-top:3px;">Bot-Score: ${{f.score.toFixed(1)}} · ${{f.degree}} Verbindungen</div>
        <div style="font-size:10.5px; color:#94A3B8; margin-top:2px;">${{esc(f.botType)}} · ${{f.posts}} Posts</div>
        <div style="font-size:10px; color:#7DD3FC; margin-top:4px;">Klicken für Account-Dossier →</div>`;
      tip.style.left = Math.min(W - 220, mx + 14) + "px";
      tip.style.top = Math.max(54, my - 16) + "px";
      tip.classList.add("visible");
    }} else {{
      canvas.style.cursor = "grab";
      tip.classList.remove("visible");
    }}
  }});
  canvas.addEventListener("pointerup", e => {{
    if (dragged) {{
      const clicked = !moved ? dragged : null;
      dragged = null;
      canvas.releasePointerCapture(e.pointerId);
      if (clicked) openDossier(clicked.id);
    }}
  }});

  function stepPhysics() {{
    const kRep = 4200, kSpr = 0.008, restLen = Math.min(135, SCALE * 0.72);
    for (let i = 0; i < nodes.length; i++) {{
      const a = nodes[i];
      if (a === dragged) continue;
      // Gentle centering force (stronger for Patient Zero)
      const pull = a.isPz ? 0.025 : 0.004;
      a.vx += (CX - a.x) * pull;
      a.vy += (CY - a.y) * pull;
      for (let j = i + 1; j < nodes.length; j++) {{
        const b = nodes[j];
        let dx = a.x - b.x, dy = a.y - b.y;
        const d2 = dx*dx + dy*dy + 64;
        const f = kRep / d2;
        const d = Math.sqrt(d2);
        const fx = (dx / d) * f, fy = (dy / d) * f;
        if (a !== dragged) {{ a.vx += fx; a.vy += fy; }}
        if (b !== dragged) {{ b.vx -= fx; b.vy -= fy; }}
      }}
    }}
    for (const e of DATA.edges) {{
      if (activeSig !== "ALL" && e.sig !== activeSig) continue;
      const a = nodes[e.s], b = nodes[e.t];
      const dx = b.x - a.x, dy = b.y - a.y;
      const d = Math.hypot(dx, dy) || 1;
      const diff = (d - restLen) * kSpr;
      const fx = (dx / d) * diff, fy = (dy / d) * diff;
      if (a !== dragged) {{ a.vx += fx; a.vy += fy; }}
      if (b !== dragged) {{ b.vx -= fx; b.vy -= fy; }}
    }}
    for (const n of nodes) {{
      if (n === dragged) continue;
      n.vx *= 0.84; n.vy *= 0.84;
      n.x = Math.max(40, Math.min(W - 40, n.x + n.vx));
      n.y = Math.max(66, Math.min(H - 42, n.y + n.vy));
    }}
  }}

  function draw(now) {{
    const t = now * 0.001;
    stepPhysics();
    ctx.clearRect(0, 0, W, H);

    // Subtle tactical grid
    ctx.strokeStyle = "rgba(56, 189, 248, 0.045)";
    ctx.lineWidth = 1;
    for (let x = 0; x < W; x += 48) {{ ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke(); }}
    for (let y = 0; y < H; y += 48) {{ ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke(); }}

    // Neon glowing edges + animated energy pulses
    for (const e of DATA.edges) {{
      if (activeSig !== "ALL" && e.sig !== activeSig) continue;
      const a = nodes[e.s], b = nodes[e.t];
      const hi = hovered && (hovered === a || hovered === b);
      ctx.strokeStyle = e.color;
      ctx.globalAlpha = hi ? 0.88 : 0.34;
      ctx.lineWidth = hi ? 2.4 : 1.4;
      ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();

      // Traveling signal pulse packet
      const u = (t * 0.42 + e.phase) % 1.0;
      const px = a.x + (b.x - a.x) * u, py = a.y + (b.y - a.y) * u;
      ctx.globalAlpha = hi ? 0.95 : 0.65;
      ctx.fillStyle = e.color;
      ctx.beginPath(); ctx.arc(px, py, hi ? 2.8 : 2.0, 0, Math.PI * 2); ctx.fill();
    }}
    ctx.globalAlpha = 1.0;

    // Nodes + Patient Zero pulsing double sonar halo
    for (const n of nodes) {{
      if (n.isPz) {{
        const p1 = (t * 0.65) % 1.0, p2 = (t * 0.65 + 0.5) % 1.0;
        for (const p of [p1, p2]) {{
          ctx.strokeStyle = "#38BDF8";
          ctx.globalAlpha = (1 - p) * 0.65;
          ctx.lineWidth = 1.8;
          ctx.beginPath(); ctx.arc(n.x, n.y, n.r + 6 + p * 34, 0, Math.PI * 2); ctx.stroke();
        }}
        ctx.globalAlpha = 1.0;
      }}
      const halo = ctx.createRadialGradient(n.x, n.y, 0, n.x, n.y, n.r * 2.4);
      halo.addColorStop(0, n.color);
      halo.addColorStop(1, "rgba(0,0,0,0)");
      ctx.fillStyle = halo;
      ctx.globalAlpha = n === hovered ? 0.65 : 0.36;
      ctx.beginPath(); ctx.arc(n.x, n.y, n.r * 2.4, 0, Math.PI * 2); ctx.fill();
      ctx.globalAlpha = 1.0;

      ctx.fillStyle = n.isPz ? "#071429" : n.color;
      ctx.strokeStyle = n.isPz ? "#FACC15" : "#060B16";
      ctx.lineWidth = n.isPz ? 2.6 : 1.6;
      ctx.beginPath(); ctx.arc(n.x, n.y, n.r, 0, Math.PI * 2); ctx.fill(); ctx.stroke();

      if (n.isPz) {{
        ctx.fillStyle = "#FACC15";
        ctx.font = "700 11px 'JetBrains Mono', monospace";
        ctx.textAlign = "center";
        ctx.fillText("★", n.x, n.y + 4);
      }}

      if (nodes.length <= 28 || n.isPz || n === hovered) {{
        ctx.font = `${{n.isPz ? '700' : '500'}} 10.5px 'JetBrains Mono', monospace`;
        ctx.fillStyle = n.isPz ? "#FACC15" : "rgba(226, 232, 240, 0.88)";
        ctx.textAlign = "center";
        ctx.fillText(n.handle.slice(0, 18), n.x, n.y + n.r + 14);
      }}
    }}
    requestAnimationFrame(draw);
  }}
  requestAnimationFrame(draw);
}})();
</script>
</body>
</html>"""
