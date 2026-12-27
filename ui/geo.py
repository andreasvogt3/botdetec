"""Geographic normalization, country lookup, and Plotly world map builder for botdetec.

Pure Python lookup tables (ISO 3166-1 alpha-2 -> alpha-3 & German names) so the
dashboard renders offline with zero heavy geo dependencies.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

import pandas as pd
import plotly.graph_objects as go

from core.constants import BOT_TYPE_BENIGN, RISK_CRITICAL_THRESHOLD, RISK_WARNING_THRESHOLD
from core.geo_codes import (
    ISO2_TO_COUNTRY,
    ISO3_TO_ISO2,
    LOCATION_KEYWORD_TO_ISO2,
    normalize_country_code,
)

from .visuals import topic_rate_accent

__all__ = [
    "ISO2_TO_COUNTRY",
    "ISO3_TO_ISO2",
    "LOCATION_KEYWORD_TO_ISO2",
    "build_country_stats_dataframe",
    "build_world_map_figure",
    "extract_account_country",
    "normalize_country_code",
]


def extract_account_country(account: Mapping[str, Any]) -> tuple[str | None, str | None, str]:
    """Extract normalized (ISO-2, ISO-3, German name) from an account's profile_metadata."""
    meta = account.get("profile_metadata") or {}
    iso2 = normalize_country_code(
        raw_country=meta.get("country"),
        location=meta.get("location"),
    )
    if iso2 and iso2 in ISO2_TO_COUNTRY:
        iso3, de_name = ISO2_TO_COUNTRY[iso2]
        return iso2, iso3, de_name
    return None, None, "Unbekannt"


def build_country_stats_dataframe(
    accounts: Sequence[Mapping[str, Any]],
    *,
    min_score: float = 0.0,
    suspicious_cutoff: float = RISK_WARNING_THRESHOLD,
    high_risk_cutoff: float = RISK_CRITICAL_THRESHOLD,
) -> tuple[pd.DataFrame, dict[str, int]]:
    """Aggregate geographic bot statistics per country for accounts >= min_score.

    Returns ``(country_df, coverage_stats)`` where ``coverage_stats`` tracks
    public country availability for transparent OSINT reporting.
    """
    scoped_accounts = [
        acc for acc in accounts if float(acc.get("bot_score") or 0.0) >= float(min_score)
    ]

    by_country: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    without_country = 0

    for acc in scoped_accounts:
        iso2, _, _ = extract_account_country(acc)
        if iso2:
            by_country[iso2].append(acc)
        else:
            without_country += 1

    rows: list[dict[str, Any]] = []
    for iso2, acc_list in by_country.items():
        iso3, de_name = ISO2_TO_COUNTRY[iso2]
        scores = [float(a.get("bot_score") or 0.0) for a in acc_list]
        susp_cnt = sum(1 for s in scores if s >= suspicious_cutoff)
        high_cnt = sum(1 for s in scores if s >= high_risk_cutoff)
        bot_rate = (susp_cnt / len(acc_list) * 100.0) if acc_list else 0.0

        type_counts = Counter(str(a.get("bot_type") or BOT_TYPE_BENIGN) for a in acc_list)
        # Prefer showing the dominant non-benign bot type if any suspicious accounts exist
        susp_types = Counter(
            str(a.get("bot_type") or BOT_TYPE_BENIGN)
            for a in acc_list
            if float(a.get("bot_score") or 0.0) >= suspicious_cutoff
        )
        top_bot_type = (
            susp_types.most_common(1)[0][0]
            if susp_types
            else type_counts.most_common(1)[0][0]
        )

        rows.append(
            {
                "ISO2": iso2,
                "ISO3": iso3,
                "Land": de_name,
                "Accounts": len(acc_list),
                "Verdächtig (>= 40)": susp_cnt,
                "Hochverdächtig (>= 70)": high_cnt,
                "Bot-Anteil (%)": round(bot_rate, 1),
                "Ø Bot-Score": round(sum(scores) / len(scores), 1) if scores else 0.0,
                "Max Bot-Score": round(max(scores), 1) if scores else 0.0,
                "Top Bot-Typ": top_bot_type,
            }
        )

    columns = [
        "ISO2",
        "ISO3",
        "Land",
        "Accounts",
        "Verdächtig (>= 40)",
        "Hochverdächtig (>= 70)",
        "Bot-Anteil (%)",
        "Ø Bot-Score",
        "Max Bot-Score",
        "Top Bot-Typ",
    ]
    df = pd.DataFrame(rows, columns=columns)
    if not df.empty:
        df = df.sort_values(
            by=["Verdächtig (>= 40)", "Accounts", "Ø Bot-Score", "Land"],
            ascending=[False, False, False, True],
        ).reset_index(drop=True)

    coverage = {
        "total": len(scoped_accounts),
        "with_country": len(scoped_accounts) - without_country,
        "without_country": without_country,
        "countries_count": len(by_country),
    }
    return df, coverage


WORLD_MAP_METRIC_CONFIG: dict[str, tuple[str, list[list[Any]], float | None, float | None, bool]] = {
    "Accounts": (
        "Accounts",
        [
            [0.0, "#134E4A"],
            [0.40, "#14B8A6"],
            [0.72, "#38BDF8"],
            [1.0, "#3B82F6"],
        ],
        None,
        None,
        True,
    ),
    "Verdächtig (>= 40)": (
        "Verdächtig",
        [
            [0.0, "#1E293B"],
            [0.35, "#F59E0B"],
            [0.70, "#FB923C"],
            [1.0, "#EF4444"],
        ],
        None,
        None,
        True,
    ),
    "Ø Bot-Score": (
        "Ø Score",
        [
            [0.0, "#115E59"],
            [0.39, "#14B8A6"],
            [0.55, "#F59E0B"],
            [0.70, "#EF4444"],
            [1.0, "#DC2626"],
        ],
        0.0,
        100.0,
        False,
    ),
    "Bot-Anteil (%)": (
        "Bot-Anteil %",
        [
            [0.0, "#115E59"],
            [0.39, "#14B8A6"],
            [0.55, "#F59E0B"],
            [0.70, "#EF4444"],
            [1.0, "#DC2626"],
        ],
        0.0,
        100.0,
        False,
    ),
}


_CONFLICT_GEO_ANCHORS: dict[str, tuple[float, float]] = {
    "Ukraine / Russland": (49.4, 31.4),
    "Nahost / Israel-Gaza": (31.5, 34.8),
    "Iran": (33.2, 52.8),
    "Taiwan / China": (23.7, 121.0),
    "Innenpolitik & Medien": (51.2, 10.4),
    "Krypto / Finanzen": (40.7, -74.0),
}

_ORIGIN_CENTROIDS: dict[str, tuple[float, float]] = {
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


def _build_origin_telemetry_arc_trace(
    origin_hotspots: Sequence[Mapping[str, Any]],
    target_coords: tuple[float, float],
) -> go.Scattergeo | None:
    """Build subtle geodesic telemetry arcs from top origin countries to the primary conflict anchor."""
    tgt_lat, tgt_lon = target_coords
    arc_lats: list[float | None] = []
    arc_lons: list[float | None] = []
    for orig in list(origin_hotspots)[:4]:
        orig_pos = _ORIGIN_CENTROIDS.get(str(orig.get("iso2") or "").upper())
        if not orig_pos or abs(orig_pos[0] - tgt_lat) + abs(orig_pos[1] - tgt_lon) < 4.0:
            continue
        arc_lats.extend([orig_pos[0], tgt_lat, None])
        arc_lons.extend([orig_pos[1], tgt_lon, None])
    if not arc_lats:
        return None
    return go.Scattergeo(
        lat=arc_lats,
        lon=arc_lons,
        mode="lines",
        line={"width": 1.35, "color": "rgba(56, 189, 248, 0.36)"},
        hoverinfo="skip",
        showlegend=False,
    )


def _build_conflict_radar_traces(
    conflict_hotspots: Sequence[Mapping[str, Any]],
    origin_hotspots: Sequence[Mapping[str, Any]] | None = None,
) -> list[go.Scattergeo]:
    """Build layered glowing radar hotspot rings and subtle geodesic arcs for active conflicts."""
    lats: list[float] = []
    lons: list[float] = []
    sizes: list[float] = []
    colors: list[str] = []
    hovers: list[str] = []
    labels: list[str] = []

    for row in conflict_hotspots:
        topic = str(row.get("topic") or "")
        coords = _CONFLICT_GEO_ANCHORS.get(topic)
        susp = int(row.get("suspicious") or 0)
        if not coords or susp <= 0:
            continue
        lat, lon = coords
        rate = float(row.get("bot_rate_pct") or 0.0)
        camps = int(row.get("campaigns") or 0)
        kws = [str(k) for k in (row.get("top_keywords") or ())[:3]]
        kw_line = f"<br>Keywords: #{' · #'.join(kws)}" if kws else ""
        lats.append(lat)
        lons.append(lon)
        sizes.append(min(22.0, 9.0 + (susp**0.5) * 1.45))
        colors.append(topic_rate_accent(rate))
        labels.append(topic.split("/")[0].strip())
        hovers.append(
            f"<b>Konfliktfeld: {topic}</b><br>"
            f"Auffällige Accounts: <b>{susp}</b> / {int(row.get('accounts') or 0)}<br>"
            f"Bot-Rate: <b>{rate:.1f}%</b> · Kampagnen: <b>{camps}</b>"
            f"{kw_line}"
        )

    if not lats:
        return []

    traces: list[go.Scattergeo] = []
    if origin_hotspots:
        arc_trace = _build_origin_telemetry_arc_trace(origin_hotspots, (lats[0], lons[0]))
        if arc_trace is not None:
            traces.append(arc_trace)

    traces.extend(
        [
            go.Scattergeo(
                lat=lats,
                lon=lons,
                mode="markers",
                marker={"size": [s * 2.55 for s in sizes], "color": colors, "opacity": 0.17, "line": {"width": 0}},
                hoverinfo="skip",
                showlegend=False,
            ),
            go.Scattergeo(
                lat=lats,
                lon=lons,
                mode="markers",
                marker={
                    "size": [s * 1.65 for s in sizes],
                    "color": colors,
                    "opacity": 0.34,
                    "line": {"width": 1.0, "color": colors},
                },
                hoverinfo="skip",
                showlegend=False,
            ),
            go.Scattergeo(
                lat=lats,
                lon=lons,
                mode="markers+text",
                text=labels,
                textposition="top center",
                textfont={"size": 10.5, "color": "#F8FAFC", "family": "JetBrains Mono, monospace"},
                marker={"size": sizes, "color": colors, "opacity": 0.96, "line": {"width": 1.6, "color": "#F8FAFC"}},
                hovertext=hovers,
                hoverinfo="text",
                showlegend=False,
            ),
        ]
    )
    return traces


def build_world_map_figure(
    country_df: pd.DataFrame,
    *,
    metric: str = "Accounts",
    scope: str = "world",
    height: int = 440,
    conflict_hotspots: Sequence[Mapping[str, Any]] | None = None,
    origin_hotspots: Sequence[Mapping[str, Any]] | None = None,
) -> go.Figure:
    """Build an obsidian Threat-Intelligence world map with optional pulsing conflict hotspots."""
    bar_title, colorscale, zmin, zmax, is_int_metric = WORLD_MAP_METRIC_CONFIG.get(
        metric, WORLD_MAP_METRIC_CONFIG["Accounts"]
    )
    col_key = metric if metric in country_df.columns else "Accounts"

    if country_df.empty:
        fig = go.Figure(
            data=[
                go.Choropleth(
                    locations=[],
                    z=[],
                    locationmode="ISO-3",
                    showscale=False,
                )
            ]
        )
    else:
        hover_texts = [
            (
                f"<b>{row['Land']} ({row['ISO2']})</b><br>"
                f"Accounts: <b>{int(row['Accounts'])}</b><br>"
                f"Verdächtig (>= 40): <b>{int(row['Verdächtig (>= 40)'])}</b> · "
                f"Hochverdächtig (>= 70): <b>{int(row['Hochverdächtig (>= 70)'])}</b><br>"
                f"Bot-Anteil: <b>{float(row['Bot-Anteil (%)']):.1f}%</b> · "
                f"Ø Bot-Score: <b>{float(row['Ø Bot-Score']):.1f}</b><br>"
                f"Dominanter Typ: {row['Top Bot-Typ']}"
            )
            for _, row in country_df.iterrows()
        ]

        z_values = country_df[col_key].tolist()
        colorbar_cfg: dict[str, Any] = {
            "title": {"text": bar_title, "font": {"size": 11, "color": "#CBD5E1"}},
            "tickfont": {"size": 10, "color": "#94A3B8"},
            "thickness": 10,
            "len": 0.68,
            "outlinewidth": 0,
            "bgcolor": "rgba(0,0,0,0)",
        }

        if is_int_metric and z_values:
            max_z = int(max(z_values))
            min_z = int(min(z_values))
            span = max(1, max_z - min_z)
            colorbar_cfg["tickformat"] = "d"
            colorbar_cfg["dtick"] = 1 if span <= 12 else max(1, round(span / 6))
            if zmin is None:
                zmin = float(min_z)
            if zmax is None:
                zmax = float(max(max_z, min_z + 1))

        choropleth_kwargs: dict[str, Any] = {
            "locations": country_df["ISO3"].tolist(),
            "z": z_values,
            "locationmode": "ISO-3",
            "text": hover_texts,
            "hoverinfo": "text",
            "colorscale": colorscale,
            "marker_line_color": "#060B16",
            "marker_line_width": 0.7,
            "colorbar": colorbar_cfg,
        }
        if zmin is not None:
            choropleth_kwargs["zmin"] = zmin
        if zmax is not None:
            choropleth_kwargs["zmax"] = zmax

        fig = go.Figure(data=[go.Choropleth(**choropleth_kwargs)])

    if conflict_hotspots:
        for trace in _build_conflict_radar_traces(conflict_hotspots, origin_hotspots):
            fig.add_trace(trace)

    geo_cfg: dict[str, Any] = {
        "scope": scope,
        "showframe": False,
        "showcoastlines": True,
        "coastlinecolor": "#283A56",
        "showcountries": True,
        "countrycolor": "#19263D",
        "showland": True,
        "landcolor": "#101B2E",
        "showocean": True,
        "oceancolor": "#060B16",
        "showlakes": True,
        "lakecolor": "#060B16",
        "bgcolor": "rgba(0,0,0,0)",
        "lonaxis": {"showgrid": True, "gridcolor": "rgba(56, 189, 248, 0.05)", "gridwidth": 0.6},
        "lataxis": {"showgrid": True, "gridcolor": "rgba(56, 189, 248, 0.05)", "gridwidth": 0.6},
    }
    if scope == "world":
        geo_cfg["projection_type"] = "natural earth"

    fig.update_layout(
        geo=geo_cfg,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font={"family": "Inter, sans-serif", "color": "#CBD5E1", "size": 12},
        height=height,
        margin={"t": 6, "b": 6, "l": 0, "r": 0},
        hoverlabel={
            "bgcolor": "#0B1325",
            "bordercolor": "rgba(56, 189, 248, 0.42)",
            "font": {"family": "Inter, sans-serif", "size": 12, "color": "#F8FAFC"},
        },
    )
    return fig
