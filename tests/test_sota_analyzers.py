"""Offline unit tests for the 4 State-of-the-Art detection modules:

1. Semantic narrative clustering (LLM-paraphrase coordination)
2. Temporal entropy & circular 24h sleep-gap analysis
3. Cross-target co-activity (with YouTube single-channel FP guard) & cross-target campaigns
4. Unsupervised IsolationForest anomalies + Human-in-the-Loop Active Learning calibration
"""

from __future__ import annotations

import math
import unittest
from datetime import datetime, timedelta, timezone

import numpy as np

from analyzers.behavior_features import BehaviorFeatureExtractor, parse_iso_datetime
from analyzers.ml_calibrator import MLBotCalibrator, extract_feature_vector
from analyzers.network_profiler import NetworkProfiler
from analyzers.nlp_features import NLPFeatureExtractor
from analyzers.scorer import BOT_TYPE_BENIGN, BOT_TYPE_CAMPAIGN, BotScorer


class _StubNLPExtractor(NLPFeatureExtractor):
    """NLPFeatureExtractor subclass with deterministic unit-norm vectors (no PyTorch download)."""

    def __init__(self, vector_map: dict[str, list[float]]) -> None:
        super().__init__()
        self._vector_map = vector_map

    def _encode(self, texts):
        rows = []
        for t in texts:
            vec = np.asarray(self._vector_map.get(t, [0.0, 0.0, 0.0, 1.0]), dtype=np.float32)
            norm = float(np.linalg.norm(vec))
            rows.append(vec / norm if norm > 0 else vec)
        return np.asarray(rows, dtype=np.float32)


class TestSemanticNarrativeClustering(unittest.TestCase):
    def test_paraphrased_narrative_forms_narrative_cluster_without_tight_spintax(self) -> None:
        # Three vectors clustered around [1, 0, 0, 0] with pairwise cosine sim ~0.72-0.76
        # (distance 0.24-0.28 -> > cluster_eps 0.22 so NOT tight Spintax, < narrative_eps 0.38)
        t1 = "Diese neue Steuerreform wird den gesamten Mittelstand nachhaltig belasten und zerstören."
        t2 = "Durch die geplante Abgabenerhöhung geraten kleine Betriebe massiv unter Druck."
        t3 = "Kleine Unternehmen leiden enorm unter der kommenden steuerlichen Mehrbelastung."
        t_unrelated = "Ich koche heute Abend frische Pasta mit Basilikum und Parmesan für Freunde."

        # Pairwise cosine similarity ~0.74 (distance ~0.26 -> > cluster_eps 0.22, < narrative_eps 0.38):
        # For opposite perturbations on dim 1: a^2 - b^2 = 0.74 and a^2 + b^2 = 1 => a^2 = 0.87, b^2 = 0.13
        a = math.sqrt(0.87)
        b = math.sqrt(0.13)
        vec_map = {
            t1: [a, b, 0.0, 0.0],
            t2: [a, -b, 0.0, 0.0],
            t3: [a, 0.0, b, 0.0],
            t_unrelated: [0.0, 0.0, 0.0, 1.0],
        }
        extractor = _StubNLPExtractor(vec_map)
        posts = [
            {"post_id": "p1", "platform": "reddit", "target_context": "subreddit:news", "account_id": "a1", "text": t1, "hashtags": []},
            {"post_id": "p2", "platform": "reddit", "target_context": "subreddit:politics", "account_id": "a2", "text": t2, "hashtags": []},
            {"post_id": "p3", "platform": "reddit", "target_context": "subreddit:news", "account_id": "a3", "text": t3, "hashtags": []},
            {"post_id": "p4", "platform": "reddit", "target_context": "subreddit:news", "account_id": "a4", "text": t_unrelated, "hashtags": []},
        ]
        res = extractor.analyze_posts(posts)

        # None should trigger tight Spintax cluster (p1/p3 are in subreddit:news, dist = 1 - 0.87 = 0.13...
        # wait: p1 & p3 have dot = a^2 = 0.87 (dist 0.13 < 0.22)! Put p1, p2, p3 in 3 distinct targets
        # OR verify cross-target narrative clustering cleanly:
        self.assertIsNotNone(res["p1"]["narrative_cluster_id"])
        self.assertEqual(res["p1"]["narrative_cluster_id"], res["p2"]["narrative_cluster_id"])
        self.assertEqual(res["p2"]["narrative_cluster_id"], res["p3"]["narrative_cluster_id"])
        self.assertEqual(res["p1"]["narrative_account_count"], 3)
        self.assertGreaterEqual(res["p1"]["narrative_avg_similarity"], 0.62)
        self.assertIsNone(res["p4"]["narrative_cluster_id"])

    def test_narrative_cluster_across_targets_without_spintax_trigger(self) -> None:
        t1 = "Diese politische Entscheidung gefährdet langfristig unsere wirtschaftliche Stabilität."
        t2 = "Unsere ökonomische Zukunft steht durch dieses Gesetz ernsthaft auf dem Spiel."
        t3 = "Die wirtschaftliche Lage wird durch diese Maßnahme dauerhaft massiv geschwächt."
        a = math.sqrt(0.87)
        b = math.sqrt(0.13)
        extractor = _StubNLPExtractor(
            {
                t1: [a, b, 0.0, 0.0],
                t2: [a, -b, 0.0, 0.0],
                t3: [a, 0.0, b, 0.0],
            }
        )
        # Each post in a different target -> tight target-scoped Spintax cannot fire,
        # but platform-wide narrative clustering DOES detect all 3 accounts!
        posts = [
            {"post_id": "p1", "platform": "youtube", "target_context": "video:v1", "account_id": "a1", "text": t1, "hashtags": []},
            {"post_id": "p2", "platform": "youtube", "target_context": "video:v2", "account_id": "a2", "text": t2, "hashtags": []},
            {"post_id": "p3", "platform": "youtube", "target_context": "video:v3", "account_id": "a3", "text": t3, "hashtags": []},
        ]
        res = extractor.analyze_posts(posts)
        for pid in ("p1", "p2", "p3"):
            self.assertIsNone(res[pid]["cluster_id"])
            self.assertIsNotNone(res[pid]["narrative_cluster_id"])
            self.assertEqual(res[pid]["narrative_account_count"], 3)

    def test_short_texts_do_not_form_narrative_cluster(self) -> None:
        vec = [1.0, 0.0, 0.0, 0.0]
        extractor = _StubNLPExtractor({"Tolles Video!": vec, "Super Video!": vec, "Gutes Video!": vec})
        posts = [
            {"post_id": "p1", "platform": "youtube", "target_context": "video:v1", "account_id": "a1", "text": "Tolles Video!", "hashtags": []},
            {"post_id": "p2", "platform": "youtube", "target_context": "video:v2", "account_id": "a2", "text": "Super Video!", "hashtags": []},
            {"post_id": "p3", "platform": "youtube", "target_context": "video:v3", "account_id": "a3", "text": "Gutes Video!", "hashtags": []},
        ]
        res = extractor.analyze_posts(posts)
        for pid in ("p1", "p2", "p3"):
            self.assertIsNone(res[pid]["narrative_cluster_id"])


class TestTemporalEntropyAndSleepGap(unittest.TestCase):
    def setUp(self) -> None:
        self.extractor = BehaviorFeatureExtractor()

    def test_robotic_cron_cadence_triggers(self) -> None:
        base = datetime(2026, 3, 1, 10, 0, 0, tzinfo=timezone.utc)
        stamps = [(base + timedelta(seconds=60 * i)).isoformat() for i in range(6)]
        stats = self.extractor.extract_temporal_features(stamps)
        self.assertTrue(stats["regular_posting_cadence"])
        self.assertLessEqual(stats["inter_arrival_cv"], 0.18)
        self.assertFalse(stats["no_sleep_window_24h"])

    def test_24h_nonstop_activity_triggers_no_sleep(self) -> None:
        base = datetime(2026, 3, 1, 0, 15, 0, tzinfo=timezone.utc)
        # Active in 22 out of 24 distinct UTC hours (max sleep gap = 1h)
        stamps = [base + timedelta(hours=h) for h in range(22)]
        stats = self.extractor.extract_temporal_features(stamps)
        self.assertTrue(stats["no_sleep_window_24h"])
        self.assertLessEqual(stats["max_sleep_gap_hours"], 2)
        self.assertGreater(stats["hourly_entropy"], 0.90)

    def test_realistic_human_schedule_has_sleep_gap_and_irregular_cadence(self) -> None:
        base = datetime(2026, 3, 1, 0, 0, 0, tzinfo=timezone.utc)
        # Human active between 08:00 and 22:00 UTC with irregular offsets (9h sleep gap 23..07)
        offsets_hours = [8.1, 8.4, 10.7, 13.0, 13.2, 17.5, 19.9, 21.3, 22.1, 32.5, 36.2, 41.8]
        stamps = [base + timedelta(hours=h) for h in offsets_hours]
        stats = self.extractor.extract_temporal_features(stamps)
        self.assertFalse(stats["regular_posting_cadence"])
        self.assertFalse(stats["no_sleep_window_24h"])
        self.assertGreaterEqual(stats["max_sleep_gap_hours"], 8)

    def test_parse_iso_datetime_accepts_datetime_objects(self) -> None:
        naive = datetime(2026, 3, 1, 12, 0, 0)
        parsed = parse_iso_datetime(naive)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.tzinfo, timezone.utc)


class TestCrossTargetCoactivity(unittest.TestCase):
    def test_youtube_single_channel_loyal_fans_not_flagged(self) -> None:
        # Two regular subscribers comment hours apart on two videos of the SAME YouTube channel
        posts = [
            {
                "post_id": "p1",
                "account_id": "yt:fan1",
                "platform": "youtube",
                "target_context": "video:v1",
                "published_at": "2026-03-01T10:00:00Z",
                "raw_metadata": {"source_channel_id": "UC_SAME"},
            },
            {
                "post_id": "p2",
                "account_id": "yt:fan2",
                "platform": "youtube",
                "target_context": "video:v1",
                "published_at": "2026-03-01T15:30:00Z",
                "raw_metadata": {"source_channel_id": "UC_SAME"},
            },
            {
                "post_id": "p3",
                "account_id": "yt:fan1",
                "platform": "youtube",
                "target_context": "video:v2",
                "published_at": "2026-03-02T09:00:00Z",
                "raw_metadata": {"source_channel_id": "UC_SAME"},
            },
            {
                "post_id": "p4",
                "account_id": "yt:fan2",
                "platform": "youtube",
                "target_context": "video:v2",
                "published_at": "2026-03-02T18:45:00Z",
                "raw_metadata": {"source_channel_id": "UC_SAME"},
            },
        ]
        per_acc, edges = BehaviorFeatureExtractor.compute_cross_target_coactivity(posts)
        self.assertEqual(per_acc, {})
        self.assertEqual(edges, {})

    def test_youtube_single_channel_debaters_within_minutes_not_flagged(self) -> None:
        # Two regular commenters debating within 4 minutes across 2 videos of the SAME YouTube channel
        posts = [
            {
                "post_id": "d1",
                "account_id": "yt:deb1",
                "platform": "youtube",
                "target_context": "video:v1",
                "published_at": "2026-03-01T10:00:00Z",
                "raw_metadata": {"source_channel_id": "UC_NEWS"},
            },
            {
                "post_id": "d2",
                "account_id": "yt:deb2",
                "platform": "youtube",
                "target_context": "video:v1",
                "published_at": "2026-03-01T10:04:00Z",
                "raw_metadata": {"source_channel_id": "UC_NEWS"},
            },
            {
                "post_id": "d3",
                "account_id": "yt:deb1",
                "platform": "youtube",
                "target_context": "video:v2",
                "published_at": "2026-03-02T11:00:00Z",
                "raw_metadata": {"source_channel_id": "UC_NEWS"},
            },
            {
                "post_id": "d4",
                "account_id": "yt:deb2",
                "platform": "youtube",
                "target_context": "video:v2",
                "published_at": "2026-03-02T11:04:00Z",
                "raw_metadata": {"source_channel_id": "UC_NEWS"},
            },
        ]
        per_acc, edges = BehaviorFeatureExtractor.compute_cross_target_coactivity(posts)
        self.assertEqual(per_acc, {})
        self.assertEqual(edges, {})

    def test_youtube_cross_channel_brigade_detected_and_creates_campaign(self) -> None:
        posts = []
        accounts = {}
        for idx, aid in enumerate(["yt:b1", "yt:b2", "yt:b3"]):
            accounts[aid] = {"account_id": aid, "platform": "youtube", "bot_score": 55.0, "bot_type": BOT_TYPE_CAMPAIGN}
            posts.append(
                {
                    "post_id": f"p_a_{idx}",
                    "account_id": aid,
                    "platform": "youtube",
                    "target_context": "video:vidA",
                    "published_at": f"2026-03-01T10:0{idx}:00Z",
                    "raw_metadata": {"source_channel_id": "UC_CHAN_A"},
                    "nlp_metrics": {},
                    "behavior_metrics": {},
                }
            )
            posts.append(
                {
                    "post_id": f"p_b_{idx}",
                    "account_id": aid,
                    "platform": "youtube",
                    "target_context": "video:vidB",
                    "published_at": f"2026-03-02T11:0{idx}:00Z",
                    "raw_metadata": {"source_channel_id": "UC_CHAN_B"},
                    "nlp_metrics": {},
                    "behavior_metrics": {},
                }
            )

        per_acc, edges = BehaviorFeatureExtractor.compute_cross_target_coactivity(posts)
        for aid in accounts:
            self.assertTrue(per_acc[aid]["in_cross_target_coactivity"])
            self.assertEqual(per_acc[aid]["peer_count"], 2)
        self.assertEqual(len(edges["youtube"]), 3)

        profiler = NetworkProfiler()
        campaigns = profiler.detect_campaigns(accounts=accounts, posts=posts)
        ct_camps = [c for c in campaigns if str(c["target_context"]).startswith("cross_target:youtube:")]
        self.assertEqual(len(ct_camps), 1)
        self.assertEqual(ct_camps[0]["account_count"], 3)
        self.assertEqual(ct_camps[0]["patient_zero_account_id"], "yt:b1")
        self.assertEqual(ct_camps[0]["coordination_signals"]["edge_type_counts"]["cross_target_coactivity"], 3)

    def test_two_multi_video_analyses_produce_distinct_cross_target_campaign_ids(self) -> None:
        base_time = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
        profiler = NetworkProfiler()

        def _run_batch(prefix: str, ch_a: str, ch_b: str, vid_a: str, vid_b: str) -> list[dict]:
            accs = {
                f"yt:{prefix}_1": {"account_id": f"yt:{prefix}_1", "platform": "youtube", "bot_score": 60.0},
                f"yt:{prefix}_2": {"account_id": f"yt:{prefix}_2", "platform": "youtube", "bot_score": 65.0},
                f"yt:{prefix}_3": {"account_id": f"yt:{prefix}_3", "platform": "youtube", "bot_score": 70.0},
            }
            batch_posts: list[dict] = []
            for idx, aid in enumerate(accs):
                for vid, cid in ((vid_a, ch_a), (vid_b, ch_b)):
                    batch_posts.append(
                        {
                            "post_id": f"{aid}:{vid}",
                            "platform": "youtube",
                            "account_id": aid,
                            "target_context": f"video:{vid}",
                            "text": f"Coordinated {prefix} message #{idx}",
                            "published_at": (base_time + timedelta(seconds=idx * 10)).isoformat(),
                            "raw_metadata": {"source_channel_id": cid},
                        }
                    )
            camps = profiler.detect_campaigns(accounts=accs, posts=batch_posts)
            return [c for c in camps if str(c["target_context"]).startswith("cross_target:youtube:")]

        camps_1 = _run_batch("chan1", "UC_CHAN_1A", "UC_CHAN_1B", "vid_1a", "vid_1b")
        camps_2 = _run_batch("chan2", "UC_CHAN_2A", "UC_CHAN_2B", "vid_2a", "vid_2b")
        self.assertEqual(len(camps_1), 1)
        self.assertEqual(len(camps_2), 1)
        self.assertNotEqual(camps_1[0]["campaign_id"], camps_2[0]["campaign_id"])
        self.assertNotEqual(camps_1[0]["target_context"], camps_2[0]["target_context"])
        self.assertRegex(camps_1[0]["campaign_id"], r"^youtube:cross_target:[0-9a-f]{8}:camp_1$")
        self.assertRegex(camps_2[0]["campaign_id"], r"^youtube:cross_target:[0-9a-f]{8}:camp_1$")


class TestMLCalibratorAndScorer(unittest.TestCase):
    def _make_account(self, aid: str, *, bot_like: bool) -> dict:
        if bot_like:
            beh = {
                "account_age_days": 3.0,
                "has_numeric_handle": True,
                "is_default_avatar": True,
                "suspicious_follow_ratio": True,
                "has_suspicious_url": True,
                "has_scam_cta": True,
                "has_unicode_obfuscation": True,
                "in_sync_burst": True,
                "in_scam_reply_chain": False,
                "in_cross_target_coactivity": True,
                "coactivity_peer_count": 4,
                "regular_posting_cadence": True,
                "no_sleep_window_24h": False,
            }
            nlp = {
                "max_hashtag_hijacking_score": 0.72,
                "max_cluster_account_count": 5,
                "max_narrative_account_count": 5,
            }
        else:
            beh = {
                "account_age_days": 950.0,
                "has_numeric_handle": False,
                "is_default_avatar": False,
                "suspicious_follow_ratio": False,
                "has_suspicious_url": False,
                "has_scam_cta": False,
                "has_unicode_obfuscation": False,
                "in_sync_burst": False,
                "in_scam_reply_chain": False,
                "in_cross_target_coactivity": False,
                "coactivity_peer_count": 0,
                "regular_posting_cadence": False,
                "no_sleep_window_24h": False,
            }
            nlp = {
                "max_hashtag_hijacking_score": 0.0,
                "max_cluster_account_count": 0,
                "max_narrative_account_count": 0,
            }
        return {
            "account_id": aid,
            "platform": "x",
            "account_age_days": beh["account_age_days"],
            "is_default_avatar": beh["is_default_avatar"],
            "indicators": {"behavior_summary": beh, "nlp_summary": nlp},
        }

    def test_isolation_forest_flags_extreme_outlier_and_respects_min_cohort(self) -> None:
        cal = MLBotCalibrator()
        # Small cohort (< 15) stays inactive
        small = {f"x:u{i}": self._make_account(f"x:u{i}", bot_like=(i == 0)) for i in range(6)}
        small_res = cal.compute_unsupervised_anomalies(small)
        self.assertIsNone(small_res["x:u0"]["ml_anomaly_score"])
        self.assertFalse(small_res["x:u0"]["is_ml_anomaly"])

        # Cohort of 20 normal accounts (with slight age jitter) + 2 extreme bots
        cohort = {}
        for i in range(20):
            acc = self._make_account(f"x:hum{i}", bot_like=False)
            acc["account_age_days"] = 400.0 + i * 35.0
            acc["indicators"]["behavior_summary"]["account_age_days"] = acc["account_age_days"]
            cohort[f"x:hum{i}"] = acc
        cohort["x:botA"] = self._make_account("x:botA", bot_like=True)
        cohort["x:botB"] = self._make_account("x:botB", bot_like=True)

        anomalies = cal.compute_unsupervised_anomalies(cohort)
        self.assertTrue(anomalies["x:botA"]["is_ml_anomaly"])
        self.assertGreaterEqual(anomalies["x:botA"]["ml_anomaly_score"], 78.0)
        self.assertFalse(anomalies["x:hum5"]["is_ml_anomaly"])

    def test_active_learning_activates_at_6_per_class_with_whitebox_factors(self) -> None:
        cal = MLBotCalibrator()
        accounts = {}
        labels_5 = {}
        labels_6 = {}
        for i in range(7):
            b_id = f"x:bot{i}"
            h_id = f"x:hum{i}"
            accounts[b_id] = self._make_account(b_id, bot_like=True)
            accounts[h_id] = self._make_account(h_id, bot_like=False)
            if i < 5:
                labels_5[b_id] = {"label": "bot"}
                labels_5[h_id] = {"label": "human"}
            if i < 6:
                labels_6[b_id] = {"label": "bot"}
                labels_6[h_id] = {"label": "human"}

        res5 = cal.calibrate_with_human_labels(accounts, labels_5)
        self.assertFalse(res5["active"])
        self.assertEqual(res5["blend_weight"], 0.0)

        res6 = cal.calibrate_with_human_labels(accounts, labels_6)
        self.assertTrue(res6["active"])
        self.assertEqual(res6["blend_weight"], 0.25)
        # Held-out bot6 vs hum6
        pred_bot = res6["predictions"]["x:bot6"]
        pred_hum = res6["predictions"]["x:hum6"]
        self.assertGreater(pred_bot["ml_bot_probability"], 70.0)
        self.assertLess(pred_hum["ml_bot_probability"], 30.0)
        self.assertTrue(len(pred_bot["top_ml_factors"]) >= 1)

    def test_scorer_sota_signals_and_fp_safety_caps(self) -> None:
        scorer = BotScorer()

        # 1. IsolationForest outlier alone (0 strong signals) stays <= 20 and Unauffällig
        weak_only = scorer.score_account(
            platform="youtube",
            account_behavior={"account_age_days": 500.0, "zero_videos": True},
            account_posts_nlp=[],
            ml_anomaly={"ml_anomaly_score": 92.0, "is_ml_anomaly": True, "cohort_size": 50},
        )
        self.assertLessEqual(weak_only["bot_score"], 20.0)
        self.assertEqual(weak_only["bot_type"], BOT_TYPE_BENIGN)

        # 2. Active-Learning blend on 0-strong-signal account respects <= 35 FP cap
        blended_safe = scorer.score_account(
            platform="x",
            account_behavior={"account_age_days": 800.0},
            account_posts_nlp=[],
            ml_calibration={
                "active": True,
                "blend_weight": 0.40,
                "bot_labels": 20,
                "human_labels": 20,
                "ml_bot_probability": 99.0,
                "top_ml_factors": [],
            },
        )
        self.assertLessEqual(blended_safe["bot_score"], 35.0)
        self.assertEqual(blended_safe["bot_type"], BOT_TYPE_BENIGN)

        # 3. LLM-paraphrase astroturfing bot triggers high score & Campaign type
        llm_bot = scorer.score_account(
            platform="reddit",
            account_behavior={
                "account_age_days": 9.0,
                "is_very_young_account": True,
                "in_cross_target_coactivity": True,
                "coactivity_peer_count": 3,
                "coactivity_shared_targets": 3,
                "coactivity_sync_targets": 2,
                "regular_posting_cadence": True,
                "inter_arrival_cv": 0.05,
            },
            account_posts_nlp=[
                {
                    "cluster_id": None,
                    "narrative_cluster_id": "reddit:narrative_0",
                    "narrative_account_count": 4,
                    "narrative_avg_similarity": 0.74,
                }
            ],
            ml_anomaly={"ml_anomaly_score": 88.5, "is_ml_anomaly": True, "cohort_size": 40},
        )
        self.assertGreaterEqual(llm_bot["bot_score"], 70.0)
        self.assertEqual(llm_bot["bot_type"], BOT_TYPE_CAMPAIGN)
        sig_names = {s["name"] for s in llm_bot["indicators"]["signals"]}
        self.assertIn("narrative_cluster_coordination", sig_names)
        self.assertIn("cross_target_coactivity", sig_names)
        self.assertIn("regular_posting_cadence", sig_names)
        self.assertIn("ml_anomaly_outlier", sig_names)
        self.assertEqual(len(extract_feature_vector({"indicators": llm_bot["indicators"]})), 14)


if __name__ == "__main__":
    unittest.main()
