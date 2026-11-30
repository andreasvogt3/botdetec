"""Shared domain constants across analyzers, database, pipeline, and UI."""

from __future__ import annotations

BOT_TYPE_CRYPTO_SPAM = "Krypto/Phishing-Spam"
BOT_TYPE_CAMPAIGN = "Koordinierte Kampagne / Astroturfing"
BOT_TYPE_ENGAGEMENT = "Engagement-Farming"
BOT_TYPE_CLICKBAIT = "Klick-Bait/Malware"
BOT_TYPE_BENIGN = "Unauffällig"

RISK_CRITICAL_THRESHOLD = 70.0
RISK_WARNING_THRESHOLD = 40.0
RISK_CAMPAIGN_THRESHOLD = 45.0

PLATFORM_SHORT_TAGS: dict[str, str] = {
    "youtube": "YT",
    "x": "X",
    "reddit": "RD",
}
