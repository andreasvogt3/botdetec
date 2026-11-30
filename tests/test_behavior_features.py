"""Characterization unit tests for analyzers/behavior_features.py."""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

from analyzers.behavior_features import (
    BehaviorFeatureExtractor,
    analyze_handle_pattern,
    analyze_urls_and_cta,
    detect_unicode_obfuscation,
    parse_iso_datetime,
)


class TestBehaviorHelpers(unittest.TestCase):
    def test_unicode_obfuscation_guards_cyrillic_and_zwj_emojis(self) -> None:
        # Pure Cyrillic is legitimate
        cyr = detect_unicode_obfuscation("Привет, это обычное сообщение на русском языке!")
        self.assertFalse(cyr["has_unicode_obfuscation"])

        # Compound emoji with ZWJ (U+200D) is legitimate
        emoji = detect_unicode_obfuscation("Keine Ahnung 🤷‍♀️ Familie 👨‍👩‍👧‍👦")
        self.assertFalse(emoji["has_unicode_obfuscation"])

        # Zero-width space inside word is flagged
        zwsp = detect_unicode_obfuscation("Claim your a\u200birdrop now!")
        self.assertTrue(zwsp["has_unicode_obfuscation"])
        self.assertEqual(zwsp["zero_width_count"], 1)

        # Mathematical fancy-font spam (>= 3 symbols) is flagged
        fancy = detect_unicode_obfuscation("𝐂𝐥𝐚𝐢𝐦 free tokens")
        self.assertTrue(fancy["has_unicode_obfuscation"])
        self.assertGreaterEqual(fancy["math_symbol_count"], 3)

        # Intra-word Latin+Cyrillic homoglyph is flagged ('a' Latin + 'о' Cyrillic)
        homoglyph = detect_unicode_obfuscation("Visit p\u0430ypal support")
        self.assertTrue(homoglyph["has_unicode_obfuscation"])
        self.assertEqual(len(homoglyph["mixed_script_words"]), 1)

    def test_handle_pattern_analysis(self) -> None:
        bot = analyze_handle_pattern("@wallet_41827365")
        self.assertTrue(bot["has_numeric_handle"])
        self.assertTrue(bot["matches_bot_prefix"])
        self.assertEqual(bot["trailing_digit_run"], 8)

        # Single-digit non-Latin handle must not false-positive
        human = analyze_handle_pattern("@BeispielNutzer_2")
        self.assertFalse(human["has_numeric_handle"])

        reddit_num = analyze_handle_pattern("u/Silent-Signal-84920")
        self.assertTrue(reddit_num["has_numeric_handle"])
        self.assertEqual(reddit_num["trailing_digit_run"], 5)

        empty = analyze_handle_pattern("")
        self.assertFalse(empty["has_numeric_handle"])

    def test_urls_and_cta_detection(self) -> None:
        res = analyze_urls_and_cta(
            "🔥 Instant airdrop! Connect wallet at https://claim-airdrop.xyz/now or https://bit.ly/abc",
            urls=["https://claim-airdrop.xyz/now"],
        )
        self.assertTrue(res["has_suspicious_url"])
        self.assertTrue(res["has_scam_cta"])
        self.assertEqual(res["url_count"], 2)
        self.assertTrue(any(r.startswith("shortlink:") for r in res["url_reasons"]))
        self.assertTrue(any(r.startswith("risky_tld:") for r in res["url_reasons"]))

        clean = analyze_urls_and_cta("Guter Artikel: https://www.heise.de/news/test.html", urls=[])
        self.assertFalse(clean["has_suspicious_url"])
        self.assertFalse(clean["has_scam_cta"])

    def test_extract_account_features_across_platforms(self) -> None:
        ext = BehaviorFeatureExtractor()
        ref = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

        x_feat = ext.extract_account_features(
            {
                "platform": "x",
                "handle": "@crypto_987654",
                "account_created_at": "2026-05-25T12:00:00Z",
                "followers_count": 2,
                "following_count": 1500,
                "is_default_avatar": True,
            },
            reference_time=ref,
        )
        self.assertEqual(x_feat["account_age_days"], 7.0)
        self.assertTrue(x_feat["is_very_young_account"])
        self.assertTrue(x_feat["suspicious_follow_ratio"])

        yt_feat = ext.extract_account_features(
            {
                "platform": "youtube",
                "handle": "@normalviewer",
                "account_created_at": "2026-05-01T12:00:00Z",
                "followers_count": 0,
                "media_count": 0,
                "hidden_subscribers": True,
            },
            reference_time=ref,
        )
        self.assertTrue(yt_feat["zero_videos"])
        self.assertTrue(yt_feat["yt_young_zero_video_hidden"])

        rd_sleeper = ext.extract_account_features(
            {
                "platform": "reddit",
                "handle": "u/Calm_Trader_4211",
                "account_created_at": "2025-01-01T00:00:00Z",
                "profile_metadata": {"link_karma": 2, "comment_karma": 3, "is_mod": False},
            },
            reference_time=ref,
        )
        self.assertTrue(rd_sleeper["reddit_auto_handle"])
        self.assertTrue(rd_sleeper["reddit_sleeper"])
        self.assertFalse(rd_sleeper["reddit_established_human"])

    def test_analyze_dataset_sync_burst_and_scam_reply_chain(self) -> None:
        ext = BehaviorFeatureExtractor(burst_window_seconds=60.0)
        ref = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
        accounts = {
            "youtube:a1": {"platform": "youtube", "handle": "@bot1", "account_created_at": "2026-05-30T00:00:00Z"},
            "youtube:a2": {"platform": "youtube", "handle": "@bot2", "account_created_at": "2026-05-30T00:00:00Z"},
            "youtube:a3": {"platform": "youtube", "handle": "@bot3", "account_created_at": "2026-05-30T00:00:00Z"},
        }
        posts = [
            {
                "post_id": "youtube:p1",
                "platform": "youtube",
                "account_id": "youtube:a1",
                "target_context": "video:vid1",
                "parent_post_id": "youtube:root",
                "is_reply": True,
                "text": "Instant airdrop https://claim-drop.xyz/1",
                "urls": ["https://claim-drop.xyz/1"],
                "hashtags": [],
                "published_at": "2026-06-01T10:00:00Z",
                "like_count": 0,
            },
            {
                "post_id": "youtube:p2",
                "platform": "youtube",
                "account_id": "youtube:a2",
                "target_context": "video:vid1",
                "parent_post_id": "youtube:root",
                "is_reply": True,
                "text": "Claim 500 USDT at https://claim-drop.xyz/2",
                "urls": ["https://claim-drop.xyz/2"],
                "hashtags": [],
                "published_at": "2026-06-01T10:00:15Z",
                "like_count": 1,
            },
            {
                "post_id": "youtube:p3",
                "platform": "youtube",
                "account_id": "youtube:a3",
                "target_context": "video:vid1",
                "parent_post_id": "youtube:root",
                "is_reply": True,
                "text": "Connect wallet https://claim-drop.xyz/3",
                "urls": ["https://claim-drop.xyz/3"],
                "hashtags": [],
                "published_at": "2026-06-01T10:00:30Z",
                "like_count": 2,
            },
        ]
        acc_feat, post_feat = ext.analyze_dataset(
            accounts=accounts,
            posts=posts,
            nlp_by_post={str(p["post_id"]): {} for p in posts},
            reference_time=ref,
        )
        for pid in ("youtube:p1", "youtube:p2", "youtube:p3"):
            self.assertTrue(post_feat[pid]["in_sync_burst"])
            self.assertEqual(post_feat[pid]["burst_peer_count"], 2)
            self.assertTrue(post_feat[pid]["in_scam_reply_chain"])
        for aid in accounts:
            self.assertTrue(acc_feat[aid]["in_sync_burst"])
            self.assertTrue(acc_feat[aid]["in_scam_reply_chain"])

    def test_parse_iso_datetime_variants(self) -> None:
        self.assertIsNone(parse_iso_datetime(None))
        self.assertIsNone(parse_iso_datetime("not-a-date"))
        dt = parse_iso_datetime("2026-03-01T10:00:00Z")
        assert dt is not None
        self.assertEqual(dt.tzinfo, timezone.utc)


if __name__ == "__main__":
    unittest.main(verbosity=2)
