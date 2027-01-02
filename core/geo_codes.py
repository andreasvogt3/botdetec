"""Pure-Python ISO 3166-1 country lookup tables and free-text location normalization.

Intentionally has zero UI, Pandas, or Plotly dependencies so CLI pipelines can
normalize profile countries without loading dashboard libraries.
"""

from __future__ import annotations

import re
from functools import lru_cache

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
    "atlanta": "US",
    "austin": "US",
    "baltimore": "US",
    "boston": "US",
    "brooklyn": "US",
    "charlotte": "US",
    "chicago": "US",
    "cincinnati": "US",
    "cleveland": "US",
    "dallas": "US",
    "denver": "US",
    "detroit": "US",
    "houston": "US",
    "indianapolis": "US",
    "kansas city": "US",
    "las vegas": "US",
    "manhattan": "US",
    "miami": "US",
    "minneapolis": "US",
    "nashville": "US",
    "new orleans": "US",
    "orlando": "US",
    "philadelphia": "US",
    "phoenix": "US",
    "pittsburgh": "US",
    "portland": "US",
    "raleigh": "US",
    "sacramento": "US",
    "salt lake city": "US",
    "san diego": "US",
    "san jose": "US",
    "seattle": "US",
    "tampa": "US",
    "washington": "US",
    "wilmington": "US",
    "canada": "CA",
    "kanada": "CA",
    "toronto": "CA",
    "vancouver": "CA",
    "ottawa": "CA",
    "montreal": "CA",
    "calgary": "CA",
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
    "bogota": "CO",
    "bogotá": "CO",
    "medellin": "CO",
    "venezuela": "VE",
    "paraguay": "PY",
    # Extra DACH / Israel cities
    "bremen": "DE",
    "hannover": "DE",
    "nürnberg": "DE",
    "dresden": "DE",
    "bonn": "DE",
    "essen": "DE",
    "dortmund": "DE",
    "jerusalem": "IL",
    "haifa": "IL",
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

# Comma-delimited 2-letter US state suffixes that otherwise collide with ISO-2 country codes
# (e.g. "Denver, CO" -> US, not Colombia; "Atlanta, GA" -> US, not Gabon).
_US_DOMINANT_STATE_CODES: frozenset[str] = frozenset(
    {
        "TX", "NY", "FL", "OH", "MI", "NJ", "WA", "OR", "NV", "UT", "CO", "GA",
        "MD", "AZ", "LA", "PA", "VA", "MA", "NC", "SC", "TN", "MN", "WI", "MO",
        "AL", "KY", "OK", "IA", "KS", "AR", "MS", "NE", "NM", "WV", "HI", "NH",
        "ME", "RI", "MT", "SD", "ND", "AK", "VT", "WY", "DC", "CT", "ID",
    }
)

_SORTED_LOCATION_KEYWORDS: list[str] = sorted(
    (kw for kw in LOCATION_KEYWORD_TO_ISO2 if len(kw) >= 4),
    key=len,
    reverse=True,
)
_LOCATION_KEYWORD_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(kw) for kw in _SORTED_LOCATION_KEYWORDS) + r")\b"
)


def _lookup_structured_country(token: str) -> str | None:
    """Resolve an exact structured ISO-2, ISO-3, UK alias, or keyword token to ISO-2."""
    upper = token.upper()
    if upper == "UK":
        return "GB"
    if upper in ISO2_TO_COUNTRY:
        return upper
    if upper in ISO3_TO_ISO2:
        return ISO3_TO_ISO2[upper]
    return LOCATION_KEYWORD_TO_ISO2.get(token.lower())


def _lookup_location_place(token: str) -> str | None:
    """Resolve full place/country names or ISO-3 codes without colliding on 2-letter tags."""
    upper = token.upper()
    if upper == "UK":
        return "GB"
    if upper in ISO3_TO_ISO2:
        return ISO3_TO_ISO2[upper]
    return LOCATION_KEYWORD_TO_ISO2.get(token.lower())


def _parse_free_text_location(location: str) -> str | None:
    """Parse free-text profile location while preventing US state and slash-tag false positives."""
    direct = _lookup_structured_country(location)
    if direct:
        return direct

    comma_parts = [p.strip() for p in location.split(",") if p.strip()]
    for part in reversed(comma_parts):
        matched = _lookup_location_place(part)
        if matched:
            return matched

    if len(comma_parts) >= 2:
        for part in reversed(comma_parts):
            if len(part) != 2:
                continue
            upper = part.upper()
            if upper in _US_DOMINANT_STATE_CODES:
                return "US"
            if upper == "UK":
                return "GB"
            if upper in ISO2_TO_COUNTRY:
                return upper

    match = _LOCATION_KEYWORD_RE.search(location.lower())
    if match:
        return LOCATION_KEYWORD_TO_ISO2.get(match.group(0))
    return None


@lru_cache(maxsize=4096)
def _normalize_country_code_cached(raw_country: str, location: str) -> str | None:
    """Memoized ISO-2 country normalization for raw country codes and free-text locations."""
    if raw_country:
        direct = _lookup_structured_country(raw_country) or _parse_free_text_location(raw_country)
        if direct:
            return direct
    if location:
        return _parse_free_text_location(location)
    return None


def normalize_country_code(
    raw_country: str | None = None,
    location: str | None = None,
) -> str | None:
    """Normalize a raw ISO-2/ISO-3 code or free-text profile location into ISO 3166-1 alpha-2."""
    raw_str = str(raw_country).strip() if raw_country else ""
    loc_str = str(location).strip() if location else ""
    if not raw_str and not loc_str:
        return None
    return _normalize_country_code_cached(raw_str, loc_str)
