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

SUSPICIOUS_TLDS: frozenset[str] = frozenset(
    {
        ".xyz",
        ".top",
        ".click",
        ".buzz",
        ".vip",
        ".icu",
        ".tk",
        ".ml",
        ".ga",
        ".cf",
        ".work",
        ".loan",
    }
)

URL_SHORTENERS: frozenset[str] = frozenset(
    {
        "bit.ly",
        "tinyurl.com",
        "rb.gy",
        "cutt.ly",
        "is.gd",
        "ow.ly",
        "shorturl.at",
        "t.ly",
        "tiny.cc",
    }
)

# Central German plaintext mapping for all internal snake_case scorer indicator keys
SIGNAL_LABELS: dict[str, str] = {
    "suspicious_url_or_scam_cta": "Verdächtige URL / Scam-CTA",
    "text_cluster_coordination": "Text-Cluster / Spintax",
    "hashtag_hijacking": "Hashtag-Hijacking",
    "moderate_hashtag_hijacking": "Erhöhte Hashtag-Streuung",
    "hashtag_stuffing": "Hashtag-Stuffing",
    "very_young_account": "Sehr junger Account (< 14 T.)",
    "young_account": "Junger Account (< 30 T.)",
    "suspicious_follow_ratio": "Auffälliges Follower-Verhältnis",
    "numeric_handle": "Numerisches Handle",
    "default_avatar": "Standard-Avatar",
    "temporal_sync_burst": "Zeitlicher Sync-Burst",
    "sync_burst": "Zeitlicher Sync-Burst",
    "scam_reply_chain": "Scam-Antwortkette",
    "unicode_obfuscation": "Unicode-Obfuskation",
    "yt_burner_channel": "Junger 0-Video-Kanal",
    "yt_zero_videos_hidden_subs": "0 Videos & versteckte Abos",
    "yt_zero_videos_only": "Keine eigenen Videos",
    "reddit_low_karma_new": "Junger Reddit-Account mit Minimal-Karma",
    "reddit_sleeper_account": "Reddit Sleeper-Account (alt, kaum Karma)",
    "reddit_auto_handle": "Auto-generiertes Reddit-Handle",
    "reddit_reply_chain": "Reddit-Antwortkette",
    "narrative_cluster_coordination": "Semantisches Narrativ-Cluster (LLM)",
    "cross_target_coactivity": "Zielübergreifende Ko-Aktivität",
    "regular_posting_cadence": "Maschinelle Posting-Taktung (Entropie)",
    "no_sleep_window_24h": "24/7-Aktivität ohne Schlafpause",
    "ml_anomaly_outlier": "ML-Anomalie-Ausreißer (IsolationForest)",
    "rapid_upload_swarm": "Schnell-Schwarm nach Upload",
    "cross_target_duplicate": "Zielübergreifendes Copy-Paste",
}
