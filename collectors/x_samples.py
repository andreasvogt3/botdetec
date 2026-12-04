"""Deterministic realistic sample X hashtag data generator for fallback/testing."""

from __future__ import annotations

import random
import zlib
from datetime import datetime, timedelta, timezone
from typing import Any

from collectors.x_source import is_default_x_avatar
from core.text import clean_hashtag as _clean_hashtag

DEFAULT_AVATAR_URL = (
    "https://abs.twimg.com/sticky/default_profile_images/default_profile_normal.png"
)

# Sample fallback account pools across the three realistic categories:
# (username, name, desc, followers, following, tweets, age_days, location, country)
_SampleProfile = tuple[str, str, str, int, int, int, int, str | None, str | None]

_SAMPLE_NORMAL_PROFILES: tuple[_SampleProfile, ...] = (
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
)

_SAMPLE_IRONY_PROFILES: tuple[_SampleProfile, ...] = (
    ("zuerst_kaffee", "Kaffee & Sarkasmus", "Ironie wird nicht extra gekennzeichnet. Berlin.", 3210, 790, 8420, 2980, "Berlin, Germany", "DE"),
    ("netzpolitik_kritik", "Hannes Brandt", "Bürgerrechte, Datenschutz & kritischer Blick auf Tech-Hypes.", 5480, 910, 9650, 3420, "Hamburg, Deutschland", "DE"),
    ("meme_archiv_de", "Alltagsabsurdität", "Screenshots, Memes und trockener Humor.", 12400, 310, 11200, 2510, "Wien", "AT"),
    ("eva_gegenwind", "Eva Sommer", "Gewerkschaftlich aktiv. Technik muss Menschen dienen, nicht umgekehrt.", 2890, 640, 4870, 2260, "Köln, Deutschland", "DE"),
    ("skeptischer_typ", "Lukas M.", "Skeptisch bei jedem Hype-Zyklus seit Web 2.0.", 1120, 580, 3740, 2740, "Basel, Schweiz", "CH"),
    ("satire_spiegelung", "Postfaktisch? Nein.", "Kommentare zu Politik, Medien & Tech-Blasen.", 4150, 520, 6230, 3050, None, None),
)

_SAMPLE_BOT_PROFILES: tuple[_SampleProfile, ...] = (
    ("crypto_84920174", "Alex84920", "", 2, 1480, 312, 3, "Moscow, Russia", "RU"),
    ("user_93847261", "ClaimNow93", "Web3 | Crypto | Daily Drops", 1, 1890, 428, 2, "Lagos, Nigeria", "NG"),
    ("airdrop_7741209", "USDT_Bonus77", "", 0, 2150, 519, 1, "Mumbai, India", "IN"),
    ("trader_66201948", "ProfitBot66", "DM for signals", 4, 1620, 287, 5, "Saint Petersburg, Russia", "RU"),
    ("mint_50192837", "FastMint501", "", 3, 1940, 640, 4, "Ho Chi Minh City, Vietnam", "VN"),
    ("wallet_41827365", "NodeClaim41", "Official Airdrop Alerts", 1, 2310, 495, 2, "São Paulo, Brazil", "BR"),
    ("alpha_30918274", "AlphaDrop309", "", 0, 1760, 381, 1, None, None),
)


def _build_sample_templates(
    clean_tag: str,
) -> tuple[
    list[tuple[str, list[str], list[str]]],
    list[tuple[str, list[str], list[str]]],
    list[tuple[str, list[str], list[str]]],
]:
    """Build hashtag-interpolated template pools for normal, irony, and bot sample tweets."""
    normal_templates: list[tuple[str, list[str], list[str]]] = [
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

    irony_templates: list[tuple[str, list[str], list[str]]] = [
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

    bot_templates: list[tuple[str, list[str], list[str]]] = [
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

    return normal_templates, irony_templates, bot_templates


def generate_sample_x_data(hashtag: str, count: int = 50) -> dict[str, Any]:
    """Generate realistic sample X hashtag data matching the exact X API schema.

    Used automatically as a fallback when ``X_BEARER_TOKEN`` is not configured.
    Includes three realistic user/behavior archetypes:
    1. Regular topical discussion participants
    2. Irony, memes, and sharp political counter-speech (false-positive test cases)
    3. Coordinated hashtag-hijacking bots (off-topic crypto/phishing links, young
       accounts, numeric handles, default avatars, high hashtag heterogeneity)
    """
    clean_tag = _clean_hashtag(hashtag)
    now = datetime.now(timezone.utc)
    rng = random.Random(f"x-sample-{clean_tag}-{count}")
    normal_templates, irony_counter_templates, bot_templates = _build_sample_templates(clean_tag)

    users: dict[str, dict[str, Any]] = {}

    def _register_user(uid: str, profile: _SampleProfile, *, is_bot: bool) -> None:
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
            "is_default_avatar": is_default_x_avatar(avatar_url),
            "description": desc,
            "location": location,
            "country": country,
            "verified": False,
        }

    bot_count = max(1, round(count * 0.26)) if count >= 3 else 0
    irony_count = max(1, round(count * 0.26)) if count >= 2 else 0
    normal_count = max(0, count - bot_count - irony_count)

    categories = ["normal"] * normal_count + ["irony"] * irony_count + ["bot"] * bot_count
    rng.shuffle(categories)

    tweets: list[dict[str, Any]] = []
    tag_offset = (zlib.crc32(clean_tag.lower().encode("utf-8")) % 10_000_000) * 100_000
    base_tweet_id = 1895000000000000000 + tag_offset
    bot_burst_anchor = now - timedelta(minutes=18)
    bot_idx = 0

    for idx, category in enumerate(categories):
        tweet_id = str(base_tweet_id + idx * 137 + rng.randint(1, 50))

        if category == "normal":
            p_idx = rng.randrange(len(_SAMPLE_NORMAL_PROFILES))
            uid = f"1000100{p_idx:03d}"
            _register_user(uid, _SAMPLE_NORMAL_PROFILES[p_idx], is_bot=False)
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
            p_idx = rng.randrange(len(_SAMPLE_IRONY_PROFILES))
            uid = f"2000200{p_idx:03d}"
            _register_user(uid, _SAMPLE_IRONY_PROFILES[p_idx], is_bot=False)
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

        else:
            p_idx = bot_idx % len(_SAMPLE_BOT_PROFILES)
            uid = f"9000900{p_idx:03d}"
            _register_user(uid, _SAMPLE_BOT_PROFILES[p_idx], is_bot=True)
            text, tags, urls = bot_templates[bot_idx % len(bot_templates)]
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

    tweets.sort(key=lambda t: t["created_at"] or "", reverse=True)

    return {
        "hashtag": clean_tag,
        "source": "sample_fallback",
        "fetched_at": now.isoformat(),
        "tweets": tweets,
        "users": users,
    }
