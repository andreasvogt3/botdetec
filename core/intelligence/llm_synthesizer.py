"""Optional zero-dependency Gemini Flash batch synthesizer (Layer 2 of Hybrid OSINT).

Reads ``GEMINI_API_KEY`` (or ``GOOGLE_API_KEY``) from the environment and enriches a
deterministic Layer 1 content insight with journalistic German headline, summary, bullet
theses, and human-readable narrative cluster titles — using strictly anonymized text
samples and strict JSON schema validation. Falls back gracefully to Layer 1 whenever no
API key is configured or any network/API error occurs.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
_GEMINI_ENDPOINT_TMPL = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
)
_HANDLE_LEAK_RE = re.compile(r"(?:^|(?<=\s))(?:@|u/)[A-Za-z0-9_.-]{2,40}", re.IGNORECASE)
_URL_LEAK_RE = re.compile(r"https?://\S+", re.IGNORECASE)


def resolve_gemini_config() -> tuple[str | None, str]:
    """Return ``(api_key, model_name)`` from environment variables."""
    api_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip() or None
    model = (os.getenv("BOTDETEC_LLM_MODEL") or DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL
    return api_key, model


def _scrub_pii(text: str, *, max_len: int = 420) -> str:
    """Defense-in-depth PII scrubber ensuring LLM output never leaks handles or raw URLs."""
    cleaned = _HANDLE_LEAK_RE.sub("[Account]", str(text or ""))
    cleaned = _URL_LEAK_RE.sub("[Link]", cleaned)
    cleaned = " ".join(cleaned.split()).strip()
    return cleaned[:max_len]


def _build_synthesis_prompt(
    *,
    scope_label: str,
    insight: Mapping[str, Any],
    suspicious_samples: Sequence[str],
    baseline_samples: Sequence[str],
    narrative_labels: Sequence[str],
) -> str:
    """Build a concise, strictly structured OSINT editorial prompt in German."""
    framing_lines = [
        f"- {r['label']}: {r['suspicious_pct']}% auffällig vs. {r['baseline_pct']}% Baseline (Delta {r['delta_pp']:+.1f} Pp.)"
        for r in (insight.get("framing_profile") or ())
        if float(r.get("suspicious_pct") or 0.0) > 0 or float(r.get("baseline_pct") or 0.0) > 0
    ]
    rhetoric_lines = [
        f"- {r['label']} ({r['count']}x)" for r in (insight.get("rhetoric_signals") or ())
    ]
    arg_lines = [
        f"- {a['label']}: {a['suspicious_pct']}% auffällig vs. {a['baseline_pct']}% Baseline (Delta {a['delta_pp']:+.1f} Pp.)"
        for a in (insight.get("argument_profile") or ())
        if int(a.get("suspicious_count") or 0) > 0 or int(a.get("baseline_count") or 0) > 0
    ]
    ctx_lines = [
        f"- {c['title']} ({c['suspicious_posts']}/{c['total_posts']} auffällige Posts)"
        for c in (insight.get("discussed_contexts") or ())[:4]
    ]
    lift_terms = ", ".join(
        f"{t['term']} ({t['lift']}x)" for t in (insight.get("distinctive_terms") or ())[:6]
    )
    susp_block = "\n".join(f"- {s}" for s in suspicious_samples[:24]) or "- (keine)"
    base_block = "\n".join(f"- {s}" for s in baseline_samples[:10]) or "- (keine)"
    narr_block = "\n".join(f"- {lbl}" for lbl in narrative_labels[:6]) or "- (keine)"

    return (
        "Du bist ein sachlicher, neutraler OSINT-Redakteur für ein deutschsprachiges Bot-Monitoring-Dashboard.\n"
        f"Bereich: {scope_label}\n"
        f"Datenbasis: {insight.get('suspicious_posts', 0)} auffällige Beiträge (Score >= 40) vs. "
        f"{insight.get('baseline_posts', 0)} Baseline-Beiträge (< 40).\n\n"
        "Inhaltliche Argumentationslinien (Auffällig vs. Baseline):\n"
        f"{chr(10).join(arg_lines) or '- Keine eindeutige Dominanz'}\n\n"
        "Meistdiskutierte Auslöser / Videos & Threads:\n"
        f"{chr(10).join(ctx_lines) or '- Keine'}\n\n"
        f"Überrepräsentierte Begriffe auffälliger Accounts: {lift_terms or 'keine'}\n\n"
        "Gemessene Framing-Verteilung:\n"
        f"{chr(10).join(framing_lines) or '- Keine dominanten Framings'}\n\n"
        "Erkannte Rhetorik-Signale:\n"
        f"{chr(10).join(rhetoric_lines) or '- Keine'}\n\n"
        "Anonymisierte Textbeispiele auffälliger Accounts:\n"
        f"{susp_block}\n\n"
        "Anonymisierte Textbeispiele normaler Accounts (Baseline):\n"
        f"{base_block}\n\n"
        "Rohe Keyword-Cluster-Namen (falls vorhanden, übersetze in je einen kurzen deutschen Klartext-Titel max. 6 Wörter):\n"
        f"{narr_block}\n\n"
        "REGELN:\n"
        "1. Schreibe ausschließlich auf sachlichem, journalistischem Deutsch — fokussiere dich auf KONKRETE INHALTE, Positionen und Streitlinien statt bloßer Prozent-Statistiken.\n"
        "2. Arbeite klar heraus, WAS auffällige Accounts inhaltlich anders betonen als normale Nutzer.\n"
        "3. Keine Account-Namen, keine URLs, keine wörtlichen Zitate — nur abstrahierte inhaltliche Einordnung.\n"
        "4. Formuliere vorsichtig/heuristisch (z. B. 'auffällige Accounts betonen...', niemals 'bewiesene Bots').\n"
        "5. Antworte ausschließlich als JSON-Objekt mit genau diesen Feldern:\n"
        '   {"headline": "6-10 Wörter mit inhaltlichem Kern", "summary": "2-4 gehaltvolle, konkrete Sätze", '
        '"key_theses": ["Inhaltliche These 1", "Inhaltliche These 2", "Inhaltliche These 3", "Inhaltliche These 4"], '
        '"narrative_titles": {"<Original-Cluster-Name>": "Deutscher Klartext-Titel"}}\n'
    )


def _call_gemini_json(
    prompt: str,
    *,
    api_key: str,
    model: str,
    timeout_seconds: float = 25.0,
) -> dict[str, Any] | None:
    """Invoke the Gemini REST API with JSON output mode using Python stdlib only."""
    url = _GEMINI_ENDPOINT_TMPL.format(model=model, api_key=api_key)
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.2,
            "maxOutputTokens": 650,
            "responseMimeType": "application/json",
        },
    }
    req = Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(req, timeout=timeout_seconds) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, OSError, ValueError):
        return None

    candidates = raw.get("candidates") or []
    if not candidates:
        return None
    parts = ((candidates[0].get("content") or {}).get("parts")) or []
    text = "".join(str(p.get("text") or "") for p in parts).strip()
    if not text:
        return None

    # Strip optional markdown code fences if a model wraps JSON despite responseMimeType
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE | re.DOTALL).strip()
    try:
        parsed = json.loads(text)
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def enrich_content_insight_with_llm(
    *,
    insight: Mapping[str, Any],
    scope_label: str,
    suspicious_samples: Sequence[str],
    baseline_samples: Sequence[str],
    narrative_labels: Sequence[str] = (),
    timeout_seconds: float = 25.0,
) -> dict[str, Any]:
    """Enrich a Layer 1 deterministic insight via Gemini Flash when configured, else return it unchanged."""
    base = dict(insight)
    api_key, model = resolve_gemini_config()
    if not api_key or not suspicious_samples:
        return base

    prompt = _build_synthesis_prompt(
        scope_label=scope_label,
        insight=base,
        suspicious_samples=suspicious_samples,
        baseline_samples=baseline_samples,
        narrative_labels=narrative_labels,
    )
    parsed = _call_gemini_json(prompt, api_key=api_key, model=model, timeout_seconds=timeout_seconds)
    if not parsed:
        return base

    headline = _scrub_pii(str(parsed.get("headline") or ""), max_len=110)
    summary = _scrub_pii(str(parsed.get("summary") or ""), max_len=520)
    if not headline or not summary:
        return base

    raw_theses = parsed.get("key_theses")
    theses = (
        [_scrub_pii(str(t), max_len=180) for t in raw_theses if str(t).strip()][:4]
        if isinstance(raw_theses, list)
        else []
    )
    merged_titles = dict(base.get("narrative_titles") or {})
    raw_titles = parsed.get("narrative_titles")
    if isinstance(raw_titles, Mapping):
        for orig_lbl, new_title in raw_titles.items():
            clean_title = _scrub_pii(str(new_title or ""), max_len=72)
            if str(orig_lbl).strip() and clean_title:
                merged_titles[str(orig_lbl).strip()] = clean_title

    base["headline"] = headline
    base["summary"] = summary
    if theses:
        base["key_theses"] = theses
    base["narrative_titles"] = merged_titles
    base["mode"] = "hybrid_llm"
    base["model_name"] = model
    return base
