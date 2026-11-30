"""Unit tests for the cross-platform comparison engine (YouTube, X, Reddit).

Run with:  python3 -m unittest tests.test_comparison -v
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ui.comparison import build_comparison_entities, build_comparison_summary_df  # noqa: E402


def _extract_yt_channel(post):
    if post.get("platform") != "youtube":
        return None
    meta = post.get("raw_metadata") or {}
    return meta.get("source_channel_handle") or meta.get("source_channel_title")


class CrossPlatformComparisonTest(unittest.TestCase):
    def setUp(self) -> None:
        self.accounts = {
            "youtube:c1": {"account_id": "youtube:c1", "platform": "youtube", "bot_score": 82.0, "bot_type": "Krypto/Phishing-Spam", "profile_metadata": {"country": "DE"}},
            "youtube:c2": {"account_id": "youtube:c2", "platform": "youtube", "bot_score": 10.0, "bot_type": "Unauffällig", "profile_metadata": {"country": "DE"}},
            "x:u1": {"account_id": "x:u1", "platform": "x", "bot_score": 76.0, "bot_type": "Krypto/Phishing-Spam", "profile_metadata": {"country": "RU"}},
            "reddit:r1": {"account_id": "reddit:r1", "platform": "reddit", "bot_score": 72.0, "bot_type": "Krypto/Phishing-Spam", "profile_metadata": {}},
            "reddit:r2": {"account_id": "reddit:r2", "platform": "reddit", "bot_score": 8.0, "bot_type": "Unauffällig", "profile_metadata": {}},
        }
        self.posts = [
            {
                "post_id": "youtube:p1", "platform": "youtube", "account_id": "youtube:c1",
                "target_context": "video:aaaaaaaaaaa",
                "raw_metadata": {"source_channel_handle": "@KanalAlpha", "video_title": "Erstes Video"},
            },
            {
                "post_id": "youtube:p2", "platform": "youtube", "account_id": "youtube:c2",
                "target_context": "video:bbbbbbbbbbb",
                "raw_metadata": {"source_channel_handle": "@KanalAlpha", "video_title": "Zweites Video"},
            },
            {
                "post_id": "x:t1", "platform": "x", "account_id": "x:u1",
                "target_context": "hashtag:Ukraine",
                "raw_metadata": {"hashtag": "#Ukraine"},
            },
            {
                "post_id": "reddit:cm1", "platform": "reddit", "account_id": "reddit:r1",
                "target_context": "subreddit:worldnews",
                "raw_metadata": {"subreddit": "r/worldnews", "post_id": "rdpost1", "post_title": "Breaking News Thread"},
            },
            {
                "post_id": "reddit:cm2", "platform": "reddit", "account_id": "reddit:r2",
                "target_context": "reddit_post:rdpost2",
                "raw_metadata": {"subreddit": "r/worldnews", "post_id": "rdpost2", "post_title": "Second Discussion Thread"},
            },
        ]
        self.context_labels = {
            "video:aaaaaaaaaaa": "YT · Erstes Video (aaaaaaaaaaa)",
            "video:bbbbbbbbbbb": "YT · Zweites Video (bbbbbbbbbbb)",
            "hashtag:Ukraine": "X · #Ukraine",
            "subreddit:worldnews": "RD · r/worldnews",
            "reddit_post:rdpost2": "RD · Second Discussion Thread",
        }
        self.campaigns = [
            {"campaign_id": "c1", "platform": "reddit", "target_context": "subreddit:worldnews"},
            {"campaign_id": "c2", "platform": "x", "target_context": "hashtag:Ukraine"},
        ]

    def test_channels_subreddits_and_hashtags_mode(self) -> None:
        ordered, data = build_comparison_entities(
            self.posts, self.accounts, self.campaigns, self.context_labels,
            _extract_yt_channel, entity_mode="Kanäle, Subreddits & Hashtags",
        )
        # Expect 3 comparable top-level containers: 1 YT channel (2 videos merged), 1 Reddit subreddit (2 threads merged), 1 X hashtag
        self.assertEqual(set(ordered), {"channel:@KanalAlpha", "subreddit:worldnews", "hashtag:Ukraine"})
        self.assertEqual(data["channel:@KanalAlpha"]["platform"], "YouTube")
        self.assertEqual(len(data["channel:@KanalAlpha"]["posts"]), 2)
        self.assertEqual(data["subreddit:worldnews"]["label"], "RD · r/worldnews")
        self.assertEqual(len(data["subreddit:worldnews"]["posts"]), 2)
        self.assertEqual(data["hashtag:Ukraine"]["platform"], "X")

        df = build_comparison_summary_df(ordered, data)
        self.assertEqual(len(df), 3)

    def test_videos_and_reddit_posts_mode(self) -> None:
        ordered, data = build_comparison_entities(
            self.posts, self.accounts, self.campaigns, self.context_labels,
            _extract_yt_channel, entity_mode="Videos & Reddit-Posts",
        )
        # Expect 2 YouTube videos + 2 individual Reddit threads; NO X hashtags
        self.assertEqual(
            set(ordered),
            {"video:aaaaaaaaaaa", "video:bbbbbbbbbbb", "reddit_post:rdpost1", "reddit_post:rdpost2"},
        )
        self.assertEqual(data["video:aaaaaaaaaaa"]["label"], "YT · Erstes Video")
        self.assertEqual(data["reddit_post:rdpost1"]["label"], "RD · Breaking News Thread")
        self.assertEqual(data["reddit_post:rdpost2"]["label"], "RD · Second Discussion Thread")

    def test_platforms_mode(self) -> None:
        ordered, data = build_comparison_entities(
            self.posts, self.accounts, self.campaigns, self.context_labels,
            _extract_yt_channel, entity_mode="Plattformen",
        )
        self.assertEqual(set(ordered), {"platform:youtube", "platform:x", "platform:reddit"})
        self.assertEqual(data["platform:reddit"]["label"], "Reddit")


if __name__ == "__main__":
    unittest.main(verbosity=2)
