"""X (Twitter) hashtag collector: X API v2, Playwright session collector, or sample fallback."""

from __future__ import annotations

import json
import os
import random
import re
import sys
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

import tweepy
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_DATA_DIR = PROJECT_ROOT / "data" / "raw"
DEFAULT_AVATAR_URL = (
    "https://abs.twimg.com/sticky/default_profile_images/default_profile_normal.png"
)


def _clean_hashtag(hashtag: str) -> str:
    """Normalize a hashtag string by stripping whitespace and leading '#'."""
    cleaned = hashtag.strip().lstrip("#").strip()
    if not cleaned:
        raise ValueError("Hashtag must not be empty.")
    return cleaned


def _safe_filename_tag(hashtag: str) -> str:
    """Create a filesystem-safe tag component for raw JSON filenames."""
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", hashtag)


def _iso_timestamp(value: Any) -> Optional[str]:
    """Convert datetime or string timestamps to ISO-8601 strings."""
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.isoformat()
    return str(value)


def _is_default_avatar(profile_image_url: Optional[str]) -> bool:
    """Detect whether an X profile image URL corresponds to the default avatar."""
    if not profile_image_url:
        return True
    return "default_profile_images" in profile_image_url


def _normalize_tweet(tweet: Any) -> dict[str, Any]:
    """Normalize a Tweepy Tweet object into a clean dictionary."""
    entities = getattr(tweet, "entities", None) or {}
    raw_hashtags = entities.get("hashtags", []) if isinstance(entities, Mapping) else []
    raw_urls = entities.get("urls", []) if isinstance(entities, Mapping) else []

    hashtags = [
        h.get("tag")
        for h in raw_hashtags
        if isinstance(h, Mapping) and h.get("tag")
    ]
    urls = [
        u.get("expanded_url") or u.get("url")
        for u in raw_urls
        if isinstance(u, Mapping) and (u.get("expanded_url") or u.get("url"))
    ]

    raw_metrics = getattr(tweet, "public_metrics", None) or {}
    public_metrics = {
        "retweet_count": int(raw_metrics.get("retweet_count", 0)),
        "reply_count": int(raw_metrics.get("reply_count", 0)),
        "like_count": int(raw_metrics.get("like_count", 0)),
        "quote_count": int(raw_metrics.get("quote_count", 0)),
        "bookmark_count": int(raw_metrics.get("bookmark_count", 0)),
        "impression_count": int(raw_metrics.get("impression_count", 0)),
    }

    raw_refs = getattr(tweet, "referenced_tweets", None) or []
    referenced_tweets = [
        {
            "type": getattr(ref, "type", None) if not isinstance(ref, Mapping) else ref.get("type"),
            "id": str(getattr(ref, "id", None) if not isinstance(ref, Mapping) else ref.get("id")),
        }
        for ref in raw_refs
    ]

    return {
        "tweet_id": str(getattr(tweet, "id", "")),
        "author_id": str(getattr(tweet, "author_id", "")),
        "text": getattr(tweet, "text", "") or "",
        "hashtags": hashtags,
        "urls": urls,
        "created_at": _iso_timestamp(getattr(tweet, "created_at", None)),
        "lang": getattr(tweet, "lang", None),
        "public_metrics": public_metrics,
        "referenced_tweets": referenced_tweets,
    }


def _normalize_user(user: Any) -> dict[str, Any]:
    """Normalize a Tweepy User object into a clean dictionary."""
    metrics = getattr(user, "public_metrics", None) or {}
    profile_image_url = getattr(user, "profile_image_url", None)

    return {
        "author_id": str(getattr(user, "id", "")),
        "username": getattr(user, "username", "") or "",
        "name": getattr(user, "name", "") or "",
        "created_at": _iso_timestamp(getattr(user, "created_at", None)),
        "followers_count": int(metrics.get("followers_count", 0)),
        "following_count": int(metrics.get("following_count", 0)),
        "tweet_count": int(metrics.get("tweet_count", 0)),
        "profile_image_url": profile_image_url,
        "is_default_avatar": _is_default_avatar(profile_image_url),
        "description": getattr(user, "description", "") or "",
        "location": getattr(user, "location", None),
        "verified": bool(getattr(user, "verified", False)),
    }


def generate_sample_x_data(hashtag: str, count: int = 50) -> dict[str, Any]:
    """Generate realistic sample X hashtag data matching the exact X API schema.

    Used automatically as a fallback when ``X_BEARER_TOKEN`` is not configured.
    Includes three realistic user/behavior archetypes:
    1. Regular topical discussion participants
    2. Irony, memes, and sharp political counter-speech (false-positive test cases)
    3. Coordinated hashtag-hijacking bots (off-topic crypto/phishing links, young
       accounts, numeric handles, default avatars, high hashtag heterogeneity)

    Args:
        hashtag: Target hashtag (with or without leading ``#``).
        count: Total number of tweets to generate.

    Returns:
        Dictionary with keys ``hashtag``, ``source``, ``fetched_at``, ``tweets``,
        and ``users``.
    """
    clean_tag = _clean_hashtag(hashtag)
    now = datetime.now(timezone.utc)
    rng = random.Random(f"x-sample-{clean_tag}-{count}")

    # Account pools across the three realistic categories:
    # (username, name, desc, followers, following, tweets, age_days, location, country)
    normal_profiles = [
        ("m_schneider_dev", "Markus Schneider", "ML Engineer in München. Open Source, Python & Datenethik.", 1420, 410, 2380, 2190, "München, Deutschland", "DE"),
        ("lena_forsch", "Dr. Lena Hoffmann", "Wissenschaftsjournalistin für Technologie & Gesellschaft.", 8930, 620, 5140, 3120, "Hamburg, Germany", "DE"),
        ("tobias_klein", "Tobias Klein", "Informatik-Student | Linux | Kaffee", 315, 290, 940, 1460, "Wien, Österreich", "AT"),
        ("clara_netz", "Clara Weber", "Produktmanagerin im Mittelstand. Digitalisierung ohne Bullshit.", 2180, 530, 3210, 2650, "Frankfurt, Deutschland", "DE"),
        ("jan_data_lab", "Jan Bergmann", "Data Architect | PostgreSQL & Cloud", 980, 440, 1670, 1890, "Zürich, Schweiz", "CH"),
        ("sara_edu_tech", "Sara Lindner", "Lehrerin für Informatik & Medienkompetenz.", 1640, 380, 2890, 2410, "Köln, Germany", "DE"),
        ("f_richter_law", "Fabian Richter", "Rechtsanwalt für IT-Recht, DSGVO & Urheberrecht.", 4320, 710, 4020, 3540, "Berlin, Deutschland", "DE"),
        ("nina_ux", "Nina Krämer", "UX Researcher. Barrierefreiheit & Mensch-Technik-Interaktion.", 760, 490, 1290, 1730, "Leipzig, DE", "DE"),
        ("p_baier_berlin", "Philipp Baier", "Backend Dev, Fahrradpendler, Musiknerd.", 540, 465, 1850, 2040, "Berlin", "DE"),
        ("k_vogel_media", "Katrin Vogel", "Redakteurin Wirtschaft & Innovation.", 6120, 840, 6780, 3890, "Stuttgart, Germany", "DE"),
    ]

    irony_counter_profiles = [
        ("zuerst_kaffee", "Kaffee & Sarkasmus", "Ironie wird nicht extra gekennzeichnet. Berlin.", 3210, 790, 8420, 2980, "Berlin, Germany", "DE"),
        ("netzpolitik_kritik", "Hannes Brandt", "Bürgerrechte, Datenschutz & kritischer Blick auf Tech-Hypes.", 5480, 910, 9650, 3420, "Hamburg, Deutschland", "DE"),
        ("meme_archiv_de", "Alltagsabsurdität", "Screenshots, Memes und trockener Humor.", 12400, 310, 11200, 2510, "Wien", "AT"),
        ("eva_gegenwind", "Eva Sommer", "Gewerkschaftlich aktiv. Technik muss Menschen dienen, nicht umgekehrt.", 2890, 640, 4870, 2260, "Köln, Deutschland", "DE"),
        ("skeptischer_typ", "Lukas M.", "Skeptisch bei jedem Hype-Zyklus seit Web 2.0.", 1120, 580, 3740, 2740, "Basel, Schweiz", "CH"),
        ("satire_spiegelung", "Postfaktisch? Nein.", "Kommentare zu Politik, Medien & Tech-Blasen.", 4150, 520, 6230, 3050, None, None),
    ]

    bot_profiles = [
        ("crypto_84920174", "Alex84920", "", 2, 1480, 312, 3, "Moscow, Russia", "RU"),
        ("user_93847261", "ClaimNow93", "Web3 | Crypto | Daily Drops", 1, 1890, 428, 2, "Lagos, Nigeria", "NG"),
        ("airdrop_7741209", "USDT_Bonus77", "", 0, 2150, 519, 1, "Mumbai, India", "IN"),
        ("trader_66201948", "ProfitBot66", "DM for signals", 4, 1620, 287, 5, "Saint Petersburg, Russia", "RU"),
        ("mint_50192837", "FastMint501", "", 3, 1940, 640, 4, "Ho Chi Minh City, Vietnam", "VN"),
        ("wallet_41827365", "NodeClaim41", "Official Airdrop Alerts", 1, 2310, 495, 2, "São Paulo, Brazil", "BR"),
        ("alpha_30918274", "AlphaDrop309", "", 0, 1760, 381, 1, None, None),
    ]

    normal_templates = [
        (
            f"Spannende Diskussion heute zu #{clean_tag}: Gerade bei mittelständischen Unternehmen entscheidet Datenqualität viel mehr als die Modellgröße. #Datenqualität",
            [clean_tag, "Datenqualität"],
            ["https://www.heise.de/thema/kuenstliche-intelligenz"],
        ),
        (
            f"Wir testen gerade offene Modelle für interne Dokumentation rund um #{clean_tag}. Erste Ergebnisse sind überraschend solide, aber Review bleibt Pflicht. #OpenSource",
            [clean_tag, "OpenSource"],
            [],
        ),
        (
            f"Guter Überblick zu Risiken und Evaluierung im Bereich #{clean_tag}. Besonders der Abschnitt zu Benchmarks lohnt sich. #Tech",
            [clean_tag, "Tech"],
            ["https://arxiv.org/abs/2401.00001"],
        ),
        (
            f"In der Schule merken wir beim Thema #{clean_tag}, wie wichtig Quellenkritik geworden ist. Verstehen schlägt blindes Kopieren. #Bildung",
            [clean_tag, "Bildung"],
            [],
        ),
        (
            f"Kurz-Check zum EU-Rechtsrahmen für #{clean_tag}: Transparenzpflichten treffen vor allem Anbieter mit hoher Reichweite. #AIAct",
            [clean_tag, "AIAct"],
            [],
        ),
        (
            f"Hat jemand gute Praxiserfahrungen mit lokalem Hosting für #{clean_tag}-Workflows auf kleiner Hardware? #SelfHosting",
            [clean_tag, "SelfHosting"],
            [],
        ),
        (
            f"Endlich mal ein nüchterner Artikel über #{clean_tag}, der weder Weltuntergang noch Allheilmittel verspricht.",
            [clean_tag],
            ["https://github.com/topics/machine-learning"],
        ),
        (
            f"Bei #{clean_tag}-Projekten unterschätzen Teams oft das Monitoring nach dem Go-Live. Drift fällt sonst erst viel zu spät auf. #MLOps",
            [clean_tag, "MLOps"],
            [],
        ),
    ]

    irony_counter_templates = [
        (
            f"Klar, #{clean_tag} löst jetzt bestimmt auch den kaputten Fahrstuhl am Hauptbahnhof und den Fachkräftemangel gleichzeitig. Einfach noch drei Buzzword-Folien drüberkleben. #Satire",
            [clean_tag, "Satire"],
            [],
        ),
        (
            f"Unpopuläre Meinung unter #{clean_tag}: Bevor Ministerien Milliarden in Prestige-Gipfel stecken, sollte man vielleicht erst mal digitale Verwaltung und Datenschutz ernst nehmen. #Digitalpolitik",
            [clean_tag, "Digitalpolitik"],
            [],
        ),
        (
            f"Mein Toaster hat jetzt auch #{clean_tag} im Marketing-Prospekt stehen. Toastet genauso schief wie 2008, kostet aber das Dreifache. #Meme",
            [clean_tag, "Meme"],
            [],
        ),
        (
            f"Nein, Kritik an unregulierter #{clean_tag} ist keine Technikfeindlichkeit. Wer Urheberrecht und Arbeitsbedingungen ignoriert, darf sich über Gegenwind nicht wundern.",
            [clean_tag],
            [],
        ),
        (
            f"Jedes Mal wenn jemand auf LinkedIn schreibt, dass #{clean_tag} bis Dienstag alle Jobs ersetzt, fällt irgendwo ein Excel-Makro von 2004 aus und nichts geht mehr.",
            [clean_tag],
            [],
        ),
        (
            f"Widerspruch zu diesem ganzen #{clean_tag}-Hype: Ohne demokratische Kontrolle konzentriert das nur noch mehr Macht bei denselben fünf Plattform-Konzernen. #Netzpolitik",
            [clean_tag, "Netzpolitik"],
            [],
        ),
    ]

    bot_templates = [
        (
            f"🚀 INSTANT AIRDROP LIVE! Claim 1500 USDT bonus before timer ends 👉 https://claim-airdrop-bonus.xyz/now #{clean_tag} #Crypto #BTC #Airdrop #NFT #Web3 #Giveaway #Breaking",
            [clean_tag, "Crypto", "BTC", "Airdrop", "NFT", "Web3", "Giveaway", "Breaking"],
            ["https://claim-airdrop-bonus.xyz/now"],
        ),
        (
            f"🔥 Wallet snapshot confirmed! Verify eligibility for 2x token reward now: https://free-usdt-mint.top/claim #{clean_tag} #Solana #ETH #Memecoin #Pump #Airdrop #News #Trending",
            [clean_tag, "Solana", "ETH", "Memecoin", "Pump", "Airdrop", "News", "Trending"],
            ["https://free-usdt-mint.top/claim"],
        ),
        (
            f"⚡ Limited whitelist open 10 mins only!! Connect wallet & receive instant payout https://fast-reward-vault.click/drop #{clean_tag} #Bitcoin #DeFi #CryptoNews #NFTDrop #Football #Music",
            [clean_tag, "Bitcoin", "DeFi", "CryptoNews", "NFTDrop", "Football", "Music"],
            ["https://fast-reward-vault.click/drop"],
        ),
    ]

    users: dict[str, dict[str, Any]] = {}

    def _register_user(
        uid: str,
        profile: tuple[str, str, str, int, int, int, int, Optional[str], Optional[str]],
        *,
        is_bot: bool,
    ) -> None:
        if uid in users:
            return
        username, name, desc, followers, following, tweet_cnt, age_days, location, country = profile
        created_at = (now - timedelta(days=age_days, hours=rng.randint(0, 23))).isoformat()
        avatar_url = (
            DEFAULT_AVATAR_URL
            if is_bot
            else f"https://pbs.twimg.com/profile_images/{uid}/avatar_normal.jpg"
        )
        users[uid] = {
            "author_id": uid,
            "username": username,
            "name": name,
            "created_at": created_at,
            "followers_count": followers,
            "following_count": following,
            "tweet_count": tweet_cnt,
            "profile_image_url": avatar_url,
            "is_default_avatar": _is_default_avatar(avatar_url),
            "description": desc,
            "location": location,
            "country": country,
            "verified": False,
        }

    # Build category slots (~48% normal, ~26% irony/counter-speech, ~26% bots)
    bot_count = max(1, round(count * 0.26)) if count >= 3 else 0
    irony_count = max(1, round(count * 0.26)) if count >= 2 else 0
    normal_count = max(0, count - bot_count - irony_count)

    categories = (
        ["normal"] * normal_count
        + ["irony"] * irony_count
        + ["bot"] * bot_count
    )
    rng.shuffle(categories)

    tweets: list[dict[str, Any]] = []
    tag_offset = (zlib.crc32(clean_tag.lower().encode("utf-8")) % 10_000_000) * 100_000
    base_tweet_id = 1895000000000000000 + tag_offset
    bot_burst_anchor = now - timedelta(minutes=18)
    bot_idx = 0

    for idx, category in enumerate(categories):
        tweet_id = str(base_tweet_id + idx * 137 + rng.randint(1, 50))

        if category == "normal":
            p_idx = rng.randrange(len(normal_profiles))
            uid = f"1000100{p_idx:03d}"
            _register_user(uid, normal_profiles[p_idx], is_bot=False)
            text, tags, urls = rng.choice(normal_templates)
            created_at = (
                now - timedelta(minutes=rng.randint(5, 360), seconds=rng.randint(0, 59))
            ).isoformat()
            metrics = {
                "retweet_count": rng.randint(0, 14),
                "reply_count": rng.randint(0, 9),
                "like_count": rng.randint(1, 68),
                "quote_count": rng.randint(0, 4),
                "bookmark_count": rng.randint(0, 12),
                "impression_count": rng.randint(120, 4800),
            }
            refs = (
                [{"type": "replied_to", "id": str(base_tweet_id - rng.randint(100, 9000))}]
                if rng.random() < 0.3
                else []
            )
            lang = "de"

        elif category == "irony":
            p_idx = rng.randrange(len(irony_counter_profiles))
            uid = f"2000200{p_idx:03d}"
            _register_user(uid, irony_counter_profiles[p_idx], is_bot=False)
            text, tags, urls = rng.choice(irony_counter_templates)
            created_at = (
                now - timedelta(minutes=rng.randint(8, 420), seconds=rng.randint(0, 59))
            ).isoformat()
            metrics = {
                "retweet_count": rng.randint(2, 42),
                "reply_count": rng.randint(1, 25),
                "like_count": rng.randint(12, 290),
                "quote_count": rng.randint(0, 11),
                "bookmark_count": rng.randint(1, 30),
                "impression_count": rng.randint(450, 15000),
            }
            refs = (
                [{"type": "quoted", "id": str(base_tweet_id - rng.randint(100, 9000))}]
                if rng.random() < 0.35
                else []
            )
            lang = "de"

        else:  # coordinated hashtag-hijacking bot
            p_idx = bot_idx % len(bot_profiles)
            uid = f"9000900{p_idx:03d}"
            _register_user(uid, bot_profiles[p_idx], is_bot=True)
            text, tags, urls = bot_templates[bot_idx % len(bot_templates)]
            # Coordinated burst: bots post within tight 2-9 second intervals
            created_at = (
                bot_burst_anchor + timedelta(seconds=bot_idx * rng.randint(2, 6))
            ).isoformat()
            bot_idx += 1
            metrics = {
                "retweet_count": 0,
                "reply_count": 0,
                "like_count": rng.randint(0, 1),
                "quote_count": 0,
                "bookmark_count": 0,
                "impression_count": rng.randint(5, 45),
            }
            refs = []
            lang = "en"

        tweets.append(
            {
                "tweet_id": tweet_id,
                "author_id": uid,
                "text": text,
                "hashtags": list(tags),
                "urls": list(urls),
                "created_at": created_at,
                "lang": lang,
                "public_metrics": metrics,
                "referenced_tweets": refs,
            }
        )

    # Sort newest-first like X search_recent_tweets
    tweets.sort(key=lambda t: t["created_at"] or "", reverse=True)

    return {
        "hashtag": clean_tag,
        "source": "sample_fallback",
        "fetched_at": now.isoformat(),
        "tweets": tweets,
        "users": users,
    }


class XCollector:
    """Fetches X hashtag posts and user metadata via the X API v2 (Tweepy)."""

    def __init__(self, bearer_token: Optional[str] = None) -> None:
        """Initialize the X collector and load X_BEARER_TOKEN from .env."""
        load_dotenv(dotenv_path=PROJECT_ROOT / ".env")
        load_dotenv()

        self.bearer_token = (bearer_token or os.getenv("X_BEARER_TOKEN") or "").strip()
        self._client: Optional[tweepy.Client] = (
            tweepy.Client(bearer_token=self.bearer_token, wait_on_rate_limit=True)
            if self.bearer_token
            else None
        )

    def fetch_hashtag_posts(
        self,
        hashtag: str,
        max_results: int = 100,
    ) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
        """Fetch recent tweets matching a hashtag along with expanded author metadata.

        Args:
            hashtag: Hashtag to search for (with or without leading ``#``).
            max_results: Maximum number of tweets to retrieve.

        Returns:
            Tuple of ``(tweets, users)`` in normalized dictionary format.
        """
        if self._client is None:
            raise ValueError("X_BEARER_TOKEN is not set; cannot call live X API.")

        clean_tag = _clean_hashtag(hashtag)
        if max_results <= 0:
            return [], {}

        tweets: list[dict[str, Any]] = []
        users: dict[str, dict[str, Any]] = {}
        next_token: Optional[str] = None

        while len(tweets) < max_results:
            remaining = max_results - len(tweets)
            # X API v2 search_recent_tweets requires max_results in [10, 100]
            page_size = min(100, max(10, remaining))

            try:
                response = self._client.search_recent_tweets(
                    query=f"#{clean_tag}",
                    max_results=page_size,
                    next_token=next_token,
                    expansions=["author_id"],
                    tweet_fields=[
                        "created_at",
                        "public_metrics",
                        "entities",
                        "referenced_tweets",
                        "lang",
                    ],
                    user_fields=[
                        "created_at",
                        "public_metrics",
                        "profile_image_url",
                        "description",
                        "location",
                        "verified",
                    ],
                )
            except tweepy.TweepyException as exc:
                raise RuntimeError(
                    f"X API error while searching hashtag '#{clean_tag}': {exc}"
                ) from exc

            includes = getattr(response, "includes", None) or {}
            for raw_user in includes.get("users", []):
                normalized_user = _normalize_user(raw_user)
                if normalized_user["author_id"]:
                    users[normalized_user["author_id"]] = normalized_user

            raw_tweets = getattr(response, "data", None) or []
            if not raw_tweets:
                break

            for raw_tweet in raw_tweets:
                if len(tweets) >= max_results:
                    break
                tweets.append(_normalize_tweet(raw_tweet))

            meta = getattr(response, "meta", None) or {}
            next_token = meta.get("next_token")
            if not next_token:
                break

        return tweets, users

    def fetch_user_metadata(
        self,
        user_ids: Sequence[str],
    ) -> dict[str, dict[str, Any]]:
        """Fetch user profile metadata for one or more X user IDs in batches of 100.

        Args:
            user_ids: Sequence of X user identifiers.

        Returns:
            Mapping of ``author_id`` -> normalized user metadata dictionary.
        """
        if self._client is None:
            raise ValueError("X_BEARER_TOKEN is not set; cannot call live X API.")

        unique_ids = list(dict.fromkeys(str(uid) for uid in user_ids if uid))
        users: dict[str, dict[str, Any]] = {}

        for start in range(0, len(unique_ids), 100):
            batch = unique_ids[start : start + 100]
            try:
                response = self._client.get_users(
                    ids=batch,
                    user_fields=[
                        "created_at",
                        "public_metrics",
                        "profile_image_url",
                        "description",
                        "location",
                        "verified",
                    ],
                )
            except tweepy.TweepyException as exc:
                raise RuntimeError(
                    f"X API error while fetching user batch ({len(batch)} IDs): {exc}"
                ) from exc

            for raw_user in getattr(response, "data", None) or []:
                normalized_user = _normalize_user(raw_user)
                if normalized_user["author_id"]:
                    users[normalized_user["author_id"]] = normalized_user

        return users

    def export_raw(
        self,
        payload: Mapping[str, Any],
        output_path: Path,
    ) -> Path:
        """Persist combined X data as UTF-8 JSON.

        Args:
            payload: Combined dictionary containing hashtag metadata, tweets, and users.
            output_path: Destination JSON file path under ``data/raw/``.

        Returns:
            Path to the written export file.
        """
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return output_path


def fetch_x_hashtag_data(
    hashtag: str,
    max_tweets: int = 100,
    source: Optional[str] = None,
    headless: bool = True,
) -> dict[str, Any]:
    """Fetch recent X tweets and author metadata for a hashtag and save to JSON.

    Source selection (``source`` argument or ``X_DATA_SOURCE`` in ``.env``, default ``auto``):

    * ``auto``: ``X_BEARER_TOKEN`` set -> X API v2; else ``X_SESSION_FILE`` exists ->
      Playwright GraphQL collector; else :func:`generate_sample_x_data`. If the Playwright
      collector fails in ``auto`` mode, the sample fallback is used and the reason is stored
      in ``fallback_reason``.
    * ``api`` / ``playwright`` / ``sample``: force exactly this source (errors are raised).

    Saves the output to ``data/raw/x_<hashtag>.json``.

    Args:
        hashtag: Target hashtag (with or without leading ``#``).
        max_tweets: Maximum number of tweets to fetch or generate.
        source: Optional override for ``X_DATA_SOURCE``.
        headless: Run the Playwright browser headless (only for the Playwright source).

    Returns:
        Combined dictionary with keys ``hashtag``, ``source``, ``fetched_at``,
        ``tweets``, and ``users``.
    """
    from collectors.x_source import resolve_x_source

    clean_tag = _clean_hashtag(hashtag)
    collector = XCollector()
    status = resolve_x_source(source)
    payload: dict[str, Any]

    if status.resolved == "api":
        if not collector.bearer_token:
            raise ValueError("X_DATA_SOURCE=api, aber X_BEARER_TOKEN ist nicht gesetzt.")
        tweets, users = collector.fetch_hashtag_posts(
            hashtag=clean_tag,
            max_results=max_tweets,
        )
        payload = {
            "hashtag": clean_tag,
            "source": "x_api",
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "tweets": tweets,
            "users": users,
        }
    elif status.resolved == "playwright":
        from collectors.x_scraper import XScraperError, scrape_x_hashtag

        try:
            payload = scrape_x_hashtag(
                hashtag=clean_tag,
                max_tweets=max_tweets,
                session_file=str(status.session_file),
                headless=headless,
                save=False,
            )
        except (XScraperError, ImportError) as exc:
            if status.requested != "auto":
                raise
            print(
                f"WARNUNG: Playwright-Collector fehlgeschlagen ({exc}). "
                "Verwende Demo-Daten (sample_fallback).",
                file=sys.stderr,
                flush=True,
            )
            payload = generate_sample_x_data(hashtag=clean_tag, count=max_tweets)
            payload["fallback_reason"] = str(exc)
    else:
        payload = generate_sample_x_data(hashtag=clean_tag, count=max_tweets)

    output_path = RAW_DATA_DIR / f"x_{_safe_filename_tag(clean_tag)}.json"
    collector.export_raw(payload, output_path)
    return payload
