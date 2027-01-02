"""Deterministic, zero-dependency content, framing & rhetoric analyzer (Layer 1 of Hybrid OSINT).

Evaluates textual framing, emotional tone, and rhetorical influence tactics across YouTube, X,
and Reddit posts, comparing suspicious accounts (score >= 40) against organic baseline accounts
(< 40). Produces strictly PII-free German editorial briefings that work offline without an LLM
and serve as the mathematically verified foundation for the optional Layer 2 LLM synthesizer.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from core.constants import RISK_WARNING_THRESHOLD, SUSPICIOUS_TLDS, URL_SHORTENERS
from core.intelligence.topic_briefs import (
    compute_topic_argument_profile,
    extract_post_metadata_blob,
    get_topic_brief,
)
from core.text import strip_trailing_video_id
from core.text_signals import (
    _TOKEN_RE,
    _TOPIC_STOPWORDS,
    extract_topic_keywords,
    normalize_conflict_topic,
    normalize_text_fingerprint,
)

FRAMING_META: tuple[tuple[str, str, str], ...] = (
    ("escalation_fear", "Eskalation & Bedrohung", "#EF4444"),
    ("delegitimization", "Medien- & Institutionskritik", "#F59E0B"),
    ("outrage_polarization", "Empörung & Polarisierung", "#FB923C"),
    ("financial_lure", "Finanz- & Krypto-Köder", "#A78BFA"),
    ("mobilization_cta", "Appell & Mobilisierung", "#38BDF8"),
    ("neutral_analytical", "Sachlich / Diskursiv", "#14B8A6"),
)

_FRAMING_LABELS: dict[str, str] = {k: lbl for k, lbl, _ in FRAMING_META}

_FRAMING_SPECS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "escalation_fear": (
        (
            "krieg", "atom", "gefahr", "bombe", "angriff", "invasion", "ww3", "threat",
            "collapse", "destroy", "attack", "danger", "doomsday", "world war", "nuclear war",
            "total war", "all-out war", "at war", "go to war", "war crime", "war zone",
            "warzone", "warfare", "wartime", "война",
        ),
        (
            "kriegs", "weltkrieg", "atomkrieg", "bürgerkrieg", "eskalat", "nuklear", "bedroh",
            "kollaps", "untergang", "vernicht", "zerstör", "katastroph", "escalat", "nuclear",
            "ядерн", "угроз",
        ),
    ),
    "delegitimization": (
        (
            "gez", "lüge", "lügen", "lügner", "lügenpresse", "lies", "lying",
            "fake news", "fakenews", "state media", "deep state", "disinfo",
        ),
        (
            "propagand", "marionett", "regime", "zensur", "mainstream", "korrupt", "betrug",
            "staatsmedien", "manipulation", "systemmedien", "indoktrin", "puppet", "corrupt",
            "censorship", "brainwash", "пропаганд",
        ),
    ),
    "outrage_polarization": (
        (
            "nazi", "idiot", "clown", "skandal", "schande", "wahnsinn", "verrat", "verräter",
            "traitor", "disgrace", "outrage", "shame", "insane", "pathetic", "disgusting", "позор",
        ),
        (
            "skandal", "verrat", "verräter", "verbrecher", "ekelhaft", "unfassbar",
            "lächerlich", "absurd", "faschist", "diktator", "criminal", "fascist", "dictator",
            "предател",
        ),
    ),
    "financial_lure": (
        (
            "airdrop", "wallet", "rendite", "profit", "whatsapp", "telegram", "giveaway",
            "bonus", "payout", "crypto", "krypto", "bitcoin", "usdt", "forex", "guaranteed",
            "dm me", "claim now", "free money", "passives einkommen", "trading", "signal group",
            "cashback",
        ),
        ("gewinnspiel", "gewinngarant", "sofortgewinn", "krypto-invest", "investment", "verdienen"),
    ),
    "mobilization_cta": (
        (
            "aufwachen", "wacht auf", "teilt das", "bitte teilen", "jetzt teilen",
            "endlich handeln", "widerstand", "stoppt", "raus aus", "weg mit", "macht mit",
            "wake up", "share this", "spread the word", "stand with", "rise up", "act now",
            "join us", "must see",
        ),
        ("boykott", "unterschreib", "boycott"),
    ),
}


def _compile_framing_pattern(exact_words: Sequence[str], prefix_stems: Sequence[str]) -> re.Pattern[str]:
    parts: list[str] = []
    if exact_words:
        exact_alt = "|".join(re.escape(w) for w in sorted(exact_words, key=len, reverse=True))
        parts.append(rf"(?<!\w)(?:{exact_alt})(?!\w)")
    if prefix_stems:
        prefix_alt = "|".join(re.escape(s) for s in sorted(prefix_stems, key=len, reverse=True))
        parts.append(rf"(?<!\w)(?:{prefix_alt})")
    return re.compile("|".join(parts), re.IGNORECASE | re.UNICODE)


_FRAMING_PATTERNS: dict[str, re.Pattern[str]] = {
    key: _compile_framing_pattern(exact, prefixes)
    for key, (exact, prefixes) in _FRAMING_SPECS.items()
}
_EN_WAR_WORD_RE = re.compile(r"(?<!\w)war(?!\w)", re.IGNORECASE)
_DE_CONTEXT_HINT_RE = re.compile(
    r"[äöüß]|(?<!\w)(?:ich|nicht|der|die|das|und|ein|eine|ist|sind|wir|aber|auch|mit|für|auf|von|zu|sich|gestern|heute|schon|noch|doch|weil|dass)(?!\w)",
    re.IGNORECASE,
)
_EN_STOP_CTA_RE = re.compile(r"(?<!\w)stop(?:\s+(?:this|the|now|it|funding|war|sending)|!)", re.IGNORECASE)
_URL_LURE_CUE_RE = re.compile(
    r"(?<!\w)(?:dm\s+me|t\.me|wa\.me|whatsapp|telegram|bonus|airdrop|claim\s+now|wallet)(?!\w)",
    re.IGNORECASE,
)
_REDIRECT_LURE_HOSTS: frozenset[str] = URL_SHORTENERS | {"t.me", "wa.me"}

RHETORIC_LABELS: dict[str, str] = {
    "copy_paste_talking_points": "Wortgleiche Copy-Paste-Talking-Points",
    "caps_exclamation_emphasis": "ALL-CAPS & Ausrufezeichen-Eskalation",
    "rhetorical_insinuation": "Whataboutism & Suggestivfragen",
    "link_or_cta_injection": "Externe Links / Kontakt-CTAs",
    "topic_hijacking": "Zielübergreifendes Themen-Hijacking",
}

_INSINUATION_PATTERNS: tuple[str, ...] = (
    "warum spricht niemand",
    "warum berichtet niemand",
    "und was ist mit",
    "wer profitiert",
    "zufall?",
    "kein zufall",
    "wacht endlich auf",
    "what about",
    "why does nobody",
    "why isn't anyone",
    "coincidence?",
    "follow the money",
)

_HANDLE_PII_RE = re.compile(r"(?:^|(?<=\s))(?:@|u/)[A-Za-z0-9_.-]{2,40}", re.IGNORECASE)
_URL_PII_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_EMAIL_PII_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_PII_RE = re.compile(r"(?:\+?\d[\d\s\-()/]{7,}\d)")
_PII_PLACEHOLDER_RE = re.compile(r"\[(?:account|link|email|nummer)\]", re.IGNORECASE)
_CAPS_WORD_RE = re.compile(r"\b[A-ZÄÖÜ]{4,}\b")
_WS_RE = re.compile(r"\s+")


def _has_suspicious_lure_url(urls: Sequence[str]) -> bool:
    """Return True if any URL uses a suspicious TLD, URL shortener, or direct messaging redirect."""
    from core.intelligence.goals import extract_url_host

    for raw_url in urls:
        host = extract_url_host(str(raw_url or ""))
        if not host:
            continue
        if host in _REDIRECT_LURE_HOSTS or any(host.endswith(tld) for tld in SUSPICIOUS_TLDS):
            return True
    return False


def anonymize_text_for_llm(text: str, *, max_chars: int = 240) -> str:
    """Strip handles, URLs, emails, and phone numbers before optional LLM batch synthesis."""
    cleaned = _HANDLE_PII_RE.sub("[account]", str(text or ""))
    cleaned = _URL_PII_RE.sub("[link]", cleaned)
    cleaned = _EMAIL_PII_RE.sub("[email]", cleaned)
    cleaned = _PHONE_PII_RE.sub("[nummer]", cleaned)
    cleaned = _WS_RE.sub(" ", cleaned).strip()
    if len(cleaned) <= max_chars:
        return cleaned
    return cleaned[: max_chars - 1].rsplit(" ", 1)[0].rstrip(" ,;:-") + "…"


def classify_post_framing(text: str, *, hashtags: Sequence[str] = (), urls: Sequence[str] = ()) -> list[str]:
    """Classify a single post into one or more framing/tone categories (zero dependencies)."""
    text_no_urls = _URL_PII_RE.sub(" ", str(text or ""))
    blob = " ".join([text_no_urls, " ".join(str(t) for t in hashtags)]).lower()
    if not blob.strip():
        return ["financial_lure"] if (urls and _has_suspicious_lure_url(urls)) else ["neutral_analytical"]

    matched: list[str] = [
        key for key, pattern in _FRAMING_PATTERNS.items() if pattern.search(blob)
    ]
    if (
        "escalation_fear" not in matched
        and _EN_WAR_WORD_RE.search(blob)
        and not _DE_CONTEXT_HINT_RE.search(blob)
    ):
        matched.append("escalation_fear")
    if "mobilization_cta" not in matched and _EN_STOP_CTA_RE.search(blob):
        matched.append("mobilization_cta")
    if urls and "financial_lure" not in matched and (
        _has_suspicious_lure_url(urls) or _URL_LURE_CUE_RE.search(blob)
    ):
        matched.append("financial_lure")
    return matched or ["neutral_analytical"]


def _detect_post_rhetoric(post: Mapping[str, Any]) -> list[str]:
    """Extract lightweight rhetorical signals from a single post."""
    text = str(post.get("text") or "")
    low = text.lower()
    signals: list[str] = []

    if text:
        caps_hits = len(_CAPS_WORD_RE.findall(text))
        if caps_hits >= 2 or "!!!" in text or "???" in text:
            signals.append("caps_exclamation_emphasis")
        if any(pat in low for pat in _INSINUATION_PATTERNS):
            signals.append("rhetorical_insinuation")

    urls = list(post.get("urls") or ())
    if urls or any(tok in low for tok in ("t.me/", "wa.me/", "whatsapp", "telegram", "dm me")):
        signals.append("link_or_cta_injection")
    return signals


def _compute_framing_profile(
    susp_posts: Sequence[Mapping[str, Any]],
    base_posts: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Compute suspicious vs. baseline framing percentages and percentage-point lift."""
    susp_counts: Counter[str] = Counter()
    base_counts: Counter[str] = Counter()

    for post in susp_posts:
        for cat in classify_post_framing(
            str(post.get("text") or ""),
            hashtags=post.get("hashtags") or (),
            urls=post.get("urls") or (),
        ):
            susp_counts[cat] += 1

    for post in base_posts:
        for cat in classify_post_framing(
            str(post.get("text") or ""),
            hashtags=post.get("hashtags") or (),
            urls=post.get("urls") or (),
        ):
            base_counts[cat] += 1

    susp_tot = len(susp_posts)
    base_tot = len(base_posts)
    rows: list[dict[str, Any]] = []
    for key, label, color in FRAMING_META:
        s_cnt = susp_counts.get(key, 0)
        b_cnt = base_counts.get(key, 0)
        s_pct = round((s_cnt / susp_tot) * 100.0, 1) if susp_tot > 0 else 0.0
        b_pct = round((b_cnt / base_tot) * 100.0, 1) if base_tot > 0 else 0.0
        rows.append(
            {
                "key": key,
                "label": label,
                "color": color,
                "suspicious_pct": s_pct,
                "baseline_pct": b_pct,
                "delta_pp": round(s_pct - b_pct, 1),
                "suspicious_count": s_cnt,
                "baseline_count": b_cnt,
            }
        )
    return rows


def _compute_rhetoric_signals(susp_posts: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Aggregate rhetorical tactics observed across suspicious posts."""
    if not susp_posts:
        return []
    counts: Counter[str] = Counter()
    fp_accounts: dict[str, set[str]] = defaultdict(set)
    acc_contexts: dict[str, set[str]] = defaultdict(set)

    for post in susp_posts:
        for sig in _detect_post_rhetoric(post):
            counts[sig] += 1
        aid = str(post.get("account_id") or "")
        ctx = str(post.get("target_context") or "")
        if aid and ctx:
            acc_contexts[aid].add(ctx)
        text = str(post.get("text") or "")
        if len(text.strip()) >= 28:
            fp = normalize_text_fingerprint(text)
            if fp and aid:
                fp_accounts[fp].add(aid)

    dup_groups = sum(1 for accs in fp_accounts.values() if len(accs) >= 2)
    if dup_groups > 0:
        counts["copy_paste_talking_points"] = dup_groups

    multi_ctx_accs = sum(1 for ctxs in acc_contexts.values() if len(ctxs) >= 2)
    if multi_ctx_accs >= 2:
        counts["topic_hijacking"] = multi_ctx_accs

    total = max(1, len(susp_posts))
    return [
        {
            "key": key,
            "label": RHETORIC_LABELS[key],
            "count": int(cnt),
            "share_pct": round(min(100.0, (cnt / total) * 100.0), 1),
        }
        for key, cnt in counts.most_common(5)
        if cnt > 0 and key in RHETORIC_LABELS
    ]


def _select_dominant_framing(framing_profile: Sequence[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    """Return the most salient non-neutral framing among suspicious posts (preferring positive lift)."""
    non_neutral = [r for r in framing_profile if r["key"] != "neutral_analytical" and int(r["suspicious_count"]) > 0]
    if not non_neutral:
        return next((r for r in framing_profile if int(r["suspicious_count"]) > 0), None)
    return max(non_neutral, key=lambda r: (float(r["delta_pp"]) > 0, float(r["suspicious_pct"]), float(r["delta_pp"])))


def _confidence_label(susp_posts_cnt: int, text_posts_cnt: int) -> str:
    """Assign transparent German confidence tier based on text sample size."""
    if susp_posts_cnt >= 20 and text_posts_cnt >= 20:
        return "Hoch"
    if susp_posts_cnt >= 5 and text_posts_cnt >= 5:
        return "Mittel"
    return "Gering"


_PROSE_SKIP_TOKENS: frozenset[str] = frozenset(
    {"warum", "wieso", "weshalb", "woher", "wohin", "wann", "sollte", "würde", "müssen", "können", "about", "there"}
)


def _format_kw_phrase(keywords: Sequence[str], *, limit: int = 3) -> str:
    """Format extracted keywords cleanly for German prose."""
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in keywords:
        tok = str(raw).strip().lstrip("#")
        low = tok.lower()
        if not tok or low in seen or low in _PROSE_SKIP_TOKENS:
            continue
        seen.add(low)
        if tok.isupper() and len(tok) > 4:
            cleaned.append(tok.capitalize())
        else:
            cleaned.append(tok if any(c.isupper() for c in tok) else tok.capitalize())
        if len(cleaned) >= limit:
            break
    if not cleaned:
        return ""
    if len(cleaned) == 1:
        return cleaned[0]
    return ", ".join(cleaned[:-1]) + f" & {cleaned[-1]}"


def _build_deterministic_narrative_titles(
    narratives: Sequence[Mapping[str, Any]],
    dominant_framing: Mapping[str, Any] | None,
) -> dict[str, str]:
    """Generate clean, readable German titles for raw keyword narrative clusters."""
    framing_prefix = {
        "escalation_fear": "Eskalations-Fokus",
        "delegitimization": "Medien-/Institutionskritik",
        "outrage_polarization": "Polarisierende Zuspitzung",
        "financial_lure": "Finanz-/Krypto-Köder",
        "mobilization_cta": "Mobilisierungs-Appell",
        "neutral_analytical": "Themen-Cluster",
    }
    dom_key = str((dominant_framing or {}).get("key") or "neutral_analytical")
    prefix = framing_prefix.get(dom_key, "Themen-Cluster")

    titles: dict[str, str] = {}
    for item in narratives[:8]:
        raw_lbl = str(item.get("label") or "").strip()
        if not raw_lbl or raw_lbl in titles:
            continue
        parts = [p.strip() for p in raw_lbl.split("·") if p.strip()]
        kw_phrase = _format_kw_phrase(parts, limit=3)
        topic = str(item.get("conflict_topic") or "").strip()
        if kw_phrase:
            titles[raw_lbl] = f"{prefix}: {kw_phrase}"
        elif topic and topic != "Sonstiges":
            titles[raw_lbl] = f"{prefix} im Feld {topic}"
    return titles


def _extract_clean_tokens(blob: str, skip_words: set[str]) -> list[str]:
    """Extract normalized, PII-free content tokens from an anonymized text or metadata blob."""
    cleaned = anonymize_text_for_llm(blob, max_chars=600)
    cleaned = _PII_PLACEHOLDER_RE.sub(" ", cleaned)
    tokens: list[str] = []
    for tok in _TOKEN_RE.findall(cleaned):
        low = tok.lower().strip("-")
        if len(low) < 4 or low.isdigit() or low in _TOPIC_STOPWORDS or low in skip_words:
            continue
        tokens.append(tok.strip("-"))
    return tokens


def _count_doc_terms(
    blobs: Sequence[str],
    skip_words: set[str],
) -> tuple[Counter[str], dict[str, Counter[str]]]:
    """Count document frequency and best surface form for normalized tokens across blobs."""
    doc_counts: Counter[str] = Counter()
    surface: dict[str, Counter[str]] = defaultdict(Counter)
    for blob, freq in Counter(blobs).items():
        seen_in_doc: set[str] = set()
        for tok in _extract_clean_tokens(blob, skip_words):
            low = tok.lower()
            surface[low][tok] += freq
            if low not in seen_in_doc:
                seen_in_doc.add(low)
                doc_counts[low] += freq
    return doc_counts, surface


def _compute_distinctive_terms(
    susp_blobs: Sequence[str],
    base_blobs: Sequence[str],
    scope_label: str,
    *,
    limit: int = 6,
) -> list[dict[str, Any]]:
    """Find terms over-represented among suspicious posts compared to the organic baseline."""
    if not susp_blobs:
        return []
    scope_skip = {tok.lower() for tok in _TOKEN_RE.findall(scope_label)} | _PROSE_SKIP_TOKENS
    susp_doc_counts, surface = _count_doc_terms(susp_blobs, scope_skip)
    base_doc_counts, _ = _count_doc_terms(base_blobs, scope_skip)

    min_hits = 2 if len(susp_blobs) >= 4 else 1
    n_susp = max(1, len(susp_blobs))
    n_base = max(1, len(base_blobs))
    scored: list[tuple[float, int, str]] = []
    for low, s_cnt in susp_doc_counts.items():
        if s_cnt < min_hits:
            continue
        b_cnt = base_doc_counts.get(low, 0)
        s_rate = (s_cnt + 0.5) / (n_susp + 2.0)
        b_rate = (b_cnt + 0.5) / (n_base + 2.0)
        lift = round(s_rate / b_rate, 1) if base_blobs else 1.0
        if base_blobs and lift < 1.2:
            continue
        best_surface = surface[low].most_common(1)[0][0]
        scored.append((lift, s_cnt, best_surface))

    scored.sort(key=lambda item: (-item[0], -item[1], item[2].lower()))
    return [
        {"term": term, "suspicious_count": cnt, "lift": lift}
        for lift, cnt, term in scored[:limit]
    ]


def _extract_key_phrases(susp_texts: Sequence[str], *, limit: int = 5) -> list[dict[str, Any]]:
    """Extract PII-free recurring 2-word content phrases from suspicious texts."""
    if not susp_texts:
        return []
    phrase_counts: Counter[str] = Counter()
    phrase_surface: dict[str, Counter[str]] = defaultdict(Counter)

    for raw in susp_texts[:160]:
        tokens = _extract_clean_tokens(raw, set(_PROSE_SKIP_TOKENS))
        seen_doc: set[str] = set()
        for idx in range(len(tokens) - 1):
            a, b = tokens[idx], tokens[idx + 1]
            if a.lower() == b.lower():
                continue
            key = f"{a.lower()} {b.lower()}"
            phrase_surface[key][f"{a} {b}"] += 1
            if key not in seen_doc:
                seen_doc.add(key)
                phrase_counts[key] += 1

    min_hits = 2 if len(susp_texts) >= 4 else 1
    out: list[dict[str, Any]] = []
    for key, cnt in phrase_counts.most_common(limit * 2):
        if cnt < min_hits:
            break
        out.append({"phrase": phrase_surface[key].most_common(1)[0][0], "count": cnt})
        if len(out) >= limit:
            break
    return out


def _resolve_public_context_title(post: Mapping[str, Any]) -> str:
    """Resolve a readable public news video title, Reddit thread title, or hashtag (zero PII)."""
    meta = post.get("raw_metadata")
    if isinstance(meta, Mapping):
        for key in ("video_title", "post_title"):
            val = str(meta.get(key) or "").strip()
            if val:
                return strip_trailing_video_id(val)[:88]
        sub = str(meta.get("subreddit") or "").strip()
        if sub:
            return sub if sub.startswith("r/") else f"r/{sub}"
    ctx = str(post.get("target_context") or "").strip()
    if ctx.startswith("hashtag:"):
        tag = ctx.split(":", 1)[1].strip()
        return tag if tag.startswith("#") else f"#{tag}"
    if ctx.startswith("subreddit:"):
        sub = ctx.split(":", 1)[1].strip()
        return sub if sub.startswith("r/") else f"r/{sub}"
    return ""


def _compute_discussed_contexts(
    posts: Sequence[Mapping[str, Any]],
    accounts_by_id: Mapping[str, Mapping[str, Any]],
    *,
    suspicious_cutoff: float = RISK_WARNING_THRESHOLD,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Aggregate the top public news videos / Reddit threads driving activity inside this scope."""
    ctx_stats: dict[str, dict[str, Any]] = {}
    title_by_ctx: dict[str, str] = {}
    for post in posts:
        ctx = str(post.get("target_context") or "").strip()
        is_subreddit_ctx = ctx.startswith("subreddit:")
        if ctx and not is_subreddit_ctx and ctx in title_by_ctx:
            title = title_by_ctx[ctx]
        else:
            title = _resolve_public_context_title(post)
            if ctx and not is_subreddit_ctx:
                title_by_ctx[ctx] = title
        if not title:
            continue
        plat = str(post.get("platform") or "").lower()
        meta = post.get("raw_metadata")
        if isinstance(meta, Mapping) and meta.get("post_id"):
            group_key = f"{plat}:post:{meta['post_id']}"
        elif isinstance(meta, Mapping) and meta.get("video_id"):
            group_key = f"{plat}:video:{meta['video_id']}"
        elif ctx and not is_subreddit_ctx:
            group_key = f"{plat}:{ctx}"
        else:
            group_key = f"{plat}:{ctx}:{title}"

        aid = str(post.get("account_id") or "")
        score = float((accounts_by_id.get(aid) or {}).get("bot_score") or 0.0)
        entry = ctx_stats.setdefault(
            group_key,
            {"title": title, "platform": plat, "total_posts": 0, "susp_posts": 0, "susp_accs": set()},
        )
        entry["total_posts"] += 1
        if score >= suspicious_cutoff:
            entry["susp_posts"] += 1
            if aid:
                entry["susp_accs"].add(aid)

    ranked = sorted(
        ctx_stats.values(),
        key=lambda e: (-int(e["susp_posts"]), -len(e["susp_accs"]), -int(e["total_posts"]), e["title"]),
    )
    return [
        {
            "title": e["title"],
            "platform": e["platform"],
            "total_posts": int(e["total_posts"]),
            "suspicious_posts": int(e["susp_posts"]),
            "suspicious_accounts": len(e["susp_accs"]),
            "suspicious_share_pct": round(int(e["susp_posts"]) / max(1, int(e["total_posts"])) * 100.0, 1),
        }
        for e in ranked[:limit]
    ]


def _select_dominant_argument(argument_profile: Sequence[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    """Return the strongest substantive argumentation axis observed among suspicious posts."""
    active = [a for a in argument_profile if int(a.get("suspicious_count") or 0) > 0]
    if not active:
        return next((a for a in argument_profile if int(a.get("baseline_count") or 0) > 0), None)
    return max(active, key=lambda a: (float(a["delta_pp"]) > 0, float(a["suspicious_pct"]), int(a["suspicious_count"])))


def _build_briefing_sentences(
    *,
    susp_count: int,
    base_count: int,
    dom_arg: Mapping[str, Any] | None,
    dom_frame: Mapping[str, Any] | None,
    discussed_contexts: Sequence[Mapping[str, Any]],
    kw_phrase: str,
    rhetoric_signals: Sequence[Mapping[str, Any]],
    campaigns_count: int,
    is_metadata_fallback: bool,
) -> list[str]:
    """Assemble 2–4 plain-German editorial summary sentences from substantive signals."""
    sentences: list[str] = []
    if dom_arg is not None and int(dom_arg.get("suspicious_count") or 0) > 0:
        s_pct, b_pct, delta = float(dom_arg["suspicious_pct"]), float(dom_arg["baseline_pct"]), float(dom_arg["delta_pp"])
        source_lbl = "Beitrags- und Themenkontexten" if is_metadata_fallback else "Beiträgen"
        if base_count >= 3 and abs(delta) >= 4.0:
            dir_word = "häufiger" if delta > 0 else "seltener"
            sentences.append(
                f"Inhaltschwerpunkt der {susp_count} auffälligen {source_lbl} ist «{dom_arg['label']}» "
                f"({s_pct:.0f} % — {abs(delta):.1f} Prozentpunkte {dir_word} als in der organischen Debatte mit {b_pct:.0f} %)."
            )
        else:
            sentences.append(
                f"Die {susp_count} auffälligen {source_lbl} konzentrieren sich inhaltlich vor allem auf «{dom_arg['label']}» ({s_pct:.0f} %)."
            )
    elif dom_frame is not None:
        sentences.append(
            f"In {susp_count} Beiträgen auffälliger Accounts dominiert stilistisch «{dom_frame['label']}» ({float(dom_frame['suspicious_pct']):.0f} %)."
        )

    if discussed_contexts and int(discussed_contexts[0].get("suspicious_posts") or 0) > 0:
        top_c = discussed_contexts[0]
        sentences.append(
            f"Stärkster Einzel-Auslöser ist «{top_c['title']}» ({top_c['suspicious_posts']} auffällige von {top_c['total_posts']} Posts)."
        )
    if kw_phrase:
        sentences.append(f"Überproportional genutzte Begriffs-Trigger sind {kw_phrase}.")
    if rhetoric_signals:
        sentences.append(f"Rhetorisch fällt besonders «{rhetoric_signals[0]['label']}» auf.")
    elif campaigns_count > 0:
        sentences.append(f"Die Aktivität tritt im Umfeld von {campaigns_count} erkannten koordinierten Kampagne(n) auf.")
    return sentences


def _build_briefing_theses(
    *,
    dom_arg: Mapping[str, Any] | None,
    dom_frame: Mapping[str, Any] | None,
    distinctive_terms: Sequence[Mapping[str, Any]],
    discussed_contexts: Sequence[Mapping[str, Any]],
    kw_phrase: str,
    rhetoric_signals: Sequence[Mapping[str, Any]],
) -> list[str]:
    """Assemble up to 4 substantive bullet theses for the editorial content card."""
    theses: list[str] = []
    if dom_arg is not None and int(dom_arg.get("suspicious_count") or 0) > 0:
        theses.append(
            f"Dominante Argumentationslinie: {dom_arg['label']} ({dom_arg['suspicious_pct']:.0f} % auffällig vs. {dom_arg['baseline_pct']:.0f} % Baseline) — {dom_arg['description']}"
        )
    if dom_frame is not None and dom_frame["key"] != "neutral_analytical":
        theses.append(
            f"Tonalität & Framing: {dom_frame['label']} ({dom_frame['suspicious_pct']:.0f} % vs. {dom_frame['baseline_pct']:.0f} % Baseline)."
        )
    if distinctive_terms:
        term_str = ", ".join(f"{t['term']} ({t['lift']}×)" for t in distinctive_terms[:4])
        theses.append(f"Spezifische Begriffs-Trigger auffälliger Accounts: {term_str}.")
    elif kw_phrase:
        theses.append(f"Wiederkehrende Begriffs-Anker: {kw_phrase}.")
    if discussed_contexts and int(discussed_contexts[0].get("suspicious_posts") or 0) > 0:
        top_c = discussed_contexts[0]
        theses.append(
            f"Meistbetroffener Auslöser: «{top_c['title']}» ({top_c['suspicious_share_pct']:.1f} % auffällige Posts)."
        )
    elif rhetoric_signals:
        theses.append(f"Rhetorik-Signal: {rhetoric_signals[0]['label']} ({rhetoric_signals[0]['count']}× beobachtet).")
    return theses[:4]


def _compose_deterministic_briefing(
    *,
    scope_label: str,
    susp_count: int,
    base_count: int,
    framing_profile: Sequence[Mapping[str, Any]],
    argument_profile: Sequence[Mapping[str, Any]],
    rhetoric_signals: Sequence[Mapping[str, Any]],
    distinctive_terms: Sequence[Mapping[str, Any]],
    discussed_contexts: Sequence[Mapping[str, Any]],
    top_keywords: Sequence[str],
    campaigns_count: int,
    is_metadata_fallback: bool = False,
) -> tuple[str, str, list[str]]:
    """Compose a substantive, journalistic, PII-free German headline, summary, and key theses."""
    dom_arg = _select_dominant_argument(argument_profile)
    dom_frame = _select_dominant_framing(framing_profile)
    lift_words = [str(t["term"]) for t in distinctive_terms[:3]]
    kw_phrase = _format_kw_phrase(lift_words or top_keywords, limit=3)

    if susp_count == 0:
        top_ctx = str(discussed_contexts[0]["title"]) if discussed_contexts else ""
        headline = (
            f"{scope_label}: {dom_arg['label']}" if dom_arg else f"{scope_label}: Aktuelle Themenlage (ohne Auffälligkeiten)"
        )[:96]
        parts = [
            f"Im Bereich {scope_label} zeigen sich aktuell keine auffälligen Accounts (Score >= {int(RISK_WARNING_THRESHOLD)})."
        ]
        if top_ctx:
            parts.append(f"Die normale Diskussion ({base_count} Beiträge) konzentriert sich u. a. auf «{top_ctx}».")
        elif base_count > 0:
            parts.append(f"Die organische Vergleichsbasis umfasst {base_count} Beiträge.")
        return headline, " ".join(parts), []

    dom_lbl = str(dom_arg["label"]) if dom_arg else (str(dom_frame["label"]) if dom_frame else "Schwerpunkt-Debatte")
    headline = (
        f"{scope_label}: {dom_lbl} ({kw_phrase})"
        if kw_phrase and len(f"{scope_label}: {dom_lbl} ({kw_phrase})") <= 96
        else f"{scope_label}: {dom_lbl}"
    )[:96]
    sentences = _build_briefing_sentences(
        susp_count=susp_count,
        base_count=base_count,
        dom_arg=dom_arg,
        dom_frame=dom_frame,
        discussed_contexts=discussed_contexts,
        kw_phrase=kw_phrase,
        rhetoric_signals=rhetoric_signals,
        campaigns_count=campaigns_count,
        is_metadata_fallback=is_metadata_fallback,
    )
    theses = _build_briefing_theses(
        dom_arg=dom_arg,
        dom_frame=dom_frame,
        distinctive_terms=distinctive_terms,
        discussed_contexts=discussed_contexts,
        kw_phrase=kw_phrase,
        rhetoric_signals=rhetoric_signals,
    )
    return headline, " ".join(sentences), theses


def _partition_scope_posts(
    posts: Sequence[Mapping[str, Any]],
    accounts_by_id: Mapping[str, Mapping[str, Any]],
    suspicious_cutoff: float,
) -> tuple[list[Mapping[str, Any]], list[Mapping[str, Any]], list[str], list[str], bool]:
    """Partition posts into suspicious vs. baseline, falling back to public metadata if texts are omitted."""
    text_posts = [p for p in posts if str(p.get("text") or "").strip()]
    is_meta_fallback = not text_posts
    source_posts = text_posts if text_posts else list(posts)

    susp_posts: list[Mapping[str, Any]] = []
    base_posts: list[Mapping[str, Any]] = []
    susp_blobs: list[str] = []
    base_blobs: list[str] = []

    for post in source_posts:
        blob = extract_post_metadata_blob(post) if is_meta_fallback else str(post.get("text") or "")
        if is_meta_fallback and not blob.strip():
            continue
        aid = str(post.get("account_id") or "")
        score = float((accounts_by_id.get(aid) or {}).get("bot_score") or 0.0)
        if score >= suspicious_cutoff:
            susp_posts.append(post)
            susp_blobs.append(blob)
        else:
            base_posts.append(post)
            base_blobs.append(blob)
    return susp_posts, base_posts, susp_blobs, base_blobs, is_meta_fallback


def _extract_scope_keywords(
    susp_blobs: Sequence[str],
    posts: Sequence[Mapping[str, Any]],
) -> list[str]:
    """Extract top keywords from suspicious blobs, falling back to stored NLP cluster keywords."""
    top_keywords = extract_topic_keywords(susp_blobs, top_n=5) if susp_blobs else []
    if top_keywords:
        return top_keywords
    kw_counter: Counter[str] = Counter()
    for post in posts:
        nlp = post.get("nlp_metrics") or {}
        if isinstance(nlp, Mapping):
            for kw in nlp.get("narrative_keywords") or nlp.get("cluster_keywords") or ():
                if str(kw).strip():
                    kw_counter[str(kw).strip()] += 1
    return [kw for kw, _ in kw_counter.most_common(5)]


def build_deterministic_content_insight(
    *,
    scope_type: str,
    scope_key: str,
    scope_label: str,
    posts: Sequence[Mapping[str, Any]],
    accounts_by_id: Mapping[str, Mapping[str, Any]],
    campaigns_count: int = 0,
    narratives: Sequence[Mapping[str, Any]] = (),
    suspicious_cutoff: float = RISK_WARNING_THRESHOLD,
) -> dict[str, Any]:
    """Compute a complete, PII-free substantive content, argumentation & framing insight."""
    susp_posts, base_posts, susp_blobs, base_blobs, is_meta_fallback = _partition_scope_posts(
        posts, accounts_by_id, suspicious_cutoff
    )
    topic_name = scope_key if scope_type == "topic" else scope_label
    topic_brief = get_topic_brief(topic_name) if scope_type == "topic" else None
    argument_profile = compute_topic_argument_profile(topic_name, susp_blobs, base_blobs)
    distinctive_terms = _compute_distinctive_terms(susp_blobs, base_blobs, scope_label)
    discussed_contexts = _compute_discussed_contexts(posts, accounts_by_id, suspicious_cutoff=suspicious_cutoff)
    key_phrases = [] if is_meta_fallback else _extract_key_phrases(susp_blobs)

    framing_profile = [] if is_meta_fallback else _compute_framing_profile(susp_posts, base_posts)
    rhetoric_signals = [] if is_meta_fallback else _compute_rhetoric_signals(susp_posts)
    top_keywords = _extract_scope_keywords(susp_blobs, posts)

    headline, summary, key_theses = _compose_deterministic_briefing(
        scope_label=scope_label,
        susp_count=len(susp_posts),
        base_count=len(base_posts),
        framing_profile=framing_profile,
        argument_profile=argument_profile,
        rhetoric_signals=rhetoric_signals,
        distinctive_terms=distinctive_terms,
        discussed_contexts=discussed_contexts,
        top_keywords=top_keywords,
        campaigns_count=campaigns_count,
        is_metadata_fallback=is_meta_fallback,
    )
    dom = _select_dominant_framing(framing_profile)
    narrative_titles = _build_deterministic_narrative_titles(narratives, dom)
    sample_cnt = len(susp_posts) + len(base_posts)

    return {
        "scope_type": scope_type,
        "scope_key": scope_key,
        "headline": headline,
        "summary": summary,
        "key_theses": key_theses,
        "topic_brief": topic_brief,
        "argument_profile": argument_profile,
        "distinctive_terms": distinctive_terms,
        "discussed_contexts": discussed_contexts,
        "key_phrases": key_phrases,
        "framing_profile": framing_profile,
        "rhetoric_signals": rhetoric_signals,
        "narrative_titles": narrative_titles,
        "sample_posts": sample_cnt,
        "suspicious_posts": len(susp_posts),
        "baseline_posts": len(base_posts),
        "confidence": _confidence_label(len(susp_posts), sample_cnt),
        "mode": "metadata_live" if is_meta_fallback else "deterministic",
        "model_name": None,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def enrich_insight_with_live_context(
    insight: Mapping[str, Any],
    *,
    scope_type: str,
    scope_key: str,
    scope_label: str,
    posts: Sequence[Mapping[str, Any]],
    accounts_by_id: Mapping[str, Mapping[str, Any]],
    suspicious_cutoff: float = RISK_WARNING_THRESHOLD,
) -> dict[str, Any]:
    """Attach live topic brief, argument axes, lift terms, and triggers to stored DB insights."""
    enriched = dict(insight)
    topic_name = scope_key if scope_type == "topic" else scope_label
    if scope_type == "topic" and not enriched.get("topic_brief"):
        enriched["topic_brief"] = get_topic_brief(topic_name)
    if not enriched.get("discussed_contexts"):
        enriched["discussed_contexts"] = _compute_discussed_contexts(
            posts, accounts_by_id, suspicious_cutoff=suspicious_cutoff
        )
    if not enriched.get("argument_profile") or not enriched.get("distinctive_terms"):
        _sp, _bp, susp_blobs, base_blobs, is_meta = _partition_scope_posts(posts, accounts_by_id, suspicious_cutoff)
        if not enriched.get("argument_profile"):
            enriched["argument_profile"] = compute_topic_argument_profile(topic_name, susp_blobs, base_blobs)
        if not enriched.get("distinctive_terms"):
            enriched["distinctive_terms"] = _compute_distinctive_terms(susp_blobs, base_blobs, scope_label)
        if not is_meta and not enriched.get("key_phrases"):
            enriched["key_phrases"] = _extract_key_phrases(susp_blobs)
    return enriched


def _collect_anonymized_samples(
    posts: Sequence[Mapping[str, Any]],
    accounts_by_id: Mapping[str, Mapping[str, Any]],
    *,
    suspicious_cutoff: float = RISK_WARNING_THRESHOLD,
    max_suspicious: int = 24,
    max_baseline: int = 10,
) -> tuple[list[str], list[str]]:
    """Collect deduplicated, strictly anonymized text samples for optional LLM synthesis."""
    susp_ranked: list[tuple[float, str]] = []
    base_samples: list[str] = []
    seen_fps: set[str] = set()

    for post in posts:
        raw_text = str(post.get("text") or "").strip()
        if len(raw_text) < 16:
            continue
        fp = normalize_text_fingerprint(raw_text)
        if not fp or fp in seen_fps:
            continue
        seen_fps.add(fp)
        anon = anonymize_text_for_llm(raw_text)
        if not anon:
            continue
        aid = str(post.get("account_id") or "")
        score = float((accounts_by_id.get(aid) or {}).get("bot_score") or 0.0)
        if score >= suspicious_cutoff:
            susp_ranked.append((score, anon))
        elif len(base_samples) < max_baseline:
            base_samples.append(anon)

    susp_ranked.sort(key=lambda pair: -pair[0])
    return [txt for _, txt in susp_ranked[:max_suspicious]], base_samples


def _build_and_optionally_enrich_insight(
    *,
    scope_type: str,
    scope_key: str,
    scope_label: str,
    scope_posts: Sequence[Mapping[str, Any]],
    accounts_by_id: Mapping[str, Mapping[str, Any]],
    campaigns_count: int,
    scope_narratives: Sequence[Mapping[str, Any]],
    use_llm: bool,
    suspicious_cutoff: float,
) -> dict[str, Any]:
    """Build a deterministic Layer 1 insight and optionally enrich it via Layer 2 Gemini Flash."""
    from core.intelligence.llm_synthesizer import enrich_content_insight_with_llm

    insight = build_deterministic_content_insight(
        scope_type=scope_type,
        scope_key=scope_key,
        scope_label=scope_label,
        posts=scope_posts,
        accounts_by_id=accounts_by_id,
        campaigns_count=campaigns_count,
        narratives=scope_narratives,
        suspicious_cutoff=suspicious_cutoff,
    )
    if use_llm and insight["suspicious_posts"] >= 2:
        susp_samples, base_samples = _collect_anonymized_samples(
            scope_posts, accounts_by_id, suspicious_cutoff=suspicious_cutoff
        )
        insight = enrich_content_insight_with_llm(
            insight=insight,
            scope_label=scope_label,
            suspicious_samples=susp_samples,
            baseline_samples=base_samples,
            narrative_labels=[str(n.get("label") or "") for n in scope_narratives[:6] if n.get("label")],
        )
    return insight


def _build_campaign_content_insights(
    *,
    campaigns: Sequence[Mapping[str, Any]],
    posts: Sequence[Mapping[str, Any]],
    accounts_by_id: Mapping[str, Mapping[str, Any]],
    context_labels: Mapping[str, str],
    use_llm: bool,
    suspicious_cutoff: float,
) -> list[dict[str, Any]]:
    """Build content insights for up to the top 15 coordinated campaigns."""
    posts_by_acc: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for post in posts:
        posts_by_acc[str(post.get("account_id") or "")].append(post)

    items: list[dict[str, Any]] = []
    for camp in list(campaigns)[:15]:
        cid = str(camp.get("campaign_id") or "")
        if not cid:
            continue
        ctx = str(camp.get("target_context") or "")
        is_cross = ctx.startswith("cross_target:")
        member_ids = [str(aid) for aid in (camp.get("account_ids") or ())]
        camp_posts = [
            p
            for aid in member_ids
            for p in posts_by_acc.get(aid, ())
            if is_cross or str(p.get("target_context") or "") == ctx
        ]
        sig = camp.get("coordination_signals") or {}
        raw_camp_topic = str((sig.get("conflict_topic") if isinstance(sig, Mapping) else None) or "").strip()
        camp_topic = normalize_conflict_topic(raw_camp_topic) if raw_camp_topic else str(context_labels.get(ctx, ctx))
        items.append(
            _build_and_optionally_enrich_insight(
                scope_type="campaign",
                scope_key=cid,
                scope_label=f"Kampagne ({camp_topic})",
                scope_posts=camp_posts,
                accounts_by_id=accounts_by_id,
                campaigns_count=1,
                scope_narratives=(),
                use_llm=use_llm,
                suspicious_cutoff=suspicious_cutoff,
            )
        )
    return items


def build_all_content_insights(
    accounts: Sequence[Mapping[str, Any]],
    posts: Sequence[Mapping[str, Any]],
    campaigns: Sequence[Mapping[str, Any]],
    *,
    context_labels: Mapping[str, str] | None = None,
    use_llm: bool = False,
    suspicious_cutoff: float = RISK_WARNING_THRESHOLD,
) -> list[dict[str, Any]]:
    """Generate deterministic (and optionally Gemini-enriched) insights for global, topics, and campaigns."""
    from core.intelligence.trends import compute_conflict_and_narrative_insights

    ctx_labels = context_labels or {}
    accounts_by_id = {str(a["account_id"]): a for a in accounts if a.get("account_id")}
    narr_bundle = compute_conflict_and_narrative_insights(
        posts=posts,
        accounts_by_id=accounts_by_id,
        campaigns=campaigns,
        context_labels=ctx_labels,
        suspicious_cutoff=suspicious_cutoff,
    )
    active_narratives = narr_bundle.get("active_narratives") or []

    posts_by_topic: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for post in posts:
        nlp = post.get("nlp_metrics") or {}
        raw_topic = nlp.get("conflict_topic") if isinstance(nlp, Mapping) else None
        topic = normalize_conflict_topic(str(raw_topic)) if raw_topic else "Sonstiges"
        posts_by_topic[topic].append(post)

    camps_by_topic: Counter[str] = Counter()
    for camp in campaigns:
        sig = camp.get("coordination_signals") or {}
        raw_t = sig.get("conflict_topic") if isinstance(sig, Mapping) else None
        t = normalize_conflict_topic(str(raw_t)) if raw_t else "Sonstiges"
        camps_by_topic[t] += 1

    results: list[dict[str, Any]] = [
        _build_and_optionally_enrich_insight(
            scope_type="global",
            scope_key="all",
            scope_label="Gesamtlagebild",
            scope_posts=posts,
            accounts_by_id=accounts_by_id,
            campaigns_count=len(campaigns),
            scope_narratives=active_narratives,
            use_llm=use_llm,
            suspicious_cutoff=suspicious_cutoff,
        )
    ]

    for topic, topic_posts in sorted(posts_by_topic.items()):
        if not topic_posts:
            continue
        topic_narrs = [
            n
            for n in active_narratives
            if normalize_conflict_topic(str(n.get("conflict_topic") or "")) == topic
        ]
        results.append(
            _build_and_optionally_enrich_insight(
                scope_type="topic",
                scope_key=topic,
                scope_label=topic,
                scope_posts=topic_posts,
                accounts_by_id=accounts_by_id,
                campaigns_count=camps_by_topic.get(topic, 0),
                scope_narratives=topic_narrs,
                use_llm=use_llm,
                suspicious_cutoff=suspicious_cutoff,
            )
        )

    results.extend(
        _build_campaign_content_insights(
            campaigns=campaigns,
            posts=posts,
            accounts_by_id=accounts_by_id,
            context_labels=ctx_labels,
            use_llm=use_llm,
            suspicious_cutoff=suspicious_cutoff,
        )
    )
    return results
