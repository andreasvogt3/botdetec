"""Unit tests for the Playwright SearchTimeline GraphQL parser (no browser / network needed).

Run with:  python -m unittest tests.test_x_scraper -v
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

from collectors.x_scraper import (  # noqa: E402
    build_payload,
    parse_search_timeline_payload,
    parse_x_datetime,
)

TWEET_FIELDS = {
    "tweet_id", "author_id", "text", "hashtags", "urls",
    "created_at", "lang", "public_metrics", "referenced_tweets",
}
USER_FIELDS = {
    "author_id", "username", "name", "created_at", "followers_count", "following_count",
    "tweet_count", "profile_image_url", "is_default_avatar", "description", "location", "verified",
}
METRIC_FIELDS = {"like_count", "retweet_count", "reply_count", "quote_count"}


def _legacy_user(rest_id, screen_name, name, created, followers, friends, statuses,
                 avatar, default_avatar=False, description="", location="", verified=False,
                 blue=False):
    return {
        "__typename": "User",
        "id": f"VXNlcjo{rest_id}",
        "rest_id": rest_id,
        "is_blue_verified": blue,
        "legacy": {
            "created_at": created,
            "default_profile_image": default_avatar,
            "description": description,
            "entities": {"description": {"urls": []}},
            "followers_count": followers,
            "friends_count": friends,
            "statuses_count": statuses,
            "location": location,
            "name": name,
            "screen_name": screen_name,
            "profile_image_url_https": avatar,
            "verified": verified,
        },
    }


def _tweet(rest_id, user, full_text, created, hashtags=(), urls=(), lang="de", likes=0,
           retweets=0, replies=0, quotes=0, views="0", reply_to=None, quoted=None, extra=None):
    tweet = {
        "__typename": "Tweet",
        "rest_id": rest_id,
        "core": {"user_results": {"result": user}},
        "views": {"count": views, "state": "EnabledWithCount"},
        "legacy": {
            "bookmark_count": 1,
            "created_at": created,
            "entities": {
                "hashtags": [{"indices": [0, 1], "text": h} for h in hashtags],
                "urls": [
                    {"display_url": u[8:30], "expanded_url": u, "url": "https://t.co/abc"}
                    for u in urls
                ],
                "user_mentions": [],
                "symbols": [],
            },
            "favorite_count": likes,
            "full_text": full_text,
            "id_str": rest_id,
            "lang": lang,
            "quote_count": quotes,
            "reply_count": replies,
            "retweet_count": retweets,
            "user_id_str": user["rest_id"],
        },
    }
    if reply_to:
        tweet["legacy"]["in_reply_to_status_id_str"] = reply_to
    if quoted:
        tweet["legacy"]["is_quote_status"] = True
        tweet["legacy"]["quoted_status_id_str"] = quoted
    if extra:
        tweet.update(extra)
    return tweet


def _item(entry_id, tweet_result):
    return {
        "entryId": entry_id,
        "sortIndex": "1",
        "content": {
            "entryType": "TimelineTimelineItem",
            "__typename": "TimelineTimelineItem",
            "itemContent": {
                "itemType": "TimelineTweet",
                "__typename": "TimelineTweet",
                "tweet_results": {"result": tweet_result},
                "tweetDisplayType": "Tweet",
            },
        },
    }


def build_mock_search_timeline() -> dict:
    """Realistic SearchTimeline response incl. visibility wrapper, tombstone, module and cursors."""
    alice = _legacy_user(
        "1450000000000000001", "lena_forsch", "Dr. Lena Hoffmann",
        "Wed Oct 10 20:19:24 +0000 2018", 8930, 620, 5140,
        "https://pbs.twimg.com/profile_images/1/photo_normal.jpg",
        description="Wissenschaftsjournalistin", location="Hamburg, Germany", verified=False,
    )
    # New-style user object: screen_name/created_at in "core", avatar & location as objects.
    bot = {
        "__typename": "User",
        "rest_id": "1860000000000000999",
        "is_blue_verified": True,
        "core": {
            "created_at": "Fri Nov 27 08:00:00 +0000 2026",
            "name": "ClaimNow93",
            "screen_name": "user_93847261",
        },
        "avatar": {
            "image_url": "https://abs.twimg.com/sticky/default_profile_images/default_profile_normal.png"
        },
        "location": {"location": "Lagos, Nigeria"},
        "legacy": {
            "default_profile_image": True,
            "description": "Web3 | Crypto | Daily Drops",
            "followers_count": 1,
            "friends_count": 1890,
            "statuses_count": 428,
        },
    }

    t1 = _tweet(
        "1995000000000000001", alice,
        "Spannende Diskussion zu #Ukraine heute https://t.co/abc",
        "Sat Nov 28 14:37:05 +0000 2026", hashtags=["Ukraine"],
        urls=["https://www.example.org/artikel"], likes=42, retweets=7, replies=3, quotes=1,
        views="1520", reply_to="1994999999999999999",
    )
    t2_inner = _tweet(
        "1995000000000000002", bot,
        "short text truncated…",
        "Sat Nov 28 14:38:00 +0000 2026",
        hashtags=["Ukraine", "Crypto", "Airdrop"], urls=["https://claim-airdrop-bonus.xyz/now"],
        lang="en", views="12", quoted="1994000000000000000",
        extra={
            "note_tweet": {
                "note_tweet_results": {
                    "result": {"text": "🚀 INSTANT AIRDROP LIVE! Claim 1500 USDT #Ukraine #Crypto #Airdrop"}
                }
            }
        },
    )
    t2 = {"__typename": "TweetWithVisibilityResults", "tweet": t2_inner, "limitedActionResults": {}}
    tombstone = {"__typename": "TweetTombstone", "tombstone": {"text": {"text": "This Post is unavailable."}}}
    retweet_inner = _tweet(
        "1994500000000000000", alice, "Original", "Fri Nov 27 10:00:00 +0000 2026",
        hashtags=["Ukraine"],
    )
    t3 = _tweet(
        "1995000000000000003", alice, "RT @lena_forsch: Original #Ukraine",
        "Sat Nov 28 14:39:30 +0000 2026", hashtags=["Ukraine"],
        extra={},
    )
    t3["legacy"]["retweeted_status_result"] = {"result": retweet_inner}

    return {
        "data": {
            "search_by_raw_query": {
                "search_timeline": {
                    "timeline": {
                        "instructions": [
                            {"type": "TimelineClearCache"},
                            {
                                "type": "TimelineAddEntries",
                                "entries": [
                                    _item("tweet-1995000000000000001", t1),
                                    _item("tweet-1995000000000000002", t2),
                                    _item("tweet-1995000000000000099", tombstone),
                                    {
                                        "entryId": "conversationthread-1",
                                        "content": {
                                            "entryType": "TimelineTimelineModule",
                                            "items": [
                                                {
                                                    "entryId": "conversationthread-1-tweet-3",
                                                    "item": {
                                                        "itemContent": {
                                                            "itemType": "TimelineTweet",
                                                            "tweet_results": {"result": t3},
                                                        }
                                                    },
                                                }
                                            ],
                                        },
                                    },
                                    {
                                        "entryId": "cursor-bottom-0",
                                        "content": {
                                            "entryType": "TimelineTimelineCursor",
                                            "value": "DAADDAABCgABGQ",
                                            "cursorType": "Bottom",
                                        },
                                    },
                                ],
                            },
                            {
                                "type": "TimelineReplaceEntry",
                                "entry_id_to_replace": "cursor-top-0",
                                "entry": {"content": {"cursorType": "Top", "value": "x"}},
                            },
                        ]
                    }
                }
            }
        }
    }


class SearchTimelineParserTest(unittest.TestCase):
    def setUp(self) -> None:
        self.payload = build_mock_search_timeline()
        self.tweets, self.users = parse_search_timeline_payload(self.payload)

    def test_extracts_tweets_and_skips_tombstones_and_inner_tweets(self) -> None:
        self.assertEqual(
            set(self.tweets),
            {"1995000000000000001", "1995000000000000002", "1995000000000000003"},
        )
        # Quoted/retweeted inner tweets are references, not separate search hits.
        self.assertNotIn("1994500000000000000", self.tweets)

    def test_all_nine_tweet_fields(self) -> None:
        for tweet in self.tweets.values():
            self.assertEqual(set(tweet), TWEET_FIELDS)
            self.assertTrue(METRIC_FIELDS.issubset(tweet["public_metrics"]))

        t1 = self.tweets["1995000000000000001"]
        self.assertEqual(t1["author_id"], "1450000000000000001")
        self.assertEqual(t1["hashtags"], ["Ukraine"])
        self.assertEqual(t1["urls"], ["https://www.example.org/artikel"])
        self.assertEqual(t1["created_at"], "2026-11-28T14:37:05+00:00")
        self.assertEqual(t1["lang"], "de")
        self.assertEqual(
            {k: t1["public_metrics"][k] for k in METRIC_FIELDS},
            {"like_count": 42, "retweet_count": 7, "reply_count": 3, "quote_count": 1},
        )
        self.assertEqual(t1["public_metrics"]["impression_count"], 1520)
        self.assertEqual(t1["referenced_tweets"], [{"type": "replied_to", "id": "1994999999999999999"}])

    def test_visibility_wrapper_note_tweet_and_quote(self) -> None:
        t2 = self.tweets["1995000000000000002"]
        self.assertTrue(t2["text"].startswith("🚀 INSTANT AIRDROP LIVE!"))
        self.assertEqual(t2["referenced_tweets"], [{"type": "quoted", "id": "1994000000000000000"}])
        self.assertEqual(t2["urls"], ["https://claim-airdrop-bonus.xyz/now"])

    def test_retweet_reference(self) -> None:
        t3 = self.tweets["1995000000000000003"]
        self.assertEqual(t3["referenced_tweets"], [{"type": "retweeted", "id": "1994500000000000000"}])

    def test_all_eleven_user_fields(self) -> None:
        self.assertEqual(set(self.users), {"1450000000000000001", "1860000000000000999"})
        for user in self.users.values():
            self.assertTrue(USER_FIELDS.issubset(user), USER_FIELDS - set(user))

        alice = self.users["1450000000000000001"]
        self.assertEqual(alice["username"], "lena_forsch")
        self.assertEqual(alice["created_at"], "2018-10-10T20:19:24+00:00")
        self.assertEqual((alice["followers_count"], alice["following_count"], alice["tweet_count"]), (8930, 620, 5140))
        self.assertFalse(alice["is_default_avatar"])
        self.assertFalse(alice["verified"])
        self.assertEqual(alice["location"], "Hamburg, Germany")

        bot = self.users["1860000000000000999"]
        self.assertEqual(bot["username"], "user_93847261")
        self.assertEqual(bot["name"], "ClaimNow93")
        self.assertEqual(bot["created_at"], "2026-11-27T08:00:00+00:00")
        self.assertTrue(bot["is_default_avatar"])
        self.assertTrue(bot["verified"])  # is_blue_verified
        self.assertIn("default_profile_images", bot["profile_image_url"])
        self.assertEqual(bot["location"], "Lagos, Nigeria")

    def test_accumulation_deduplicates(self) -> None:
        tweets, users = parse_search_timeline_payload(self.payload, dict(self.tweets), dict(self.users))
        self.assertEqual(len(tweets), 3)
        self.assertEqual(len(users), 2)

    def test_modern_split_core_legacy_profile_bio_user_all_12_fields(self) -> None:
        from collectors.x_scraper import normalize_graphql_user

        raw_user = {
            "__typename": "User",
            "rest_id": "1900000000000000777",
            "is_blue_verified": False,
            "core": {
                "screen_name": "osint_analyst",
                "name": "OSINT Analyst",
                "created_at": "Tue Mar 15 09:30:00 +0000 2022",
            },
            "avatar": {
                "image_url": "https://pbs.twimg.com/profile_images/777/avatar_normal.jpg",
            },
            "location": {"location": "Berlin, Germany"},
            "verification": {"verified": True},
            "profile_bio": {
                "description": "Open-source research https://t.co/xyz",
                "entities": {
                    "description": {
                        "urls": [{"url": "https://t.co/xyz", "expanded_url": "https://osint.example.org"}]
                    }
                },
            },
            "legacy": {
                "default_profile_image": False,
                "normal_followers_count": 4820,
                "friends_count": 310,
                "statuses_count": 1950,
            },
        }
        user = normalize_graphql_user(raw_user)
        self.assertIsNotNone(user)
        assert user is not None
        self.assertEqual(set(user), USER_FIELDS)
        self.assertEqual(len(user), 12)
        self.assertEqual(user["author_id"], "1900000000000000777")
        self.assertEqual(user["username"], "osint_analyst")
        self.assertEqual(user["name"], "OSINT Analyst")
        self.assertEqual(user["created_at"], "2022-03-15T09:30:00+00:00")
        self.assertEqual(user["followers_count"], 4820)
        self.assertEqual(user["following_count"], 310)
        self.assertEqual(user["tweet_count"], 1950)
        self.assertEqual(user["profile_image_url"], "https://pbs.twimg.com/profile_images/777/avatar_normal.jpg")
        self.assertFalse(user["is_default_avatar"])
        self.assertEqual(user["description"], "Open-source research https://osint.example.org")
        self.assertEqual(user["location"], "Berlin, Germany")
        self.assertTrue(user["verified"])

    def test_parse_x_datetime(self) -> None:
        self.assertEqual(parse_x_datetime("Sat Nov 28 14:37:05 +0000 2026"), "2026-11-28T14:37:05+00:00")
        self.assertEqual(parse_x_datetime("2026-11-28T14:37:05.000Z"), "2026-11-28T14:37:05+00:00")
        self.assertIsNone(parse_x_datetime(None))
        self.assertIsNone(parse_x_datetime("kein datum"))


class PipelineCompatibilityTest(unittest.TestCase):
    """The scraper export must work with scripts/inspect_data.py, main.py and analyzers/."""

    def setUp(self) -> None:
        tweets, users = parse_search_timeline_payload(build_mock_search_timeline())
        self.payload = build_payload("#Ukraine", tweets.values(), users, {"collector": "test"})
        self.tmp = tempfile.TemporaryDirectory()
        self.file = Path(self.tmp.name) / "x_Ukraine.json"
        self.file.write_text(json.dumps(self.payload, ensure_ascii=False), encoding="utf-8")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_payload_metadata(self) -> None:
        self.assertEqual(self.payload["hashtag"], "Ukraine")
        self.assertEqual(self.payload["source"], "playwright_scraper")
        self.assertIn("fetched_at", self.payload)
        self.assertIsInstance(self.payload["users"], dict)

    def test_inspect_data_compatible(self) -> None:
        from scripts.inspect_data import inspect_raw_file

        buf = io.StringIO()
        with redirect_stdout(buf):
            inspect_raw_file(self.file)
        out = buf.getvalue()
        self.assertIn("playwright_scraper", out)
        self.assertIn("lena_forsch", out)

    def test_main_normalizer_and_analyzers_compatible(self) -> None:
        from main import _load_and_normalize_exports

        accounts, posts, contexts, ref_time = _load_and_normalize_exports([self.file])
        self.assertEqual(len(posts), 3)
        self.assertEqual(len(accounts), 2)
        self.assertEqual(contexts, ["hashtag:Ukraine"])
        bot_acc = next(a for a in accounts.values() if "1860000000000000999" in str(a))
        self.assertEqual(bot_acc["platform"], "x")
        self.assertEqual(bot_acc["profile_metadata"]["country"], "NG")
        self.assertEqual(bot_acc["profile_metadata"]["source"], "playwright_scraper")

        # Behavior features + scoring (NLP embeddings stubbed to keep the test model-free).
        from analyzers.behavior_features import BehaviorFeatureExtractor
        from analyzers.scorer import BotScorer

        nlp_stub: dict[str, dict[str, object]] = {str(p["post_id"]): {} for p in posts}
        acc_beh, _post_beh = BehaviorFeatureExtractor().analyze_dataset(
            accounts=accounts, posts=posts, nlp_by_post=nlp_stub, reference_time=ref_time
        )
        self.assertEqual(set(acc_beh), set(accounts))
        scorer = BotScorer()
        scores = {
            aid: scorer.score_account(platform="x", account_behavior=acc_beh[aid], account_posts_nlp=[{}])
            for aid in accounts
        }
        bot_aid = next(aid for aid in accounts if "1860000000000000999" in aid)
        human_aid = next(aid for aid in accounts if aid != bot_aid)
        self.assertGreater(scores[bot_aid]["bot_score"], scores[human_aid]["bot_score"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
