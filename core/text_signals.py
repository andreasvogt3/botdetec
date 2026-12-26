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
    ("zh", re.compile(r"[\u4E00-\u9FFF]"), 2),
    ("ja", re.compile(r"[\u3040-\u30FF]"), 2),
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
            "very", "some", "them", "then", "than", "only", "also", "well", "good", "best", "here",
            "every", "other", "those", "these", "being", "where", "which", "while", "after", "before",
            "could", "never", "right", "wrong", "dont", "cant", "wont", "doesnt", "didnt", "thats",
            "youre", "theyre", "https", "http", "www", "com", "org", "net", "amp", "quot",
        }
    )
)

_CONFLICT_TOPIC_RULES: tuple[tuple[str, frozenset[str]], ...] = (
    (
        "Ukraine / Russland",
        frozenset(
            {
                "ukraine", "ukrain", "kyiv", "kiew", "selenskyj", "zelensky", "zelenskyy", "putin",
                "russland", "russia", "russian", "russisch", "kreml", "kremlin", "donbas", "donbass",
                "krim", "crimea", "novorossiya", "taurus", "nato", "moskau", "moscow", "bachmut",
                "kharkiv", "charkiw", "ukrainewarvideoreport",
            }
        ),
    ),
    (
        "Nahost / Israel-Gaza",
        frozenset(
            {
                "israel", "gaza", "palestine", "palästina", "hamas", "idf", "netanjahu", "netanyahu",
                "hisbollah", "hezbollah", "libanon", "lebanon", "rafah", "telaviv", "jerusalem",
                "nahost", "westbank", "westjordanland", "israelpalestine", "i24news", "freepalestine",
                "istandwithisrael", "zionis", "siedler",
            }
        ),
    ),
    (
        "Iran",
        frozenset(
            {
                "iran", "teheran", "tehran", "khamenei", "chamenei", "mullah", "irgc", "revolutionsgarde",
                "presstv", "persisch", "persian", "hormus", "hormuz", "atomabkommen", "natanz",
            }
        ),
    ),
    (
        "Taiwan / China",
        frozenset(
            {
                "taiwan", "taipeh", "taipei", "china", "chines", "peking", "beijing", "xi", "jinping",
                "ccp", "kpch", "cgtn", "taiwanplus", "südchinesisch", "indopazifik", "tsmc",
            }
        ),
    ),
    (
        "Krypto / Finanzen",
        frozenset(
            {
                "crypto", "krypto", "bitcoin", "btc", "eth", "ethereum", "usdt", "solana", "airdrop",
                "wallet", "trading", "forex", "whatsapp", "telegram", "payout", "nft", "token",
            }
        ),
    ),
    (
        "Innenpolitik & Medien",
        frozenset(
            {
                "bundestag", "bundesregierung", "afd", "cdu", "spd", "grüne", "fdp", "bsw", "linke",
                "merz", "scholz", "habeck", "weidel", "ampel", "migration", "energie", "steuern",
                "öffentlich-rechtlich", "gez", "tagesschau", "zdfheute", "nius", "spiegel",
            }
        ),
    ),
)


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

    for lang_code, script_re, min_hits in _SCRIPT_RANGES:
        if len(script_re.findall(cleaned)) >= min_hits:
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
    """Classify a context/cluster/campaign into a geopolitical or thematic focus area."""
    parts = [str(context_label or ""), " ".join(str(h) for h in hashtags), " ".join(str(t) for t in texts[:30])]
    blob = " ".join(parts).lower()
    if not blob.strip():
        return "Sonstiges"

    best_topic = "Sonstiges"
    best_score = 0
    for topic, markers in _CONFLICT_TOPIC_RULES:
        score = sum(blob.count(marker) for marker in markers if marker in blob)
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
