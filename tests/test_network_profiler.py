"""Characterization tests for NetworkProfiler (single-target) and NLPFeatureExtractor (X semantics & Spintax)."""

from __future__ import annotations

import unittest

import numpy as np

from analyzers.network_profiler import NetworkProfiler
from analyzers.nlp_features import NLPFeatureExtractor
from analyzers.scorer import BOT_TYPE_CRYPTO_SPAM


class _StubNLP(NLPFeatureExtractor):
    def __init__(self, vectors: dict[str, list[float]]) -> None:
        super().__init__()
        self._vectors = vectors

    def _encode(self, texts):
        rows = []
        for t in texts:
            vec = np.asarray(self._vectors.get(t, [0.0, 0.0, 1.0]), dtype=np.float32)
            norm = float(np.linalg.norm(vec))
            rows.append(vec / norm if norm > 0 else vec)
        return np.asarray(rows, dtype=np.float32)


class TestNetworkProfilerSingleTarget(unittest.TestCase):
    def test_single_target_cluster_and_burst_campaign_with_patient_zero(self) -> None:
        accounts = {
            "x:b1": {"account_id": "x:b1", "platform": "x", "bot_score": 85.0, "bot_type": BOT_TYPE_CRYPTO_SPAM},
            "x:b2": {"account_id": "x:b2", "platform": "x", "bot_score": 80.0, "bot_type": BOT_TYPE_CRYPTO_SPAM},
            "x:b3": {"account_id": "x:b3", "platform": "x", "bot_score": 75.0, "bot_type": BOT_TYPE_CRYPTO_SPAM},
            "x:hum": {"account_id": "x:hum", "platform": "x", "bot_score": 10.0, "bot_type": "Unauffällig"},
        }
        posts = [
            {
                "post_id": "x:p2",
                "platform": "x",
                "platform_post_id": "p2",
                "account_id": "x:b2",
                "target_context": "hashtag:KI",
                "published_at": "2026-05-01T10:00:20Z",
                "cluster_id": "x:hashtag:KI:c0",
                "hashtags": ["KI", "Crypto", "BTC"],
                "nlp_metrics": {},
                "behavior_metrics": {"has_suspicious_url": True, "suspicious_urls": ["https://drop.xyz"]},
            },
            {
                "post_id": "x:p1",
                "platform": "x",
                "platform_post_id": "p1",
                "account_id": "x:b1",
                "target_context": "hashtag:KI",
                "published_at": "2026-05-01T10:00:05Z",
                "cluster_id": "x:hashtag:KI:c0",
                "hashtags": ["KI", "Crypto", "BTC"],
                "nlp_metrics": {},
                "behavior_metrics": {"has_suspicious_url": True, "suspicious_urls": ["https://drop.xyz"]},
            },
            {
                "post_id": "x:p3",
                "platform": "x",
                "platform_post_id": "p3",
                "account_id": "x:b3",
                "target_context": "hashtag:KI",
                "published_at": "2026-05-01T10:00:35Z",
                "cluster_id": "x:hashtag:KI:c0",
                "hashtags": ["KI", "Crypto"],
                "nlp_metrics": {},
                "behavior_metrics": {"has_suspicious_url": True, "suspicious_urls": ["https://drop.xyz"]},
            },
            {
                "post_id": "x:ph",
                "platform": "x",
                "platform_post_id": "ph",
                "account_id": "x:hum",
                "target_context": "hashtag:KI",
                "published_at": "2026-05-01T10:00:01Z",
                "cluster_id": "x:hashtag:KI:c0",  # Human below 45.0 must NOT be linked!
                "hashtags": ["KI", "Crypto"],
                "nlp_metrics": {},
                "behavior_metrics": {},
            },
        ]
        campaigns = NetworkProfiler().detect_campaigns(accounts=accounts, posts=posts)
        self.assertEqual(len(campaigns), 1)
        camp = campaigns[0]
        self.assertEqual(camp["campaign_id"], "x:hashtag:KI:camp_1")
        self.assertEqual(camp["account_ids"], ["x:b1", "x:b2", "x:b3"])
        self.assertEqual(camp["patient_zero_account_id"], "x:b1")
        self.assertEqual(camp["campaign_type"], BOT_TYPE_CRYPTO_SPAM)
        self.assertEqual(camp["avg_bot_score"], 80.0)
        sig = camp["coordination_signals"]
        self.assertEqual(sig["edge_counts"], sig["edge_type_counts"])
        self.assertEqual(sig["edge_count"], 3)
        self.assertEqual(sig["graph_density"], 1.0)
        self.assertEqual(sig["burst_span_seconds"], 30.0)
        self.assertEqual(sig["shared_suspicious_urls"], ["https://drop.xyz"])

    def test_youtube_reply_chain_links_parent_author(self) -> None:
        accounts = {
            "youtube:parent": {"account_id": "youtube:parent", "platform": "youtube", "bot_score": 60.0, "bot_type": BOT_TYPE_CRYPTO_SPAM},
            "youtube:shill": {"account_id": "youtube:shill", "platform": "youtube", "bot_score": 70.0, "bot_type": BOT_TYPE_CRYPTO_SPAM},
        }
        posts = [
            {
                "post_id": "youtube:c_root",
                "platform": "youtube",
                "platform_post_id": "c_root",
                "account_id": "youtube:parent",
                "target_context": "video:v1",
                "is_reply": False,
                "parent_post_id": None,
                "published_at": "2026-05-01T12:00:00Z",
                "nlp_metrics": {},
                "behavior_metrics": {},
            },
            {
                "post_id": "youtube:c_rep",
                "platform": "youtube",
                "platform_post_id": "c_rep",
                "account_id": "youtube:shill",
                "target_context": "video:v1",
                "is_reply": True,
                "parent_post_id": "c_root",
                "published_at": "2026-05-01T12:01:00Z",
                "nlp_metrics": {},
                "behavior_metrics": {"in_scam_reply_chain": True},
            },
        ]
        campaigns = NetworkProfiler().detect_campaigns(accounts=accounts, posts=posts)
        self.assertEqual(len(campaigns), 1)
        self.assertEqual(campaigns[0]["patient_zero_account_id"], "youtube:parent")
        self.assertEqual(
            campaigns[0]["coordination_signals"]["edge_counts"].get("youtube_reply_chain"),
            1,
        )


class TestNLPHashtagSemanticsAndSpintax(unittest.TestCase):
    def test_x_hashtag_hijacking_and_tight_spintax_cluster(self) -> None:
        # Target hashtag "KI" orthogonal to off-topic crypto spam body; diverse hashtags orthogonal to each other
        vectors = {
            "KI": [1.0, 0.0, 0.0],
            "Crypto": [0.0, 1.0, 0.0],
            "Football": [0.0, 0.0, 1.0],
            "Music": [-1.0, 0.0, 0.0],
            "Claim instant airdrop bonus now": [0.0, 1.0, 0.0],
            "Claim instant airdrop bonus today": [0.0, 0.99, 0.14],
        }
        nlp = _StubNLP(vectors)
        posts = [
            {
                "post_id": "x:1",
                "platform": "x",
                "account_id": "x:a1",
                "target_context": "hashtag:KI",
                "text": "Claim instant airdrop bonus now #KI #Crypto #Football #Music",
                "hashtags": ["KI", "Crypto", "Football", "Music"],
            },
            {
                "post_id": "x:2",
                "platform": "x",
                "account_id": "x:a2",
                "target_context": "hashtag:KI",
                "text": "Claim instant airdrop bonus today #KI #Crypto #Football #Music",
                "hashtags": ["KI", "Crypto", "Football", "Music"],
            },
        ]
        res = nlp.analyze_posts(posts)
        self.assertGreater(res["x:1"]["hashtag_hijacking_score"], 0.65)
        self.assertEqual(res["x:1"]["hashtag_count"], 4)
        self.assertIsNotNone(res["x:1"]["cluster_id"])
        self.assertEqual(res["x:1"]["cluster_id"], res["x:2"]["cluster_id"])
        self.assertEqual(res["x:1"]["cluster_account_count"], 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
