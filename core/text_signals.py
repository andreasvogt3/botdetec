"""Lightweight, zero-dependency text metadata, language, keyword, and conflict-topic extractors.

Designed for fast, deterministic enrichment across YouTube, X, and Reddit without
requiring PyTorch/LLM models — enabling full backfill on existing Neon records and
PII-free narrative summaries compatible with Public Privacy Mode.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from core.constants import URL_SHORTENERS

_HASHTAG_RE = re.compile(r"(?:^|[\s(])#([A-Za-zÄÖÜäöüß0-9_]{2,40})\b", re.UNICODE)
_FULL_URL_RE = re.compile(r"https?://[^\s<>\"')\]}]+", re.IGNORECASE)
_WWW_URL_RE = re.compile(r"\bwww\.[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:/[^\s<>\"')\]}]*)?", re.IGNORECASE)
_SHORTENER_HOSTS_PATTERN = "|".join(re.escape(h) for h in sorted(URL_SHORTENERS | {"t.me", "wa.me"}))
_BARE_REDIRECT_RE = re.compile(
    rf"\b(?:{_SHORTENER_HOSTS_PATTERN})/[A-Za-z0-9_./?=&%-]{{2,}}",
    re.IGNORECASE,
)
_HANDLE_RE = re.compile(r"(?:^|\s)(?:@|u/)[A-Za-z0-9_.-]+", re.IGNORECASE)
_TOKEN_RE = re.compile(r"[A-Za-zÄÖÜäöüßА-Яа-яЁёІіЇїЄє0-9-]{3,}", re.UNICODE)
_ALPHA_TOKEN_RE = re.compile(r"[a-zäöüßàâçéèêëîïôûùüÿñáíóúćłńóśźżğışçöü]{2,}", re.IGNORECASE)
_WHITESPACE_RE = re.compile(r"\s+")
_PUNCT_STRIP_RE = re.compile(r"[^\w\s]", re.UNICODE)

_SCRIPT_RANGES: tuple[tuple[str, re.Pattern[str], int], ...] = (
    ("uk", re.compile(r"[іїєґІЇЄҐ]"), 1),
    ("ru", re.compile(r"[а-яА-ЯёЁ]"), 3),
    ("fa", re.compile(r"[پچژگ]"), 1),
    ("ar", re.compile(r"[\u0600-\u06FF]"), 3),
    ("he", re.compile(r"[\u0590-\u05FF]"), 3),
    ("ja", re.compile(r"[\u3040-\u30FF]"), 2),
    ("zh", re.compile(r"[\u4E00-\u9FFF]"), 2),
    ("ko", re.compile(r"[\uAC00-\uD7AF]"), 2),
)

_LANG_STOPWORDS: dict[str, frozenset[str]] = {
    "de": frozenset(
        {
            "der", "die", "das", "und", "ist", "nicht", "ich", "ein", "eine", "sie", "wir", "aber",
            "auch", "mit", "für", "auf", "den", "dem", "des", "von", "zu", "sich", "sind", "wird",
            "noch", "wie", "nur", "schon", "wenn", "oder", "dass", "haben", "kann", "hier", "mehr",
            "war", "werden", "über", "nach", "bei", "aus", "als", "ihr", "uns", "euch", "doch",
            "es", "im", "am", "er", "so", "da", "ja", "mal", "zum", "zur", "bis", "was", "wer",
        }
    ),
    "en": frozenset(
        {
            "the", "and", "that", "this", "with", "for", "you", "are", "not", "have", "from", "they",
            "was", "but", "what", "all", "were", "when", "your", "can", "there", "will", "just",
            "about", "their", "would", "people", "more", "like", "been", "because", "should", "into",
            "is", "of", "to", "it", "on", "be", "as", "at", "we", "he", "by", "or", "my", "if",
            "now", "out", "has", "had", "our", "who", "how", "why", "its", "his", "her", "she",
        }
    ),
    "fr": frozenset(
        {
            "les", "des", "est", "que", "pour", "dans", "pas", "une", "qui", "sur", "avec", "plus",
            "mais", "nous", "vous", "sont", "tout", "comme", "cette", "être", "fait", "aussi",
        }
    ),
    "es": frozenset(
        {
            "que", "los", "las", "por", "para", "con", "una", "del", "pero", "como", "más", "este",
            "esta", "son", "todo", "también", "cuando", "porque", "sobre", "entre", "desde",
        }
    ),
    "tr": frozenset(
        {
            "bir", "ve", "bu", "için", "ile", "ama", "çok", "daha", "olarak", "kadar", "gibi",
            "olan", "değil", "var", "yok", "her", "ben", "sen", "biz", "onlar",
        }
    ),
    "pl": frozenset(
        {
            "nie", "się", "jest", "jak", "ale", "tylko", "tego", "oraz", "przez", "jako", "który",
            "bardzo", "może", "będzie", "wszystko", "tutaj", "więc",
        }
    ),
}

_TOPIC_STOPWORDS: frozenset[str] = (
    frozenset().union(*_LANG_STOPWORDS.values())
    | frozenset(
        {
            "man", "mal", "jetzt", "immer", "wieder", "heute", "einfach", "ganz", "sehr", "gut",
            "viele", "viel", "also", "dann", "denn", "weil", "diese", "dieser", "dieses", "einem",
            "einen", "einer", "hat", "hatte", "hätte", "sein", "seine", "seinen", "keine", "kein",
            "keinen", "ihre", "ihren", "unter", "durch", "gegen", "ohne", "damit", "dazu", "dabei",
            "video", "kommentar", "kanal", "beitrag", "echt", "halt", "eben", "wohl", "wirklich",
            "genau", "richtig", "falsch", "alles", "nichts", "etwas", "jemand", "niemand", "selbst",
            "going", "really", "think", "know", "make", "made", "still", "even", "much", "many",
            "very", "some", "them", "then", "than", "only", "well", "good", "best", "here",
            "every", "other", "those", "these", "being", "where", "which", "while", "after", "before",
            "could", "never", "right", "wrong", "dont", "cant", "wont", "doesnt", "didnt", "thats",
            "youre", "theyre", "https", "http", "www", "com", "org", "net", "amp", "quot",
        }
    )
)


@dataclass(frozen=True)
class ConflictTopicSpec:
    """Single-source-of-truth specification for a geopolitical conflict or thematic OSINT category."""

    name: str
    short_label: str
    group: str  # "Konflikt", "Politik", or "Spam"
    lat: float | None = None
    lon: float | None = None
    label_dx: int = 0
    label_dy: int = -14
    exact_markers: tuple[str, ...] = ()
    prefix_markers: tuple[str, ...] = ()
    legacy_aliases: tuple[str, ...] = ()


# Ordered by priority on exact score ties: specific active geopolitical conflicts first,
# then broader political arenas, then commercial spam networks.
CONFLICT_TOPIC_CATALOG: tuple[ConflictTopicSpec, ...] = (
    ConflictTopicSpec(
        name="Ukraine / Russland",
        short_label="Ukraine / RU",
        group="Konflikt",
        lat=49.4,
        lon=31.4,
        label_dx=16,
        label_dy=-12,
        exact_markers=(
            "kyiv", "kiew", "selenskyj", "zelensky", "zelenskyy", "putin", "kreml", "kremlin",
            "donbas", "donbass", "krim", "crimea", "krimbrücke", "crimean bridge", "novorossiya",
            "taurus", "nato", "moskau", "moscow", "bachmut", "bakhmut", "kharkiv", "charkiw",
            "odessa", "odesa", "kursk", "ukrainewarvideoreport", "standwithukraine",
            "kyivindependent", "kyiv independent",
        ),
        prefix_markers=("ukrain", "russland", "russia", "russisch"),
    ),
    ConflictTopicSpec(
        name="Nahost / Israel-Gaza",
        short_label="Nahost",
        group="Konflikt",
        lat=31.5,
        lon=34.8,
        label_dx=-8,
        label_dy=16,
        exact_markers=(
            "hamas", "idf", "netanjahu", "netanyahu", "hisbollah", "hezbollah",
            "libanon", "lebanon", "beirut", "rafah", "telaviv", "tel aviv", "jerusalem",
            "westbank", "west bank", "westjordanland", "israelpalestine", "i24news",
            "freepalestine", "istandwithisrael", "siedler", "syria", "syrien", "damaskus",
        ),
        prefix_markers=("israel", "gaza", "nahost", "palästin", "palestin", "zionis"),
    ),
    ConflictTopicSpec(
        name="Iran / Persischer Golf",
        short_label="Iran / Golf",
        group="Konflikt",
        lat=32.4,
        lon=53.6,
        label_dx=16,
        label_dy=4,
        exact_markers=(
            "teheran", "tehran", "khamenei", "chamenei", "mullah", "mullahs", "irgc",
            "revolutionsgarde", "presstv", "press tv", "hormus", "hormuz", "strait of hormuz",
            "straße von hormus", "atomabkommen", "natanz", "fordow", "isfahan", "iaea",
            "huthi", "houthi", "houthis", "jemen", "yemen", "persischer golf", "persian gulf",
        ),
        prefix_markers=("iran", "persisch", "persian"),
        legacy_aliases=("Iran",),
    ),
    ConflictTopicSpec(
        name="USA / Kuba & Venezuela",
        short_label="USA / Kuba",
        group="Konflikt",
        lat=23.1,
        lon=-82.4,
        label_dx=-8,
        label_dy=14,
        exact_markers=(
            "havanna", "havana", "díaz-canel", "diaz-canel", "guantanamo",
            "guantánamo", "karibik", "caribbean", "schweinebucht", "bay of pigs", "ölblockade",
            "fuel blockade", "oil blockade", "southcom", "southern command",
            "caracas", "maduro", "castro", "latinamerica", "lateinamerika", "exilkubaner",
        ),
        prefix_markers=("kuba", "cuba", "venezuel"),
        legacy_aliases=("USA / Kuba",),
    ),
    ConflictTopicSpec(
        name="Taiwan / Indopazifik",
        short_label="Indopazifik",
        group="Konflikt",
        lat=23.7,
        lon=121.0,
        label_dx=0,
        label_dy=-14,
        exact_markers=(
            "taipeh", "taipei", "china", "peking", "beijing", "xi jinping", "jinping",
            "ccp", "kpch", "cgtn", "taiwanplus", "tsmc", "indopazifik", "indo-pacific",
            "südchinesisches meer", "south china sea", "nordkorea", "north korea",
            "pyongyang", "pjöngjang", "senkaku", "diaoyu",
        ),
        prefix_markers=("taiwan", "chines", "südchinesisch"),
        legacy_aliases=("Taiwan / China",),
    ),
    ConflictTopicSpec(
        name="US-Politik & Transatlantik",
        short_label="US-Politik",
        group="Politik",
        lat=38.9,
        lon=-77.0,
        label_dx=-10,
        label_dy=-14,
        exact_markers=(
            "trump", "maga", "rubio", "hegseth", "pentagon", "white house", "weißes haus",
            "capitol", "kapitol", "us-kongress", "us congress", "war powers", "truth social",
            "mar-a-lago", "strafzölle", "tariffs", "handelskrieg", "trade war", "grönland",
            "greenland", "midterms", "democrats", "republicans", "republikaner", "us-politik",
            "us-regierung", "washington",
        ),
        prefix_markers=("transatlant", "us-präsident", "us-zöll"),
    ),
    ConflictTopicSpec(
        name="Deutschland & Europa",
        short_label="DE & Europa",
        group="Politik",
        lat=51.2,
        lon=10.4,
        label_dx=-18,
        label_dy=-10,
        exact_markers=(
            "bundestag", "bundesregierung", "bundeskanzler", "bundeswehr", "schuldenbremse",
            "afd", "cdu", "csu", "spd", "grüne", "fdp", "bsw", "linke", "merz", "scholz",
            "habeck", "weidel", "wagenknecht", "ampel", "groko", "asylpolitik", "migrationspolitik",
            "gez", "rundfunkbeitrag", "öffentlich-rechtlich", "brüssel", "eu-kommission",
            "europaparlament", "von der leyen", "europawahl", "innenpolitik",
        ),
        prefix_markers=("bundestag", "bundesregier", "migrationsdebatte", "eu-politik"),
        legacy_aliases=("Innenpolitik & Medien",),
    ),
)

# Retired non-conflict categories (e.g., crypto scam is modeled as Bot-Motive / Bot-Type, not a conflict)
_RETIRED_TOPIC_ALIASES: frozenset[str] = frozenset({"krypto / finanzen", "krypto & finanz-spam"})

_TOPIC_BY_NAME: dict[str, ConflictTopicSpec] = {spec.name: spec for spec in CONFLICT_TOPIC_CATALOG}
_TOPIC_ALIAS_MAP: dict[str, str] = {alias: "Sonstiges" for alias in _RETIRED_TOPIC_ALIASES}
for _spec in CONFLICT_TOPIC_CATALOG:
    _TOPIC_ALIAS_MAP[_spec.name.lower()] = _spec.name
    for _alias in _spec.legacy_aliases:
        _TOPIC_ALIAS_MAP[_alias.lower()] = _spec.name

CONFLICT_TOPIC_SHORT_LABELS: dict[str, str] = {spec.name: spec.short_label for spec in CONFLICT_TOPIC_CATALOG}
CONFLICT_TOPIC_GROUPS: dict[str, str] = {spec.name: spec.group for spec in CONFLICT_TOPIC_CATALOG}
CONFLICT_GLOBE_ANCHORS: dict[str, tuple[float, float, str, int, int]] = {
    spec.name: (spec.lat, spec.lon, spec.short_label, spec.label_dx, spec.label_dy)
    for spec in CONFLICT_TOPIC_CATALOG
    if spec.group == "Konflikt" and spec.lat is not None and spec.lon is not None
}
CONFLICT_GEO_ANCHORS: dict[str, tuple[float, float]] = {
    spec.name: (spec.lat, spec.lon)
    for spec in CONFLICT_TOPIC_CATALOG
    if spec.group == "Konflikt" and spec.lat is not None and spec.lon is not None
}


def _compile_topic_pattern(spec: ConflictTopicSpec) -> re.Pattern[str]:
    """Compile a word-boundary regex for exact markers and prefix markers."""
    parts: list[str] = []
    if spec.exact_markers:
        exact_alt = "|".join(re.escape(m) for m in sorted(spec.exact_markers, key=len, reverse=True))
        parts.append(rf"(?<!\w)(?:{exact_alt})(?!\w)")
    if spec.prefix_markers:
        prefix_alt = "|".join(re.escape(m) for m in sorted(spec.prefix_markers, key=len, reverse=True))
        parts.append(rf"(?<!\w)(?:{prefix_alt})")
    return re.compile("|".join(parts), re.IGNORECASE | re.UNICODE)


_COMPILED_TOPIC_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (spec.name, _compile_topic_pattern(spec)) for spec in CONFLICT_TOPIC_CATALOG
)


def normalize_conflict_topic(topic: str | None) -> str:
    """Normalize canonical and legacy conflict topic names to the active catalog."""
    raw = str(topic or "").strip()
    if not raw or raw.lower() == "sonstiges":
        return "Sonstiges"
    return _TOPIC_ALIAS_MAP.get(raw.lower(), raw)


def get_conflict_topic_spec(topic: str | None) -> ConflictTopicSpec | None:
    """Return the catalog specification for a canonical or legacy conflict topic name."""
    return _TOPIC_BY_NAME.get(normalize_conflict_topic(topic))


def is_geopolitical_conflict(topic: str | None) -> bool:
    """Return True only for active geopolitical conflict theaters (not domestic politics or Sonstiges)."""
    return CONFLICT_TOPIC_GROUPS.get(normalize_conflict_topic(topic)) == "Konflikt"


def extract_hashtags(text: str) -> list[str]:
    """Extract unique hashtags (without leading ``#``) from free text."""
    if not text:
        return []
    seen: list[str] = []
    seen_low: set[str] = set()
    for match in _HASHTAG_RE.finditer(text):
        tag = match.group(1)
        if tag.isdigit():
            continue
        low = tag.lower()
        if low not in seen_low:
            seen_low.add(low)
            seen.append(tag)
    return seen


def extract_urls(text: str) -> list[str]:
    """Extract unique full, ``www.``, and known shortener/redirect URLs from free text."""
    if not text:
        return []
    candidates: list[str] = []
    for pattern in (_FULL_URL_RE, _WWW_URL_RE, _BARE_REDIRECT_RE):
        for match in pattern.finditer(text):
            cleaned = match.group(0).rstrip(".,;:!?)")
            if cleaned:
                candidates.append(cleaned)

    deduped: list[str] = []
    seen: set[str] = set()
    for url in candidates:
        low = url.lower()
        # Avoid adding a bare/www substring already covered by a full https:// match
        if low in seen or any(low in existing for existing in seen):
            continue
        seen.add(low)
        deduped.append(url)
    return deduped


def detect_language(text: str) -> str | None:
    """Detect primary language (ISO-639-1) via Unicode script + stopword scoring."""
    raw = str(text or "").strip()
    if not raw:
        return None
    cleaned = _FULL_URL_RE.sub(" ", raw)
    cleaned = _HANDLE_RE.sub(" ", cleaned).strip()
    if len(cleaned) < 8:
        return None

    total_alpha = sum(1 for ch in cleaned if ch.isalpha())
    for lang_code, script_re, min_hits in _SCRIPT_RANGES:
        hits = len(script_re.findall(cleaned))
        if hits < min_hits:
            continue
        if lang_code == "uk":
            effective_hits = len(_SCRIPT_RANGES[1][1].findall(cleaned)) + hits
            min_total = 3
        elif lang_code == "fa":
            effective_hits = len(_SCRIPT_RANGES[3][1].findall(cleaned))
            min_total = 3
        else:
            effective_hits = hits
            min_total = min_hits
        if effective_hits < min_total or (total_alpha and effective_hits / total_alpha < 0.25):
            continue
        return lang_code

    tokens = [t.lower() for t in _ALPHA_TOKEN_RE.findall(cleaned)]
    if len(tokens) < 3:
        return None

    best_lang: str | None = None
    best_hits = 0
    for lang_code, stopwords in _LANG_STOPWORDS.items():
        hits = sum(1 for tok in tokens if tok in stopwords)
        if hits > best_hits:
            best_hits = hits
            best_lang = lang_code

    if best_hits >= 2 or (best_hits == 1 and len(tokens) <= 6):
        return best_lang
    if any(ch in cleaned for ch in "äöüßÄÖÜ"):
        return "de"
    return None


def extract_topic_keywords(texts: Sequence[str], top_n: int = 5) -> list[str]:
    """Extract PII-free top topic keywords from a group of texts (clusters/campaigns)."""
    if not texts:
        return []
    counts: Counter[str] = Counter()
    display_form: dict[str, Counter[str]] = {}

    for text in texts:
        cleaned = _FULL_URL_RE.sub(" ", str(text or ""))
        cleaned = _HANDLE_RE.sub(" ", cleaned)
        for token in _TOKEN_RE.findall(cleaned):
            low = token.lower().strip("-")
            if len(low) < 3 or low.isdigit() or low in _TOPIC_STOPWORDS:
                continue
            counts[low] += 1
            display_form.setdefault(low, Counter())[token.strip("-")] += 1

    keywords: list[str] = []
    for low, _cnt in counts.most_common(top_n):
        best_surface = display_form[low].most_common(1)[0][0]
        keywords.append(best_surface)
    return keywords


def classify_conflict_topic(
    context_label: str = "",
    texts: Sequence[str] = (),
    hashtags: Sequence[str] = (),
) -> str:
    """Classify a context/cluster/campaign into a geopolitical or thematic focus area.

    Uses word-boundary regexes (preventing substring false positives such as ``eth`` in
    ``whether`` or ``xi`` in ``exist``) and weights explicit context titles / hashtags 3x
    higher than individual comment texts.
    """
    primary_blob = " ".join(part for part in (str(context_label or ""), " ".join(str(h) for h in hashtags)) if part)
    body_blob = " ".join(str(t) for t in texts[:30] if t)
    if not primary_blob.strip() and not body_blob.strip():
        return "Sonstiges"

    best_topic = "Sonstiges"
    best_score = 0
    for topic, pattern in _COMPILED_TOPIC_PATTERNS:
        score = 0
        if primary_blob:
            score += len(pattern.findall(primary_blob)) * 3
        if body_blob:
            score += len(pattern.findall(body_blob))
        if score > best_score:
            best_score = score
            best_topic = topic
    return best_topic


def normalize_text_fingerprint(text: str, *, min_length: int = 30) -> str | None:
    """Return a short deterministic SHA-1 fingerprint for substantive copy-paste texts."""
    cleaned = _FULL_URL_RE.sub(" ", str(text or ""))
    cleaned = _HANDLE_RE.sub(" ", cleaned)
    cleaned = _PUNCT_STRIP_RE.sub(" ", cleaned).lower()
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
    if len(cleaned) < min_length:
        return None
    return hashlib.sha1(cleaned.encode("utf-8")).hexdigest()[:12]
