"""Unit tests for the Reddit collector, parser, normalizer, and analyzer integration.

Run with:  python3 -m unittest tests.test_reddit_collector -v
"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from collectors.reddit_collector import generate_sample_reddit_data  # noqa: E402
from collectors.reddit_source import parse_reddit_target, resolve_reddit_source  # noqa: E402


class RedditTargetParserTest(unittest.TestCase):
    def test_subreddit_variants(self) -> None:
        self.assertEqual(parse_reddit_target("r/de"), ("subreddit", "de"))
        self.assertEqual(parse_reddit_target("/r/worldnews"), ("subreddit", "worldnews"))
        self.assertEqual(parse_reddit_target("de"), ("subreddit", "de"))
        self.assertEqual(parse_reddit_target("subreddit:AskReddit"), ("subreddit", "AskReddit"))
        self.assertEqual(
            parse_reddit_target("https://www.reddit.com/r/technology/hot/"),
            ("subreddit", "technology"),
        )

    def test_post_variants(self) -> None:
        self.assertEqual(
            parse_reddit_target("https://www.reddit.com/r/de/comments/1abc2de/titel_hier/"),
            ("post", "1abc2de"),
        )
        self.assertEqual(parse_reddit_target("https://redd.it/1abc2de"), ("post", "1abc2de"))
        self.assertEqual(parse_reddit_target("reddit_post:1ABC2DE"), ("post", "1abc2de"))

    def test_invalid_targets(self) -> None:
        with self.assertRaises(ValueError):
            parse_reddit_target("")
        with self.assertRaises(ValueError):
            parse_reddit_target("https://www.reddit.com/")


class RedditPipelineCompatibilityTest(unittest.TestCase):
    def setUp(self) -> None:
        self.payload = generate_sample_reddit_data("subreddit", "worldnews", max_comments=36, max_posts=3)
        self.tmp = tempfile.TemporaryDirectory()
        self.file = Path(self.tmp.name) / "reddit_sub_worldnews.json"
        self.file.write_text(json.dumps(self.payload, ensure_ascii=False), encoding="utf-8")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_distinct_subreddits_produce_distinct_accounts(self) -> None:
        other = generate_sample_reddit_data("subreddit", "technology", max_comments=36, max_posts=3)
        self.assertTrue(set(self.payload["users"]).isdisjoint(set(other["users"])))

    def test_inspect_data_compatible(self) -> None:
        from scripts.inspect_data import inspect_raw_file

        buf = io.StringIO()
        with redirect_stdout(buf):
            inspect_raw_file(self.file)
        out = buf.getvalue()
        self.assertIn("Reddit", out)
        self.assertIn("worldnews", out)

    def test_normalizer_behavior_scorer_and_network(self) -> None:
        from analyzers.behavior_features import BehaviorFeatureExtractor
        from analyzers.network_profiler import NetworkProfiler
        from analyzers.scorer import BotScorer
        from main import _load_and_normalize_exports

        accounts, posts, contexts, ref_time = _load_and_normalize_exports([self.file])
        self.assertEqual(contexts, ["subreddit:worldnews"])
        self.assertEqual(len(posts), 36)
        self.assertTrue(all(a["platform"] == "reddit" for a in accounts.values()))

        nlp_stub: dict[str, dict[str, object]] = {str(p["post_id"]): {} for p in posts}
        acc_beh, post_beh = BehaviorFeatureExtractor().analyze_dataset(
            accounts=accounts,
            posts=posts,
            nlp_by_post=nlp_stub,
            reference_time=ref_time,
        )
        for p in posts:
            p["behavior_metrics"] = post_beh.get(str(p["post_id"])) or {}

        scorer = BotScorer()
        bot_scores = []
        human_scores = []
        for aid, acc in accounts.items():
            scored = scorer.score_account(
                platform="reddit",
                account_behavior=acc_beh[aid],
                account_posts_nlp=[{}],
            )
            acc["bot_score"] = scored["bot_score"]
            acc["bot_type"] = scored["bot_type"]
            acc["indicators"] = scored["indicators"]
            if "_b" in aid:
                bot_scores.append(scored["bot_score"])
            else:
                human_scores.append(scored["bot_score"])

        self.assertTrue(bot_scores and human_scores)
        self.assertGreater(sum(bot_scores) / len(bot_scores), sum(human_scores) / len(human_scores))

        campaigns = NetworkProfiler().detect_campaigns(accounts=accounts, posts=posts)
        self.assertGreaterEqual(len(campaigns), 1)
        self.assertEqual(campaigns[0]["platform"], "reddit")

    def test_source_status_without_praw_import(self) -> None:
        status_sample = resolve_reddit_source(force_sample=True)
        self.assertEqual(status_sample.resolved, "sample")
        status_as = resolve_reddit_source(source="arctic_shift")
        self.assertEqual(status_as.resolved, "arctic_shift")
        self.assertEqual(status_as.label, "Arctic Shift (Live-API)")


class ArcticShiftParserTest(unittest.TestCase):
    """Offline unit tests for Arctic Shift JSON normalization (zero network access)."""

    def test_normalize_comment_and_user_from_arctic_shift(self) -> None:
        from collectors.reddit_collector import (
            normalize_arctic_shift_comment,
            normalize_arctic_shift_user,
        )

        raw_comment = {
            "id": "19tf9m0729k6c",
            "author": "IWant2rideMyBike",
            "author_fullname": "t2_aoqws457",
            "link_id": "t3_1y988by",
            "parent_id": "t1_19tf379pfk2g3",
            "subreddit": "de",
            "created_utc": 1796054625,
            "score": 14,
            "permalink": "/r/de/comments/1y988by/titel/19tf9m0729k6c/",
            "link_title": "Schwerlastrakete Diskussion",
            "body": "Guter Artikel dazu: https://example.org/test",
            "profile_img": "https://www.redditstatic.com/avatars/defaults/v2/avatar_default_3.png",
        }
        norm_c = normalize_arctic_shift_comment(raw_comment)
        self.assertIsNotNone(norm_c)
        assert norm_c is not None
        self.assertEqual(norm_c["comment_id"], "19tf9m0729k6c")
        self.assertEqual(norm_c["author_id"], "aoqws457")
        self.assertEqual(norm_c["post_id"], "1y988by")
        self.assertEqual(norm_c["parent_id"], "19tf379pfk2g3")
        self.assertTrue(norm_c["is_reply"])
        self.assertEqual(norm_c["post_title"], "Schwerlastrakete Diskussion")
        self.assertEqual(norm_c["urls"], ["https://example.org/test"])

        # Deleted / AutoModerator comments are skipped cleanly
        self.assertIsNone(normalize_arctic_shift_comment({**raw_comment, "body": "[removed]"}))
        self.assertIsNone(normalize_arctic_shift_comment({**raw_comment, "author": "AutoModerator"}))

        archive_entry = {
            "id": "aoqws457",
            "author": "IWant2rideMyBike",
            "_meta": {
                "earliest_comment_at": 1627393382,
                "earliest_post_at": 1635773262,
                "post_karma": 6090,
                "comment_karma": 58353,
                "total_karma": 64443,
                "num_posts": 67,
                "num_comments": 4620,
            },
        }
        norm_u = normalize_arctic_shift_user(
            author_id="aoqws457",
            username="IWant2rideMyBike",
            archive_entry=archive_entry,
            profile_img=str(raw_comment["profile_img"]),
            is_mod=False,
        )
        self.assertEqual(norm_u["username"], "IWant2rideMyBike")
        self.assertEqual(norm_u["total_karma"], 64443)
        self.assertEqual(norm_u["comment_karma"], 58353)
        self.assertTrue(norm_u["is_default_avatar"])
        self.assertTrue(norm_u["in_user_archive"])
        self.assertTrue(norm_u["created_at"].startswith("2021-07-27"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
