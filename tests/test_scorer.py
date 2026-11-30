"""Characterization unit tests for analyzers/scorer.py (weights, FP caps, bot types)."""

from __future__ import annotations

import unittest

from analyzers.scorer import (
    BOT_TYPE_BENIGN,
    BOT_TYPE_CAMPAIGN,
    BOT_TYPE_CLICKBAIT,
    BOT_TYPE_CRYPTO_SPAM,
    BOT_TYPE_ENGAGEMENT,
    BotScorer,
)


class TestBotScorerCharacterization(unittest.TestCase):
    def setUp(self) -> None:
        self.scorer = BotScorer()

    def test_benign_established_youtube_zero_video_viewer_dampened(self) -> None:
        res = self.scorer.score_account(
            platform="youtube",
            account_behavior={
                "account_age_days": 800.0,
                "zero_videos": True,
                "hidden_subscribers": True,
                "is_default_avatar": False,
            },
            account_posts_nlp=[],
        )
        # 10.0 raw * 0.35 organic dampening = 3.5, 0 strong signals
        self.assertEqual(res["bot_score"], 3.5)
        self.assertEqual(res["bot_type"], BOT_TYPE_BENIGN)
        self.assertTrue(res["indicators"]["established_organic_dampening"])
        self.assertFalse(res["indicators"]["false_positive_cap_applied"])
        self.assertEqual(res["indicators"]["strong_signal_count"], 0)

    def test_youtube_burner_channel_weak_signal_capped(self) -> None:
        res = self.scorer.score_account(
            platform="youtube",
            account_behavior={
                "account_age_days": 45.0,
                "yt_young_zero_video_hidden": True,
            },
            account_posts_nlp=[],
        )
        self.assertEqual(res["bot_score"], 12.0)
        self.assertEqual(res["bot_type"], BOT_TYPE_BENIGN)
        self.assertEqual(res["indicators"]["strong_signal_count"], 0)

    def test_single_strong_signal_capped_at_35(self) -> None:
        # 1 strong signal (suspicious URL = 22) + weak signals (yt_burner=12 + ml_anomaly=10) = 44 -> capped at 35
        res = self.scorer.score_account(
            platform="youtube",
            account_behavior={
                "account_age_days": 40.0,
                "yt_young_zero_video_hidden": True,
                "has_suspicious_url": True,
            },
            account_posts_nlp=[],
            ml_anomaly={"ml_anomaly_score": 88.0, "is_ml_anomaly": True, "cohort_size": 30},
        )
        self.assertEqual(res["indicators"]["strong_signal_count"], 1)
        self.assertEqual(res["indicators"]["raw_score"], 44.0)
        self.assertEqual(res["bot_score"], 35.0)
        self.assertTrue(res["indicators"]["false_positive_cap_applied"])
        self.assertEqual(res["bot_type"], BOT_TYPE_BENIGN)

    def test_two_strong_signals_capped_at_64(self) -> None:
        # 2 strong signals (22 + 18 = 40) + weak signals (12 + 10 = 22) + another? Wait:
        # Let's trigger raw > 64 with exactly 2 strong signals is impossible unless weak signals add >= 25.
        # On Reddit: low_karma_new (16 strong) + suspicious_url (22 strong) + auto_handle (10 weak) + default_avatar (8 weak) + ml_anomaly (10 weak) = 66 -> cap 64!
        res = self.scorer.score_account(
            platform="reddit",
            account_behavior={
                "account_age_days": 20.0,
                "reddit_low_karma_new": True,
                "reddit_total_karma": 2,
                "reddit_auto_handle": True,
                "is_default_avatar": True,
                "has_suspicious_url": True,
            },
            account_posts_nlp=[],
            ml_anomaly={"ml_anomaly_score": 90.0, "is_ml_anomaly": True, "cohort_size": 25},
        )
        self.assertEqual(res["indicators"]["strong_signal_count"], 2)
        self.assertEqual(res["indicators"]["raw_score"], 66.0)
        self.assertEqual(res["bot_score"], 64.0)
        self.assertTrue(res["indicators"]["false_positive_cap_applied"])
        self.assertEqual(res["bot_type"], BOT_TYPE_CLICKBAIT)

    def test_x_crypto_spam_bot_classification_and_exact_score(self) -> None:
        res = self.scorer.score_account(
            platform="x",
            account_behavior={
                "account_age_days": 3.0,
                "is_very_young_account": True,
                "has_numeric_handle": True,
                "trailing_digit_run": 6,
                "digit_ratio": 0.5,
                "is_default_avatar": True,
                "suspicious_follow_ratio": True,
                "follower_following_ratio": 0.001,
                "has_suspicious_url": True,
                "has_scam_cta": True,
                "in_sync_burst": True,
                "max_burst_peer_count": 4,
            },
            account_posts_nlp=[
                {
                    "hashtag_hijacking_score": 0.75,
                    "hashtag_heterogeneity": 0.65,
                    "hashtag_count": 7,
                    "target_hashtag_similarity": 0.05,
                    "cluster_id": "x:hashtag:KI:c0",
                    "cluster_account_count": 5,
                }
            ],
        )
        # 18 (very_young) + 14 (numeric) + 14 (avatar) + 16 (follow) + 18 (hijacking) + 10 (stuffing)
        # + 22 (url/cta) + 18 (cluster) + 14 (burst) = 144 -> clamped to 100.0
        self.assertEqual(res["indicators"]["raw_score"], 144.0)
        self.assertEqual(res["bot_score"], 100.0)
        self.assertEqual(res["bot_type"], BOT_TYPE_CRYPTO_SPAM)
        self.assertEqual(res["indicators"]["strong_signal_count"], 9)

    def test_engagement_farming_classification(self) -> None:
        res = self.scorer.score_account(
            platform="x",
            account_behavior={
                "account_age_days": 20.0,
                "is_young_account": True,
                "suspicious_follow_ratio": True,
                "follower_following_ratio": 0.01,
                "no_sleep_window_24h": True,
                "max_sleep_gap_hours": 1,
                "has_numeric_handle": True,
                "trailing_digit_run": 5,
                "digit_ratio": 0.4,
            },
            account_posts_nlp=[],
        )
        # 10 + 16 + 16 + 14 = 56.0
        self.assertEqual(res["bot_score"], 56.0)
        self.assertEqual(res["bot_type"], BOT_TYPE_ENGAGEMENT)

    def test_campaign_type_from_cluster_alone(self) -> None:
        res = self.scorer.score_account(
            platform="x",
            account_behavior={
                "account_age_days": 5.0,
                "is_very_young_account": True,
                "has_numeric_handle": True,
                "trailing_digit_run": 5,
                "digit_ratio": 0.5,
            },
            account_posts_nlp=[
                {"cluster_id": "x:hashtag:Test:c0", "cluster_account_count": 4}
            ],
        )
        # 18 + 14 + 18 = 50.0 -> 3 strong signals -> CAMPAIGN
        self.assertEqual(res["bot_score"], 50.0)
        self.assertEqual(res["bot_type"], BOT_TYPE_CAMPAIGN)

    def test_reddit_established_human_suppresses_weak_signals(self) -> None:
        res = self.scorer.score_account(
            platform="reddit",
            account_behavior={
                "account_age_days": 500.0,
                "reddit_auto_handle": True,
                "is_default_avatar": True,
                "reddit_established_human": True,
            },
            account_posts_nlp=[],
        )
        self.assertEqual(res["bot_score"], 0.0)
        self.assertEqual(res["indicators"]["signals"], [])
        self.assertEqual(res["indicators"]["reasons"], ["Keine auffälligen Bot-Indikatoren erkannt."])

    def test_public_wrapper_methods_compute_score_and_classify_bot_type(self) -> None:
        score = self.scorer.compute_score(
            nlp_features={"hashtag_hijacking_score": 0.6, "hashtag_count": 5, "hashtag_heterogeneity": 0.5},
            behavior_features={
                "platform": "x",
                "account_age_days": 2.0,
                "is_very_young_account": True,
                "has_suspicious_url": True,
            },
        )
        self.assertGreaterEqual(score, 60.0)

        classified = self.scorer.classify_bot_type(
            score=75.0,
            features={"strong_signal_count": 3, "has_unicode_obfuscation": True},
        )
        self.assertEqual(
            classified,
            {"is_bot": True, "bot_score": 75.0, "bot_type": BOT_TYPE_CLICKBAIT},
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
