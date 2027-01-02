"""Unit tests for v0.0.5-alpha data quality, metadata backfill, political signals, and trends."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from analyzers.coordination_signals import (
    detect_cross_target_duplicates,
    flag_rapid_upload_swarms,
)
from analyzers.scorer import BotScorer
from core.constants import BOT_TYPE_CAMPAIGN
from core.intelligence import build_dataset_intelligence, render_intelligence_markdown
from core.text_signals import (
    classify_conflict_topic,
    detect_language,
    extract_hashtags,
    extract_topic_keywords,
    extract_urls,
    normalize_text_fingerprint,
)
from pipeline.normalizer import backfill_post_metadata, load_and_normalize_exports


class TestTextSignals(unittest.TestCase):
    def test_extract_hashtags_and_urls(self) -> None:
        text = (
            "Schaut mal #Ukraine #NATO #12345 hier: https://example.xyz/news "
            "und t.me/propaganda_chan sowie www.test-site.org/info."
        )
        self.assertEqual(extract_hashtags(text), ["Ukraine", "NATO"])
        urls = extract_urls(text)
        self.assertIn("https://example.xyz/news", urls)
        self.assertIn("t.me/propaganda_chan", urls)
        self.assertIn("www.test-site.org/info", urls)

    def test_detect_language_multilingual(self) -> None:
        self.assertEqual(detect_language("Das ist ein sehr wichtiger Kommentar über die Lage in Europa."), "de")
        self.assertEqual(detect_language("This is a coordinated campaign targeting news channels right now."), "en")
        self.assertEqual(detect_language("Это скоординированная информационная кампания в комментариях."), "ru")
        self.assertEqual(detect_language("Це важлива новина для України та Європи."), "uk")
        self.assertEqual(detect_language("هذه حملة منظمة في التعليقات"), "ar")
        self.assertIsNone(detect_language("ok"))

    def test_extract_topic_keywords_and_conflict_classification(self) -> None:
        texts = [
            "@user1 Die NATO Lieferungen für die Ukraine und Kiew sind entscheidend https://t.me/foo",
            "u/bot2 Mehr Unterstützung für Kiew und die Ukraine gegen Russland",
        ]
        kws = extract_topic_keywords(texts, top_n=4)
        self.assertIn("Ukraine", kws)
        self.assertIn("Kiew", kws)
        self.assertNotIn("user1", [k.lower() for k in kws])
        self.assertEqual(classify_conflict_topic("Tagesschau: Lage in Kiew", texts), "Ukraine / Russland")
        self.assertEqual(classify_conflict_topic("r/IsraelPalestine", ["Gaza Rafah IDF"]), "Nahost / Israel-Gaza")
        self.assertEqual(classify_conflict_topic("Press TV", ["Teheran Iran Revolutionsgarde"]), "Iran / Persischer Golf")
        self.assertEqual(classify_conflict_topic("TaiwanPlus", ["Taipei Taiwan China"]), "Taiwan / Indopazifik")
        self.assertEqual(
            classify_conflict_topic(
                "Tagesschau: Explosionen in Havanna nach US-Angriff auf Kuba",
                ["Die Ölblockade und die Kubakrise eskalieren weiter"],
            ),
            "USA / Kuba & Venezuela",
        )
        self.assertEqual(
            classify_conflict_topic("r/worldnews", ["US Congress debates Trump tariffs and War Powers"]),
            "US-Politik & Transatlantik",
        )
        self.assertEqual(
            classify_conflict_topic("Bundestag Debatte", ["CDU, SPD und AfD streiten über Schuldenbremse"]),
            "Deutschland & Europa",
        )
        # Crypto spam is modeled as Bot-Motive / Bot-Type, never as a geopolitical conflict topic
        self.assertEqual(
            classify_conflict_topic("Free Bitcoin Airdrop", ["Send ETH or BTC to claim your Solana payout"]),
            "Sonstiges",
        )

    def test_conflict_classification_avoids_substring_false_positives_and_normalizes_legacy(self) -> None:
        from core.text_signals import normalize_conflict_topic

        # Previously 'eth' matched whether/together/method and 'xi' matched exist/six/mexico
        self.assertEqual(
            classify_conflict_topic(
                "General discussion",
                ["Whether we work together on this method or ethics, six people exit Mexico next week."],
            ),
            "Sonstiges",
        )
        # News outlet title alone must not pull world news into Deutschland & Europa
        self.assertEqual(
            classify_conflict_topic("Tagesschau: Maduro in Caracas und Lage in Venezuela", []),
            "USA / Kuba & Venezuela",
        )
        self.assertEqual(normalize_conflict_topic("Iran"), "Iran / Persischer Golf")
        self.assertEqual(normalize_conflict_topic("Taiwan / China"), "Taiwan / Indopazifik")
        self.assertEqual(normalize_conflict_topic("Innenpolitik & Medien"), "Deutschland & Europa")
        self.assertEqual(normalize_conflict_topic("Krypto / Finanzen"), "Sonstiges")
        self.assertEqual(normalize_conflict_topic("Krypto & Finanz-Spam"), "Sonstiges")
        self.assertEqual(normalize_conflict_topic("USA / Kuba"), "USA / Kuba & Venezuela")

    def test_normalize_text_fingerprint_ignores_handles_and_urls(self) -> None:
        fp1 = normalize_text_fingerprint("@bot1 Genau dieselbe koordinierte Botschaft über das Thema! https://a.xyz/1")
        fp2 = normalize_text_fingerprint("@bot2 Genau dieselbe koordinierte Botschaft über das Thema https://b.xyz/2")
        self.assertIsNotNone(fp1)
        self.assertEqual(fp1, fp2)
        self.assertIsNone(normalize_text_fingerprint("Zu kurz!"))


class TestNormalizerAndBackfill(unittest.TestCase):
    def test_youtube_normalization_extracts_metadata_and_video_published_at(self) -> None:
        payload = {
            "video_id": "vid12345678",
            "fetched_at": "2026-12-26T12:00:00Z",
            "video_metadata": {
                "video_title": "Tagesschau: Ukraine-Gipfel",
                "video_published_at": "2026-12-26T10:00:00Z",
                "channel_id": "UCsource123",
                "channel_title": "tagesschau",
            },
            "channels": {
                "UCauthor1": {"title": "TestUser", "country": "DE", "publishedAt": "2026-12-20T00:00:00Z"}
            },
            "comments": [
                {
                    "comment_id": "c1",
                    "author_channel_id": "UCauthor1",
                    "author_display_name": "@user99999",
                    "text_original": "Das ist ein Kommentar über die #Ukraine mit Link t.me/channel123",
                    "published_at": "2026-12-26T10:01:30Z",
                    "like_count": 2,
                }
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "youtube_vid12345678.json"
            p.write_text(json.dumps(payload), encoding="utf-8")
            _accounts, posts, _ctxs, _ref = load_and_normalize_exports([p])

        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]["lang"], "de")
        self.assertEqual(posts[0]["hashtags"], ["Ukraine"])
        self.assertEqual(posts[0]["urls"], ["t.me/channel123"])
        self.assertEqual(posts[0]["raw_metadata"]["video_published_at"], "2026-12-26T10:00:00Z")

    def test_backfill_post_metadata_enriches_existing_posts_in_place(self) -> None:
        posts: list[dict[str, Any]] = [
            {
                "post_id": "youtube:c1",
                "text": "This is an English comment about #Gaza and https://example.top/news",
                "lang": None,
                "hashtags": [],
                "urls": [],
            }
        ]
        stats = backfill_post_metadata(posts)
        self.assertEqual(stats, {"lang": 1, "hashtags": 1, "urls": 1})
        self.assertEqual(posts[0]["lang"], "en")
        self.assertEqual(posts[0]["hashtags"], ["Gaza"])
        self.assertEqual(posts[0]["urls"], ["https://example.top/news"])


class TestPoliticalCoordinationSignals(unittest.TestCase):
    def test_cross_target_duplicates_and_edges(self) -> None:
        shared_text = "Immer wieder dieselbe koordinierte Talking-Point-Nachricht gegen den Sender."
        posts = [
            {"post_id": "p1", "platform": "youtube", "account_id": "yt:1", "target_context": "video:v1", "text": shared_text},
            {"post_id": "p2", "platform": "youtube", "account_id": "yt:2", "target_context": "video:v2", "text": shared_text},
            {"post_id": "p3", "platform": "youtube", "account_id": "yt:3", "target_context": "video:v1", "text": "Ganz normaler individueller Kommentar zur Sendung heute Abend."},
        ]
        per_acc, edges = detect_cross_target_duplicates(posts)
        self.assertTrue(per_acc["yt:1"]["in_cross_target_duplicate"])
        self.assertTrue(per_acc["yt:2"]["in_cross_target_duplicate"])
        self.assertNotIn("yt:3", per_acc)
        self.assertEqual(len(edges["youtube"]), 1)

    def test_rapid_upload_swarm_respects_organic_fp_guard(self) -> None:
        group = [
            {
                "post_id": f"p{i}",
                "account_id": f"yt:{i}",
                "published_at": f"2026-12-26T10:0{i}:00Z",
                "raw_metadata": {"video_published_at": "2026-12-26T10:00:00Z"},
            }
            for i in range(1, 5)
        ]
        account_features = {
            "yt:1": {"is_young_account": True},
            "yt:2": {"has_numeric_handle": True},
            "yt:3": {"yt_young_zero_video_hidden": True},
            "yt:4": {},  # established organic subscriber with zero risk cues
        }
        post_features = {
            f"p{i}": {"in_rapid_upload_swarm": False, "upload_lag_seconds": None}
            for i in range(1, 5)
        }
        flag_rapid_upload_swarms("youtube", group, account_features, post_features)
        self.assertTrue(post_features["p1"]["in_rapid_upload_swarm"])
        self.assertTrue(post_features["p2"]["in_rapid_upload_swarm"])
        self.assertTrue(post_features["p3"]["in_rapid_upload_swarm"])
        self.assertFalse(post_features["p4"]["in_rapid_upload_swarm"])

    def test_scorer_classifies_cross_target_duplicate_and_swarm_as_campaign(self) -> None:
        scorer = BotScorer()
        res = scorer.score_account(
            platform="youtube",
            account_behavior={
                "account_age_days": 10.0,
                "is_very_young_account": True,
                "in_cross_target_duplicate": True,
                "duplicate_target_count": 3,
                "duplicate_peer_count": 4,
                "in_rapid_upload_swarm": True,
            },
            account_posts_nlp=[],
        )
        self.assertGreaterEqual(res["bot_score"], 45.0)
        self.assertEqual(res["bot_type"], BOT_TYPE_CAMPAIGN)
        sig_names = {s["name"] for s in res["indicators"]["signals"]}
        self.assertIn("cross_target_duplicate", sig_names)
        self.assertIn("rapid_upload_swarm", sig_names)


class TestTrendsAndNarrativesIntelligence(unittest.TestCase):
    def test_daily_trends_conflict_breakdown_and_narratives(self) -> None:
        accounts = [
            {"account_id": "yt:b1", "platform": "youtube", "bot_score": 82.0, "bot_type": BOT_TYPE_CAMPAIGN, "indicators": {"signals": [{"name": "cross_target_duplicate"}]}},
            {"account_id": "yt:b2", "platform": "youtube", "bot_score": 78.0, "bot_type": BOT_TYPE_CAMPAIGN, "indicators": {"signals": [{"name": "rapid_upload_swarm"}]}},
            {"account_id": "yt:o1", "platform": "youtube", "bot_score": 5.0, "bot_type": "Unauffällig", "indicators": {"signals": []}},
        ]
        # Earlier 2 days mostly benign, recent 2 days mostly suspicious -> Steigend
        posts = (
            [
                {"post_id": f"d1_{i}", "account_id": "yt:o1", "platform": "youtube", "target_context": "video:v1", "published_at": "2026-12-20T12:00:00Z", "raw_metadata": {"video_title": "Tagesschau: Lage in der Ukraine"}}
                for i in range(4)
            ]
            + [
                {"post_id": f"d2_{i}", "account_id": "yt:o1", "platform": "youtube", "target_context": "video:v1", "published_at": "2026-12-21T12:00:00Z", "raw_metadata": {"video_title": "Tagesschau: Lage in der Ukraine"}}
                for i in range(4)
            ]
            + [
                {"post_id": f"d3_{i}", "account_id": "yt:b1", "platform": "youtube", "target_context": "video:v1", "published_at": "2026-12-22T12:00:00Z", "raw_metadata": {"video_title": "Tagesschau: Lage in der Ukraine"}}
                for i in range(4)
            ]
            + [
                {"post_id": f"d4_{i}", "account_id": "yt:b2", "platform": "youtube", "target_context": "video:v1", "published_at": "2026-12-23T12:00:00Z", "raw_metadata": {"video_title": "Tagesschau: Lage in der Ukraine"}}
                for i in range(4)
            ]
        )
        campaigns = [
            {
                "campaign_id": "yt:video:v1:camp_1",
                "platform": "youtube",
                "target_context": "video:v1",
                "account_ids": ["yt:b1", "yt:b2"],
                "account_count": 2,
                "post_count": 8,
                "avg_bot_score": 80.0,
                "coordination_signals": {
                    "topic_keywords": ["Ukraine", "NATO", "Kiew"],
                    "conflict_topic": "Ukraine / Russland",
                },
            }
        ]

        briefing = build_dataset_intelligence(accounts, posts, campaigns)
        self.assertEqual(briefing["trends"]["direction"], "Steigend")
        self.assertGreater(briefing["trends"]["delta_pp"], 50.0)
        self.assertEqual(briefing["narratives"]["dominant_conflict"]["topic"], "Ukraine / Russland")
        self.assertEqual(briefing["narratives"]["active_narratives"][0]["label"], "Ukraine · NATO · Kiew")

        md = render_intelligence_markdown(briefing)
        self.assertIn("Themenfelder, aktive Narrative & Verlauf", md)
        self.assertIn("Ukraine · NATO · Kiew", md)
        self.assertIn("Steigend", md)


if __name__ == "__main__":
    unittest.main()
