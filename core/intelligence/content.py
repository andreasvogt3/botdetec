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

from core.constants import RISK_WARNING_THRESHOLD
from core.text_signals import extract_topic_keywords, normalize_conflict_topic, normalize_text_fingerprint

FRAMING_META: tuple[tuple[str, str, str], ...] = (
    ("escalation_fear", "Eskalation & Bedrohung", "#EF4444"),
    ("delegitimization", "Medien- & Institutionskritik", "#F59E0B"),
    ("outrage_polarization", "Empörung & Polarisierung", "#FB923C"),
    ("financial_lure", "Finanz- & Krypto-Köder", "#A78BFA"),
    ("mobilization_cta", "Appell & Mobilisierung", "#38BDF8"),
    ("neutral_analytical", "Sachlich / Diskursiv", "#14B8A6"),
)

_FRAMING_LABELS: dict[str, str] = {k: lbl for k, lbl, _ in FRAMING_META}

_FRAMING_LEXICON: dict[str, tuple[str, ...]] = {
    "escalation_fear": (
        "krieg", "eskalat", "atom", "nuklear", "gefahr", "bedroh", "kollaps", "untergang",
        "vernicht", "invasion", "weltkrieg", "zerstör", "katastroph", "angriff", "bombe",
        "war", "escalat", "nuclear", "threat", "collapse", "ww3", "destroy", "attack",
        "invasion", "danger", "doomsday", "война", "ядерн", "угроз",
    ),
    "delegitimization": (
        "lügenpresse", "propaganda", "marionett", "regime", "zensur", "mainstream", "gez",
        "fake news", "fakenews", "korrupt", "lüge", "lügner", "betrug", "staatsmedien",
        "manipulation", "systemmedien", "indoktrin", "puppet", "corrupt", "censorship",
        "state media", "deep state", "brainwash", "lies", "lying", "disinfo", "пропаганд",
    ),
    "outrage_polarization": (
        "skandal", "verrat", "verräter", "schande", "wahnsinn", "verbrecher", "idiot",
        "ekelhaft", "unfassbar", "lächerlich", "absurd", "faschist", "nazi", "diktator",
        "traitor", "disgrace", "outrage", "shame", "criminal", "insane", "pathetic",
        "clown", "disgusting", "fascist", "dictator", "позор", "предател",
    ),
    "financial_lure": (
        "airdrop", "wallet", "gewinn", "rendite", "profit", "invest", "whatsapp", "telegram",
        "giveaway", "bonus", "payout", "crypto", "krypto", "bitcoin", "usdt", "forex",
        "guaranteed", "dm me", "claim now", "free money", "verdienen", "passives einkommen",
        "trading", "signal group", "cashback",
    ),
    "mobilization_cta": (
        "aufwachen", "wacht auf", "boykott", "teilen", "teilt das", "endlich handeln",
        "widerstand", "stoppt", "raus aus", "weg mit", "macht mit", "unterschreib",
        "wake up", "boycott", "share this", "spread the word", "stand with", "stop ",
        "rise up", "act now", "join us", "must see",
    ),
}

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
_CAPS_WORD_RE = re.compile(r"\b[A-ZÄÖÜ]{4,}\b")
_WS_RE = re.compile(r"\s+")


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
    blob = " ".join([str(text or ""), " ".join(str(t) for t in hashtags)]).lower()
    if not blob.strip():
        return ["neutral_analytical"]

    matched: list[str] = []
    for key, stems in _FRAMING_LEXICON.items():
        if any(stem in blob for stem in stems):
            matched.append(key)
    if urls and "financial_lure" not in matched and any(tok in blob for tok in ("dm", "http", "t.me", "wa.me", "bonus")):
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


def _compose_deterministic_briefing(
    *,
    scope_label: str,
    susp_posts: Sequence[Mapping[str, Any]],
    base_posts: Sequence[Mapping[str, Any]],
    framing_profile: Sequence[Mapping[str, Any]],
    rhetoric_signals: Sequence[Mapping[str, Any]],
    top_keywords: Sequence[str],
    campaigns_count: int,
) -> tuple[str, str, list[str]]:
    """Compose a calm, journalistic, PII-free German headline, summary, and bullet theses."""
    if not susp_posts:
        headline = f"{scope_label}: Keine auffälligen Textmuster"
        summary = (
            f"Im Bereich {scope_label} liegen aktuell keine Beiträge auffälliger Accounts "
            f"(Score >= {int(RISK_WARNING_THRESHOLD)}) mit auswertbarem Text vor. "
            f"Die organische Vergleichsbasis umfasst {len(base_posts)} Beiträge."
        )
        return headline, summary, []

    dom = _select_dominant_framing(framing_profile)
    kw_phrase = _format_kw_phrase(top_keywords, limit=3)
    dom_lbl = str(dom["label"]) if dom else "Gemischtes Framing"

    headline = (
        f"{scope_label}: {dom_lbl} rund um {kw_phrase}"
        if kw_phrase
        else f"{scope_label}: Schwerpunkt auf {dom_lbl}"
    )[:96]

    sentences: list[str] = []
    if dom is not None:
        s_pct = float(dom["suspicious_pct"])
        b_pct = float(dom["baseline_pct"])
        delta = float(dom["delta_pp"])
        if len(base_posts) >= 3 and abs(delta) >= 4.0:
            dir_word = "häufiger" if delta > 0 else "seltener"
            sentences.append(
                f"In {len(susp_posts)} Beiträgen auffälliger Accounts dominiert «{dom_lbl}» ({s_pct:.0f} %) — "
                f"damit {abs(delta):.1f} Prozentpunkte {dir_word} als in der organischen Diskussion ({b_pct:.0f} %)."
            )
        else:
            sentences.append(
                f"In {len(susp_posts)} Beiträgen auffälliger Accounts prägt vor allem «{dom_lbl}» ({s_pct:.0f} %) den Ton."
            )
    if kw_phrase:
        sentences.append(f"Inhaltliche Schwerpunkte kreisen wiederkehrend um {kw_phrase}.")
    if rhetoric_signals:
        top_rh = str(rhetoric_signals[0]["label"])
        sentences.append(f"Als häufigstes Stilmittel fällt «{top_rh}» auf.")
    elif campaigns_count > 0:
        sentences.append(f"Die Muster treten im Umfeld von {campaigns_count} erkannten koordinierten Kampagne(n) auf.")

    theses: list[str] = []
    if dom is not None and dom["key"] != "neutral_analytical":
        theses.append(
            f"Dominantes Framing: {dom_lbl} ({dom['suspicious_pct']:.0f} % auffällig vs. {dom['baseline_pct']:.0f} % Baseline)."
        )
    if kw_phrase:
        theses.append(f"Wiederkehrende Begriffs-Anker der auffälligen Accounts: {kw_phrase}.")
    theses.extend(f"Rhetorik-Signal: {rh['label']} ({rh['count']}x beobachtet)." for rh in list(rhetoric_signals)[:2])
    if campaigns_count > 0:
        theses.append(f"Koordinationskontext: {campaigns_count} zugeordnete Kampagne(n) im Fokus.")

    return headline, " ".join(sentences), theses[:4]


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
    """Compute a complete, PII-free deterministic content & framing insight for one scope."""
    text_posts = [p for p in posts if str(p.get("text") or "").strip()]
    susp_posts: list[Mapping[str, Any]] = []
    base_posts: list[Mapping[str, Any]] = []

    for post in text_posts:
        aid = str(post.get("account_id") or "")
        score = float((accounts_by_id.get(aid) or {}).get("bot_score") or 0.0)
        if score >= suspicious_cutoff:
            susp_posts.append(post)
        else:
            base_posts.append(post)

    framing_profile = _compute_framing_profile(susp_posts, base_posts)
    rhetoric_signals = _compute_rhetoric_signals(susp_posts)

    susp_texts = [str(p.get("text") or "") for p in susp_posts]
    top_keywords = extract_topic_keywords(susp_texts, top_n=5) if susp_texts else []
    if not top_keywords:
        kw_counter: Counter[str] = Counter()
        for post in posts:
            nlp = post.get("nlp_metrics") or {}
            if isinstance(nlp, Mapping):
                for kw in nlp.get("narrative_keywords") or nlp.get("cluster_keywords") or ():
                    if str(kw).strip():
                        kw_counter[str(kw).strip()] += 1
        top_keywords = [kw for kw, _ in kw_counter.most_common(5)]

    headline, summary, key_theses = _compose_deterministic_briefing(
        scope_label=scope_label,
        susp_posts=susp_posts,
        base_posts=base_posts,
        framing_profile=framing_profile,
        rhetoric_signals=rhetoric_signals,
        top_keywords=top_keywords,
        campaigns_count=campaigns_count,
    )
    dom = _select_dominant_framing(framing_profile)
    narrative_titles = _build_deterministic_narrative_titles(narratives, dom)

    return {
        "scope_type": scope_type,
        "scope_key": scope_key,
        "headline": headline,
        "summary": summary,
        "key_theses": key_theses,
        "framing_profile": framing_profile,
        "rhetoric_signals": rhetoric_signals,
        "narrative_titles": narrative_titles,
        "sample_posts": len(text_posts),
        "suspicious_posts": len(susp_posts),
        "baseline_posts": len(base_posts),
        "confidence": _confidence_label(len(susp_posts), len(text_posts)),
        "mode": "deterministic",
        "model_name": None,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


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
