"""Shared domain constants across analyzers, database, pipeline, and UI."""

from __future__ import annotations

BOT_TYPE_CRYPTO_SPAM = "Wiederkehrendes Krypto-/Link-Spam-Muster"
BOT_TYPE_CAMPAIGN = "Auffälliges Koordinationsmuster"
BOT_TYPE_ENGAGEMENT = "Auffälliges Engagement-Muster"
BOT_TYPE_CLICKBAIT = "Verdächtiges Link-/Clickbait-Muster"
BOT_TYPE_BENIGN = "Unauffällig"

LEGACY_BOT_TYPE_MAP: dict[str, str] = {
    "Krypto/Phishing-Spam": BOT_TYPE_CRYPTO_SPAM,
    "Koordinierte Kampagne / Astroturfing": BOT_TYPE_CAMPAIGN,
    "Engagement-Farming": BOT_TYPE_ENGAGEMENT,
    "Klick-Bait/Malware": BOT_TYPE_CLICKBAIT,
}


def normalize_bot_type(raw_type: str | None) -> str:
    """Map legacy or empty bot/campaign type labels to the current neutral taxonomy."""
    clean = str(raw_type or "").strip()
    if not clean:
        return BOT_TYPE_BENIGN
    return LEGACY_BOT_TYPE_MAP.get(clean, clean)


METHODOLOGY_DISCLAIMER = (
    "Hinweis: Scores und Muster-Kategorien sind rein statistische/heuristische Auffälligkeitswerte "
    "auf Basis öffentlicher Aktivitätsmerkmale — kein Nachweis automatisierten oder unauthentischen Verhaltens."
)

RISK_CRITICAL_THRESHOLD = 70.0
RISK_WARNING_THRESHOLD = 40.0
RISK_CAMPAIGN_THRESHOLD = 45.0

PLATFORM_SHORT_TAGS: dict[str, str] = {
    "youtube": "YT",
    "x": "X",
    "reddit": "RD",
}
