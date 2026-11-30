"""Geographic normalization, country lookup, and Plotly world map builder for botdetec.

Pure Python lookup tables (ISO 3166-1 alpha-2 -> alpha-3 & German names) so the
dashboard renders offline with zero heavy geo dependencies.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any, Mapping, Optional, Sequence

import pandas as pd
import plotly.graph_objects as go

from .theme import PALETTE

# ISO 3166-1 alpha-2 -> (ISO 3166-1 alpha-3, German display name)
ISO2_TO_COUNTRY: dict[str, tuple[str, str]] = {
    "AD": ("AND", "Andorra"),
    "AE": ("ARE", "Vereinigte Arabische Emirate"),
    "AF": ("AFG", "Afghanistan"),
    "AG": ("ATG", "Antigua und Barbuda"),
    "AL": ("ALB", "Albanien"),
    "AM": ("ARM", "Armenien"),
    "AO": ("AGO", "Angola"),
    "AR": ("ARG", "Argentinien"),
    "AT": ("AUT", "Österreich"),
    "AU": ("AUS", "Australien"),
    "AZ": ("AZE", "Aserbaidschan"),
    "BA": ("BIH", "Bosnien und Herzegowina"),
    "BB": ("BRB", "Barbados"),
    "BD": ("BGD", "Bangladesch"),
    "BE": ("BEL", "Belgien"),
    "BF": ("BFA", "Burkina Faso"),
    "BG": ("BGR", "Bulgarien"),
    "BH": ("BHR", "Bahrain"),
    "BI": ("BDI", "Burundi"),
    "BJ": ("BEN", "Benin"),
    "BN": ("BRN", "Brunei"),
    "BO": ("BOL", "Bolivien"),
    "BR": ("BRA", "Brasilien"),
    "BS": ("BHS", "Bahamas"),
    "BT": ("BTN", "Bhutan"),
    "BW": ("BWA", "Botswana"),
    "BY": ("BLR", "Belarus"),
    "BZ": ("BLZ", "Belize"),
    "CA": ("CAN", "Kanada"),
    "CD": ("COD", "DR Kongo"),
    "CF": ("CAF", "Zentralafrikanische Republik"),
    "CG": ("COG", "Republik Kongo"),
    "CH": ("CHE", "Schweiz"),
    "CI": ("CIV", "Elfenbeinküste"),
    "CL": ("CHL", "Chile"),
    "CM": ("CMR", "Kamerun"),
    "CN": ("CHN", "China"),
    "CO": ("COL", "Kolumbien"),
    "CR": ("CRI", "Costa Rica"),
    "CU": ("CUB", "Kuba"),
    "CV": ("CPV", "Kap Verde"),
    "CY": ("CYP", "Zypern"),
    "CZ": ("CZE", "Tschechien"),
    "DE": ("DEU", "Deutschland"),
    "DJ": ("DJI", "Dschibuti"),
    "DK": ("DNK", "Dänemark"),
    "DM": ("DMA", "Dominica"),
    "DO": ("DOM", "Dominikanische Republik"),
    "DZ": ("DZA", "Algerien"),
    "EC": ("ECU", "Ecuador"),
    "EE": ("EST", "Estland"),
    "EG": ("EGY", "Ägypten"),
    "ER": ("ERI", "Eritrea"),
    "ES": ("ESP", "Spanien"),
    "ET": ("ETH", "Äthiopien"),
    "FI": ("FIN", "Finnland"),
    "FJ": ("FJI", "Fidschi"),
    "FR": ("FRA", "Frankreich"),
    "GA": ("GAB", "Gabun"),
    "GB": ("GBR", "Vereinigtes Königreich"),
    "GD": ("GRD", "Grenada"),
    "GE": ("GEO", "Georgien"),
    "GH": ("GHA", "Ghana"),
    "GM": ("GMB", "Gambia"),
    "GN": ("GIN", "Guinea"),
    "GQ": ("GNQ", "Äquatorialguinea"),
    "GR": ("GRC", "Griechenland"),
    "GT": ("GTM", "Guatemala"),
    "GW": ("GNB", "Guinea-Bissau"),
    "GY": ("GUY", "Guyana"),
    "HK": ("HKG", "Hongkong"),
    "HN": ("HND", "Honduras"),
    "HR": ("HRV", "Kroatien"),
    "HT": ("HTI", "Haiti"),
    "HU": ("HUN", "Ungarn"),
    "ID": ("IDN", "Indonesien"),
    "IE": ("IRL", "Irland"),
    "IL": ("ISR", "Israel"),
    "IN": ("IND", "Indien"),
    "IQ": ("IRQ", "Irak"),
    "IR": ("IRN", "Iran"),
    "IS": ("ISL", "Island"),
    "IT": ("ITA", "Italien"),
    "JM": ("JAM", "Jamaika"),
    "JO": ("JOR", "Jordanien"),
    "JP": ("JPN", "Japan"),
    "KE": ("KEN", "Kenia"),
    "KG": ("KGZ", "Kirgisistan"),
    "KH": ("KHM", "Kambodscha"),
    "KP": ("PRK", "Nordkorea"),
    "KR": ("KOR", "Südkorea"),
    "KW": ("KWT", "Kuwait"),
    "KZ": ("KAZ", "Kasachstan"),
    "LA": ("LAO", "Laos"),
    "LB": ("LBN", "Libanon"),
    "LI": ("LIE", "Liechtenstein"),
    "LK": ("LKA", "Sri Lanka"),
    "LR": ("LBR", "Liberia"),
    "LS": ("LSO", "Lesotho"),
    "LT": ("LTU", "Litauen"),
    "LU": ("LUX", "Luxemburg"),
    "LV": ("LVA", "Lettland"),
    "LY": ("LBY", "Libyen"),
    "MA": ("MAR", "Marokko"),
    "MC": ("MCO", "Monaco"),
    "MD": ("MDA", "Moldau"),
    "ME": ("MNE", "Montenegro"),
    "MG": ("MDG", "Madagaskar"),
    "MK": ("MKD", "Nordmazedonien"),
    "ML": ("MLI", "Mali"),
    "MM": ("MMR", "Myanmar"),
    "MN": ("MNG", "Mongolei"),
    "MR": ("MRT", "Mauretanien"),
    "MT": ("MLT", "Malta"),
    "MU": ("MUS", "Mauritius"),
    "MV": ("MDV", "Malediven"),
    "MW": ("MWI", "Malawi"),
    "MX": ("MEX", "Mexiko"),
    "MY": ("MYS", "Malaysia"),
    "MZ": ("MOZ", "Mosambik"),
    "NA": ("NAM", "Namibia"),
    "NE": ("NER", "Niger"),
    "NG": ("NGA", "Nigeria"),
    "NI": ("NIC", "Nicaragua"),
    "NL": ("NLD", "Niederlande"),
    "NO": ("NOR", "Norwegen"),
    "NP": ("NPL", "Nepal"),
    "NZ": ("NZL", "Neuseeland"),
    "OM": ("OMN", "Oman"),
    "PA": ("PAN", "Panama"),
    "PE": ("PER", "Peru"),
    "PG": ("PNG", "Papua-Neuguinea"),
    "PH": ("PHL", "Philippinen"),
    "PK": ("PAK", "Pakistan"),
    "PL": ("POL", "Polen"),
    "PR": ("PRI", "Puerto Rico"),
    "PS": ("PSE", "Palästina"),
    "PT": ("PRT", "Portugal"),
    "PY": ("PRY", "Paraguay"),
    "QA": ("QAT", "Katar"),
    "RO": ("ROU", "Rumänien"),
    "RS": ("SRB", "Serbien"),
    "RU": ("RUS", "Russland"),
    "RW": ("RWA", "Ruanda"),
    "SA": ("SAU", "Saudi-Arabien"),
    "SD": ("SDN", "Sudan"),
    "SE": ("SWE", "Schweden"),
    "SG": ("SGP", "Singapur"),
    "SI": ("SVN", "Slowenien"),
    "SK": ("SVK", "Slowakei"),
    "SL": ("SLE", "Sierra Leone"),
    "SN": ("SEN", "Senegal"),
    "SO": ("SOM", "Somalia"),
    "SR": ("SUR", "Suriname"),
    "SS": ("SSD", "Südsudan"),
    "SV": ("SLV", "El Salvador"),
    "SY": ("SYR", "Syrien"),
    "SZ": ("SWZ", "Eswatini"),
    "TD": ("TCD", "Tschad"),
    "TG": ("TGO", "Togo"),
    "TH": ("THA", "Thailand"),
    "TJ": ("TJK", "Tadschikistan"),
    "TL": ("TLS", "Osttimor"),
    "TM": ("TKM", "Turkmenistan"),
    "TN": ("TUN", "Tunesien"),
    "TR": ("TUR", "Türkei"),
    "TT": ("TTO", "Trinidad und Tobago"),
    "TW": ("TWN", "Taiwan"),
    "TZ": ("TZA", "Tansania"),
    "UA": ("UKR", "Ukraine"),
    "UG": ("UGA", "Uganda"),
    "US": ("USA", "USA"),
    "UY": ("URY", "Uruguay"),
    "UZ": ("UZB", "Usbekistan"),
    "VE": ("VEN", "Venezuela"),
    "VN": ("VNM", "Vietnam"),
    "YE": ("YEM", "Jemen"),
    "ZA": ("ZAF", "Südafrika"),
    "ZM": ("ZMB", "Sambia"),
    "ZW": ("ZWE", "Simbabwe"),
    "XK": ("XKX", "Kosovo"),
}

ISO3_TO_ISO2: dict[str, str] = {iso3: iso2 for iso2, (iso3, _) in ISO2_TO_COUNTRY.items()}

# Common free-text location / country keywords (lowercase) -> ISO-2
LOCATION_KEYWORD_TO_ISO2: dict[str, str] = {
    # DACH
    "germany": "DE",
    "deutschland": "DE",
    "berlin": "DE",
    "münchen": "DE",
    "munich": "DE",
    "hamburg": "DE",
    "köln": "DE",
    "cologne": "DE",
    "frankfurt": "DE",
    "stuttgart": "DE",
    "düsseldorf": "DE",
    "leipzig": "DE",
    "austria": "AT",
    "österreich": "AT",
    "wien": "AT",
    "vienna": "AT",
    "graz": "AT",
    "salzburg": "AT",
    "switzerland": "CH",
    "schweiz": "CH",
    "suisse": "CH",
    "zürich": "CH",
    "zurich": "CH",
    "basel": "CH",
    "bern": "CH",
    "geneva": "CH",
    "genf": "CH",
    # Europe
    "united kingdom": "GB",
    "england": "GB",
    "london": "GB",
    "scotland": "GB",
    "france": "FR",
    "frankreich": "FR",
    "paris": "FR",
    "spain": "ES",
    "spanien": "ES",
    "madrid": "ES",
    "barcelona": "ES",
    "italy": "IT",
    "italien": "IT",
    "rome": "IT",
    "milan": "IT",
    "netherlands": "NL",
    "niederlande": "NL",
    "amsterdam": "NL",
    "belgium": "BE",
    "belgien": "BE",
    "brussels": "BE",
    "poland": "PL",
    "polen": "PL",
    "warsaw": "PL",
    "ukraine": "UA",
    "kyiv": "UA",
    "kiev": "UA",
    "russia": "RU",
    "russland": "RU",
    "moscow": "RU",
    "moskau": "RU",
    "st. petersburg": "RU",
    "saint petersburg": "RU",
    "belarus": "BY",
    "minsk": "BY",
    "sweden": "SE",
    "schweden": "SE",
    "stockholm": "SE",
    "norway": "NO",
    "oslo": "NO",
    "denmark": "DK",
    "copenhagen": "DK",
    "finland": "FI",
    "helsinki": "FI",
    "czechia": "CZ",
    "czech republic": "CZ",
    "prague": "CZ",
    "hungary": "HU",
    "budapest": "HU",
    "romania": "RO",
    "bucharest": "RO",
    "greece": "GR",
    "athens": "GR",
    "turkey": "TR",
    "türkei": "TR",
    "türkiye": "TR",
    "istanbul": "TR",
    "ankara": "TR",
    "portugal": "PT",
    "lisbon": "PT",
    "ireland": "IE",
    "dublin": "IE",
    "luxembourg": "LU",
    "luxemburg": "LU",
    # Americas
    "united states": "US",
    "usa": "US",
    "u.s.a": "US",
    "new york": "US",
    "san francisco": "US",
    "los angeles": "US",
    "california": "US",
    "texas": "US",
    "miami": "US",
    "chicago": "US",
    "washington": "US",
    "canada": "CA",
    "kanada": "CA",
    "toronto": "CA",
    "vancouver": "CA",
    "mexico": "MX",
    "mexiko": "MX",
    "brazil": "BR",
    "brasilien": "BR",
    "brasil": "BR",
    "são paulo": "BR",
    "sao paulo": "BR",
    "rio de janeiro": "BR",
    "argentina": "AR",
    "buenos aires": "AR",
    "colombia": "CO",
    "venezuela": "VE",
    "paraguay": "PY",
    # Asia / Africa / Oceania
    "india": "IN",
    "indien": "IN",
    "mumbai": "IN",
    "bangalore": "IN",
    "bengaluru": "IN",
    "delhi": "IN",
    "new delhi": "IN",
    "china": "CN",
    "beijing": "CN",
    "shanghai": "CN",
    "shenzhen": "CN",
    "japan": "JP",
    "tokyo": "JP",
    "south korea": "KR",
    "seoul": "KR",
    "vietnam": "VN",
    "hanoi": "VN",
    "ho chi minh": "VN",
    "philippines": "PH",
    "manila": "PH",
    "indonesia": "ID",
    "jakarta": "ID",
    "thailand": "TH",
    "bangkok": "TH",
    "singapore": "SG",
    "singapur": "SG",
    "malaysia": "MY",
    "pakistan": "PK",
    "bangladesh": "BD",
    "iran": "IR",
    "tehran": "IR",
    "israel": "IL",
    "tel aviv": "IL",
    "united arab emirates": "AE",
    "dubai": "AE",
    "abu dhabi": "AE",
    "saudi arabia": "SA",
    "nigeria": "NG",
    "lagos": "NG",
    "abuja": "NG",
    "egypt": "EG",
    "ägypten": "EG",
    "cairo": "EG",
    "south africa": "ZA",
    "kenya": "KE",
    "nairobi": "KE",
    "ghana": "GH",
    "morocco": "MA",
    "australia": "AU",
    "australien": "AU",
    "sydney": "AU",
    "melbourne": "AU",
    "new zealand": "NZ",
    "azerbaijan": "AZ",
    "aserbaidschan": "AZ",
}

# Also allow German country names themselves as direct matches
for _iso2, (_, _de_name) in ISO2_TO_COUNTRY.items():
    LOCATION_KEYWORD_TO_ISO2.setdefault(_de_name.lower(), _iso2)


def normalize_country_code(
    raw_country: Optional[str] = None,
    location: Optional[str] = None,
) -> Optional[str]:
    """Normalize a raw ISO-2/ISO-3 code or free-text profile location into ISO 3166-1 alpha-2."""
    for candidate in (raw_country, location):
        if not candidate:
            continue
        cleaned = str(candidate).strip()
        if not cleaned:
            continue

        upper = cleaned.upper()
        if upper == "UK":
            return "GB"
        if upper in ISO2_TO_COUNTRY:
            return upper
        if upper in ISO3_TO_ISO2:
            return ISO3_TO_ISO2[upper]

        lower = cleaned.lower()
        if lower in LOCATION_KEYWORD_TO_ISO2:
            return LOCATION_KEYWORD_TO_ISO2[lower]

        # Split comma/slash/pipe separated location strings (e.g. "Lagos, Nigeria")
        parts = [p.strip() for p in re.split(r"[,/|·\-]+", cleaned) if p.strip()]
        for part in reversed(parts):
            p_upper = part.upper()
            if p_upper == "UK":
                return "GB"
            if p_upper in ISO2_TO_COUNTRY:
                return p_upper
            if p_upper in ISO3_TO_ISO2:
                return ISO3_TO_ISO2[p_upper]
            p_lower = part.lower()
            if p_lower in LOCATION_KEYWORD_TO_ISO2:
                return LOCATION_KEYWORD_TO_ISO2[p_lower]

        # Substring word-boundary scan for multi-word places (e.g. "Living in New York City")
        for kw, code in LOCATION_KEYWORD_TO_ISO2.items():
            if len(kw) >= 4 and re.search(rf"\b{re.escape(kw)}\b", lower):
                return code

    return None


def extract_account_country(account: Mapping[str, Any]) -> tuple[Optional[str], Optional[str], str]:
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
    suspicious_cutoff: float = 40.0,
    high_risk_cutoff: float = 70.0,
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

        type_counts = Counter(str(a.get("bot_type") or "Unauffällig") for a in acc_list)
        # Prefer showing the dominant non-benign bot type if any suspicious accounts exist
        susp_types = Counter(
            str(a.get("bot_type") or "Unauffällig")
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


def build_world_map_figure(
    country_df: pd.DataFrame,
    *,
    metric: str = "Accounts",
    scope: str = "world",
    height: int = 440,
) -> go.Figure:
    """Build a dark-slate Threat-Intelligence Choropleth world map via Plotly."""
    metric_meta: dict[str, tuple[str, list[list[Any]], Optional[float], Optional[float], bool]] = {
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

    bar_title, colorscale, zmin, zmax, is_int_metric = metric_meta.get(
        metric, metric_meta["Accounts"]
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
            "thickness": 11,
            "len": 0.72,
            "outlinewidth": 0,
            "bgcolor": "rgba(0,0,0,0)",
        }

        if is_int_metric and z_values:
            max_z = int(max(z_values))
            min_z = int(min(z_values))
            span = max(1, max_z - min_z)
            colorbar_cfg["tickformat"] = "d"
            colorbar_cfg["dtick"] = 1 if span <= 12 else max(1, int(round(span / 6)))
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
            "marker_line_color": "#090E1A",
            "marker_line_width": 0.7,
            "colorbar": colorbar_cfg,
        }
        if zmin is not None:
            choropleth_kwargs["zmin"] = zmin
        if zmax is not None:
            choropleth_kwargs["zmax"] = zmax

        fig = go.Figure(data=[go.Choropleth(**choropleth_kwargs)])

    geo_cfg: dict[str, Any] = {
        "scope": scope,
        "showframe": False,
        "showcoastlines": True,
        "coastlinecolor": "#334155",
        "showcountries": True,
        "countrycolor": "#1E293B",
        "showland": True,
        "landcolor": "#131C2E",
        "showocean": True,
        "oceancolor": "#090E1A",
        "showlakes": True,
        "lakecolor": "#090E1A",
        "bgcolor": "rgba(0,0,0,0)",
    }
    if scope == "world":
        geo_cfg["projection_type"] = "natural earth"

    fig.update_layout(
        geo=geo_cfg,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font={"family": "Inter, sans-serif", "color": "#CBD5E1", "size": 12},
        height=height,
        margin={"t": 8, "b": 8, "l": 0, "r": 0},
        hoverlabel={
            "bgcolor": "#0F172A",
            "bordercolor": PALETTE["border_strong"],
            "font": {"family": "Inter, sans-serif", "size": 12, "color": "#F8FAFC"},
        },
    )
    return fig
