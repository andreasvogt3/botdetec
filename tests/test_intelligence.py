"""Unit tests for the deterministic OSINT dataset intelligence engine."""

from __future__ import annotations

import unittest
from typing import Any

from core.constants import (
    BOT_TYPE_BENIGN,
    BOT_TYPE_CAMPAIGN,
    BOT_TYPE_CLICKBAIT,
    BOT_TYPE_CRYPTO_SPAM,
    BOT_TYPE_ENGAGEMENT,
)
from core.intelligence import (
    build_dataset_intelligence,
    defang_domain,
    render_intelligence_markdown,
)


def _make_account(
    account_id: str,
    *,
    platform: str = "youtube",
    bot_score: float = 0.0,
    bot_type: str = BOT_TYPE_BENIGN,
    country: str | None = None,
    signals: list[str] | None = None,
    created_at: str | None = None,
    age_days: float | None = None,
) -> dict[str, Any]:
    return {
        "account_id": account_id,
        "platform": platform,
        "bot_score": bot_score,
        "bot_type": bot_type,
        "account_created_at": created_at,
        "account_age_days": age_days,
        "profile_metadata": {"country": country} if country else {},
        "indicators": {
            "signals": [{"name": s, "weight": 15.0, "strong": True} for s in (signals or [])],
            "ml_calibrator": {},
        },
    }


def _make_post(
    post_id: str,
    account_id: str,
    *,
    platform: str = "youtube",
    target_context: str = "video:abc123",
    published_at: str | None = "2026-05-01T14:00:00Z",
    lang: str | None = "de",
    hashtags: list[str] | None = None,
    urls: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "post_id": post_id,
        "account_id": account_id,
        "platform": platform,
        "target_context": target_context,
        "published_at": published_at,
        "lang": lang,
        "text": "",  # Intentionally empty to verify Public Privacy Mode compatibility
        "hashtags": hashtags or [],
        "urls": urls or [],
    }


class TestDatasetIntelligence(unittest.TestCase):
    def test_empty_dataset_handled_gracefully(self) -> None:
        briefing = build_dataset_intelligence([], [], [])
        self.assertEqual(briefing["summary"]["total_accounts"], 0)
        self.assertEqual(briefing["summary"]["risk_level"], "NIEDRIG")
        self.assertEqual(briefing["origin"]["geo_coverage"]["coverage_pct"], 0.0)
        self.assertIsNone(briefing["goals"]["dominant_motive"])
        md = render_intelligence_markdown(briefing)
        self.assertIn("Automatisches Lage- & Herkunfts-Briefing", md)

    def test_benign_only_dataset_reports_low_risk(self) -> None:
        accounts = [
            _make_account(f"yt:{i}", bot_score=10.0, country="DE")
            for i in range(6)
        ]
        posts = [_make_post(f"p{i}", f"yt:{i}") for i in range(6)]
        briefing = build_dataset_intelligence(accounts, posts, [])
        self.assertEqual(briefing["summary"]["suspicious_count"], 0)
        self.assertEqual(briefing["summary"]["risk_level"], "NIEDRIG")
        self.assertIsNone(briefing["goals"]["dominant_motive"])
        self.assertIn("keine anzeichen", briefing["summary"]["key_findings"][0].lower())

    def test_country_lift_overrepresentation_and_reddit_no_country(self) -> None:
        # 10 DE accounts (1 suspicious -> 10%), 4 RU accounts (4 suspicious -> 100%, high lift)
        accounts = [
            _make_account(f"yt:de{i}", bot_score=75.0 if i == 0 else 5.0, bot_type=BOT_TYPE_CAMPAIGN if i == 0 else BOT_TYPE_BENIGN, country="DE")
            for i in range(10)
        ] + [
            _make_account(f"yt:ru{i}", bot_score=80.0, bot_type=BOT_TYPE_CAMPAIGN, country="RU", signals=["text_cluster_coordination"])
            for i in range(4)
        ] + [
            _make_account("rd:1", platform="reddit", bot_score=55.0, bot_type=BOT_TYPE_ENGAGEMENT, country=None)
        ]
        briefing = build_dataset_intelligence(accounts, [], [])
        hotspots = briefing["origin"]["country_hotspots"]
        self.assertEqual(hotspots[0]["iso2"], "RU")
        self.assertTrue(hotspots[0]["is_overrepresented"])
        self.assertGreater(hotspots[0]["lift"], 2.0)
        self.assertEqual(briefing["origin"]["geo_coverage"]["without_country"], 1)

    def test_timezone_corridor_and_geo_time_discrepancy(self) -> None:
        # Suspicious accounts claim US (approx UTC-6), but sleep 00:00-05:00 UTC (European schedule UTC+1)
        accounts = [
            _make_account(
                f"x:{i}",
                platform="x",
                bot_score=82.0,
                bot_type=BOT_TYPE_CRYPTO_SPAM,
                country="US",
                signals=["suspicious_url_or_scam_cta"],
            )
            for i in range(5)
        ]
        # Post heavily between 08:00 and 21:00 UTC, zero posts between 00:00 and 05:00 UTC
        posts = [
            _make_post(
                f"p{i}",
                f"x:{i % 5}",
                platform="x",
                target_context="hashtag:crypto",
                published_at=f"2026-05-01T{8 + (i % 14):02d}:15:00Z",
                lang="en",
                hashtags=["airdrop"],
                urls=["https://claim-usdt.xyz/drop"],
            )
            for i in range(20)
        ]
        briefing = build_dataset_intelligence(accounts, posts, [])
        tz = briefing["origin"]["timezone_profile"]
        self.assertFalse(tz["is_24_7_pattern"])
        self.assertIn("Europa", tz["plausible_corridor"])
        self.assertTrue(tz["geo_time_discrepancies"])
        self.assertIn("Geo-Zeit-Diskrepanz", tz["geo_time_discrepancies"][0])

    def test_24_7_bot_activity_detected(self) -> None:
        accounts = [
            _make_account(f"x:{i}", platform="x", bot_score=78.0, bot_type=BOT_TYPE_CAMPAIGN, signals=["no_sleep_window_24h"])
            for i in range(4)
        ]
        # Uniform posts across all 24 UTC hours
        posts = [
            _make_post(f"p{h}", f"x:{h % 4}", platform="x", published_at=f"2026-05-01T{h:02d}:00:00Z")
            for h in range(24)
        ]
        briefing = build_dataset_intelligence(accounts, posts, [])
        self.assertTrue(briefing["origin"]["timezone_profile"]["is_24_7_pattern"])
        self.assertIn("24/7", briefing["origin"]["timezone_profile"]["plausible_corridor"])

    def test_motives_targets_cohorts_campaigns_and_defanged_domains(self) -> None:
        accounts = [
            _make_account(
                "yt:1",
                bot_score=88.0,
                bot_type=BOT_TYPE_CRYPTO_SPAM,
                country="NG",
                signals=["suspicious_url_or_scam_cta", "unicode_obfuscation"],
                created_at="2026-04-10T10:00:00Z",
                age_days=10.0,
            ),
            _make_account(
                "yt:2",
                bot_score=84.0,
                bot_type=BOT_TYPE_CRYPTO_SPAM,
                country="NG",
                signals=["scam_reply_chain"],
                created_at="2026-04-12T10:00:00Z",
                age_days=8.0,
            ),
            _make_account(
                "yt:3",
                bot_score=76.0,
                bot_type=BOT_TYPE_CRYPTO_SPAM,
                country="DE",
                signals=["suspicious_url_or_scam_cta", "cross_target_coactivity"],
                created_at="2026-04-15T10:00:00Z",
                age_days=5.0,
            ),
            _make_account(
                "x:4",
                platform="x",
                bot_score=65.0,
                bot_type=BOT_TYPE_CLICKBAIT,
                country="US",
                signals=["hashtag_hijacking"],
                created_at="2025-11-01T10:00:00Z",
                age_days=180.0,
            ),
            _make_account(
                "yt:5",
                bot_score=55.0,
                bot_type=BOT_TYPE_CAMPAIGN,
                country="DE",
                signals=["text_cluster_coordination"],
                created_at="2026-04-20T10:00:00Z",
                age_days=12.0,
            ),
            _make_account("yt:org1", bot_score=5.0, country="DE"),
        ]
        posts = [
            _make_post(
                "p1",
                "yt:1",
                target_context="video:v1",
                lang="en",
                hashtags=["CryptoGiveaway"],
                urls=["https://www.bonus-claim.xyz/usdt"],
            ),
            _make_post(
                "p2",
                "yt:2",
                target_context="video:v1",
                lang="en",
                urls=["https://bonus-claim.xyz/wallet"],
            ),
            _make_post("p3", "yt:3", target_context="video:v1", lang="en"),
            _make_post("p4", "yt:3", target_context="video:v2", lang="en"),
            _make_post("p5", "yt:org1", target_context="video:v1", lang="de"),
        ]
        campaigns = [
            {
                "campaign_id": "camp_1",
                "platform": "youtube",
                "target_context": "video:v1",
                "account_ids": ["yt:1", "yt:2"],
                "account_count": 2,
                "avg_bot_score": 86.0,
            },
            {
                "campaign_id": "camp_2",
                "platform": "youtube",
                "target_context": "video:v2",
                "account_ids": ["yt:1", "yt:3"],
                "account_count": 2,
                "avg_bot_score": 82.0,
            },
        ]

        briefing = build_dataset_intelligence(
            accounts,
            posts,
            campaigns,
            context_labels={"video:v1": "Tagesschau: Wirtschaft (dQw4w9WgXcQ)", "video:v2": "Nachrichten (abcDEF12345)"},
        )
        goals = briefing["goals"]
        self.assertEqual(goals["dominant_motive"]["key"], "crypto_scam")
        self.assertEqual(goals["dominant_motive"]["count"], 3)
        self.assertEqual(goals["top_targets"][0]["target_context"], "video:v1")
        self.assertEqual(goals["top_targets"][0]["label"], "Tagesschau: Wirtschaft")
        self.assertEqual(goals["cross_target_accounts"], 1)
        self.assertEqual(goals["top_domains"][0]["domain"], "bonus-claim[.]xyz")
        self.assertTrue(goals["top_domains"][0]["is_suspicious_tld"])
        self.assertEqual(goals["top_hashtags"][0], ("#cryptogiveaway", 1))

        # Cohorts & Campaign geo
        self.assertTrue(briefing["origin"]["creation_cohorts"]["has_creation_burst"])
        self.assertEqual(briefing["origin"]["creation_cohorts"]["peak_month"], "2026-04")
        self.assertEqual(briefing["origin"]["campaign_geo_profiles"]["single_country_campaigns"], 1)
        self.assertEqual(briefing["origin"]["campaign_geo_profiles"]["multi_country_campaigns"], 1)
        self.assertEqual(briefing["origin"]["language_signals"]["unicode_obfuscation_accounts"], 1)
        self.assertGreater(briefing["origin"]["language_signals"]["foreign_language_share_pct"], 50.0)

        # Markdown export works and defangs domains
        md = render_intelligence_markdown(briefing, active_pills=["Plattform: Alle"])
        self.assertIn("bonus-claim[.]xyz", md)
        self.assertNotIn("https://bonus-claim.xyz", md)
        self.assertIn("Finanz-/Krypto-Scam & Phishing", md)

    def test_defang_domain_and_schemaless_url_host(self) -> None:
        from core.intelligence import extract_url_host

        self.assertEqual(defang_domain("www.Example.XYZ"), "example[.]xyz")
        self.assertEqual(defang_domain("bit.ly"), "bit[.]ly")
        self.assertEqual(extract_url_host("t.me/crypto_drop"), "t.me")
        self.assertEqual(extract_url_host("bit.ly/free-airdrop"), "bit.ly")
        self.assertEqual(extract_url_host("https://www.Example.XYZ:443/claim"), "example.xyz")
        self.assertEqual(extract_url_host("not_a_host"), "")

    def test_scoped_accounts_filter_excludes_unscoped_posts_from_targets(self) -> None:
        # Only yt:1 is in scoped accounts; post from yt:other must not inflate target account count
        accounts = [_make_account("yt:1", bot_score=80.0, bot_type=BOT_TYPE_CRYPTO_SPAM)]
        posts = [
            _make_post("p1", "yt:1", target_context="video:v1", urls=["t.me/scam_group"]),
            _make_post("p2", "yt:other", target_context="video:v1"),
        ]
        briefing = build_dataset_intelligence(accounts, posts, [])
        top_t = briefing["goals"]["top_targets"][0]
        self.assertEqual(top_t["accounts"], 1)
        self.assertEqual(top_t["bot_rate_pct"], 100.0)
        self.assertEqual(briefing["goals"]["top_domains"][0]["domain"], "t[.]me")
        self.assertTrue(briefing["goals"]["top_domains"][0]["is_suspicious_tld"])

    def test_midnight_quiet_window_ends_at_zero(self) -> None:
        accounts = [_make_account("x:1", platform="x", bot_score=75.0, bot_type=BOT_TYPE_CAMPAIGN)]
        # Posts only between 00:00 and 17:00 UTC -> quiet 6h window is 18:00-00:00 UTC (q_end == 0)
        posts = [
            _make_post(f"p{h}", "x:1", platform="x", published_at=f"2026-05-01T{h:02d}:10:00Z")
            for h in range(18)
        ]
        briefing = build_dataset_intelligence(accounts, posts, [])
        q_start, q_end = briefing["origin"]["timezone_profile"]["quiet_window_utc"]
        self.assertEqual((q_start, q_end), (18, 0))


if __name__ == "__main__":
    unittest.main()
