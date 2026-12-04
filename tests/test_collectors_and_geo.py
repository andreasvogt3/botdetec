"""Characterization tests for YouTube parser, X source/sample, DB helpers, and Geo normalization."""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from collectors.x_collector import generate_sample_x_data
from collectors.x_source import normalize_source, resolve_x_source
from collectors.youtube_collector import (
    _format_duration,
    _normalize_channel,
    _normalize_comment,
    _parse_iso8601_duration_seconds,
    parse_youtube_target,
)
from database.db_client import DatabaseClient, _ensure_sslmode
from ui.geo import build_country_stats_dataframe, extract_account_country, normalize_country_code


class TestYouTubeHelpers(unittest.TestCase):
    def test_parse_youtube_target_variants(self) -> None:
        self.assertEqual(parse_youtube_target("dQw4w9WgXcQ"), ("video_id", "dQw4w9WgXcQ"))
        self.assertEqual(
            parse_youtube_target("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=42"),
            ("video_id", "dQw4w9WgXcQ"),
        )
        self.assertEqual(parse_youtube_target("youtu.be/dQw4w9WgXcQ"), ("video_id", "dQw4w9WgXcQ"))
        self.assertEqual(
            parse_youtube_target("https://www.youtube.com/shorts/dQw4w9WgXcQ"),
            ("video_id", "dQw4w9WgXcQ"),
        )
        self.assertEqual(
            parse_youtube_target("https://www.youtube.com/live/dQw4w9WgXcQ"),
            ("video_id", "dQw4w9WgXcQ"),
        )
        self.assertEqual(parse_youtube_target("@Tagesschau"), ("handle", "@Tagesschau"))
        self.assertEqual(
            parse_youtube_target("youtube.com/@Tagesschau/videos"),
            ("handle", "@Tagesschau"),
        )
        ch_id = "UC1234567890123456789012"
        self.assertEqual(parse_youtube_target(ch_id), ("channel_id", ch_id))
        self.assertEqual(
            parse_youtube_target(f"https://www.youtube.com/channel/{ch_id}"),
            ("channel_id", ch_id),
        )
        with self.assertRaises(ValueError):
            parse_youtube_target("")
        with self.assertRaises(ValueError):
            parse_youtube_target("not a valid target!")

    def test_duration_parsing_and_formatting(self) -> None:
        self.assertEqual(_parse_iso8601_duration_seconds("PT3H55M55S"), 3 * 3600 + 55 * 60 + 55)
        self.assertEqual(_parse_iso8601_duration_seconds("PT45S"), 45)
        self.assertEqual(_parse_iso8601_duration_seconds("P1DT2H"), 86400 + 7200)
        self.assertIsNone(_parse_iso8601_duration_seconds("invalid"))
        self.assertEqual(_format_duration(None), "-")
        self.assertEqual(_format_duration(0), "Live/0s")
        self.assertEqual(_format_duration(45), "45s")
        self.assertEqual(_format_duration(125), "2m 05s")
        self.assertEqual(_format_duration(3660), "1h 01m")

    def test_normalize_comment_and_channel(self) -> None:
        comment = _normalize_comment(
            {
                "id": "c1",
                "snippet": {
                    "videoId": "dQw4w9WgXcQ",
                    "authorDisplayName": "@Alice",
                    "authorChannelId": {"value": "UC1234567890123456789012"},
                    "textOriginal": "Hallo Welt",
                    "likeCount": "7",
                    "publishedAt": "2026-05-01T10:00:00Z",
                },
            },
            video_id="dQw4w9WgXcQ",
            parent_id=None,
            is_reply=False,
            total_reply_count=2,
        )
        self.assertEqual(comment["like_count"], 7)
        self.assertEqual(comment["author_channel_id"], "UC1234567890123456789012")
        self.assertFalse(comment["is_reply"])

        ch = _normalize_channel(
            {
                "id": "UC1234567890123456789012",
                "snippet": {"title": "Alice", "country": "DE", "customUrl": "@alice"},
                "statistics": {"subscriberCount": "100", "hiddenSubscriberCount": False, "videoCount": "5"},
            }
        )
        self.assertEqual(ch["subscriberCount"], 100)
        self.assertEqual(ch["country"], "DE")

    def test_redact_api_key_masks_key_parameter(self) -> None:
        from collectors.youtube_collector import redact_api_key

        raw = (
            "<HttpError 403 when requesting "
            "https://youtube.googleapis.com/youtube/v3/channels?part=snippet&key=AIzaSySuperSecretKey123&alt=json>"
        )
        redacted = redact_api_key(raw)
        self.assertNotIn("AIzaSySuperSecretKey123", redacted)
        self.assertIn("key=***REDACTED***", redacted)

    def test_resolve_channel_uploads_handles_404_playlist_not_found(self) -> None:
        from unittest.mock import MagicMock

        from googleapiclient.errors import HttpError

        from collectors.youtube_collector import YouTubeCollector

        collector = YouTubeCollector.__new__(YouTubeCollector)
        collector.api_key = "AIzaSyFakeKey999"
        mock_yt = MagicMock()
        collector._youtube = mock_yt

        mock_yt.channels().list().execute.return_value = {
            "items": [
                {
                    "id": "UC_EMPTY_00000000000001",
                    "snippet": {"title": "Empty Channel"},
                    "contentDetails": {"relatedPlaylists": {"uploads": "UU_EMPTY_00000000000001"}},
                }
            ]
        }
        resp = MagicMock()
        resp.status = 404
        resp.reason = "Not Found"
        err = HttpError(
            resp,
            b'{"error": {"code": 404, "errors": [{"reason": "playlistNotFound"}]}}',
            uri="https://youtube.googleapis.com/youtube/v3/playlistItems?key=AIzaSyFakeKey999",
        )
        mock_yt.playlistItems().list().execute.side_effect = err

        with self.assertLogs("collectors.youtube_collector", level="WARNING") as logs:
            videos = collector._resolve_channel_uploads(
                kind="handle",
                value="@EmptyChan",
                target="@EmptyChan",
                max_videos=3,
                exclude_shorts=True,
                short_max_seconds=180,
            )
        self.assertEqual(videos, [])
        self.assertTrue(any("playlistNotFound" in m for m in logs.output))
        self.assertFalse(any("AIzaSyFakeKey999" in m for m in logs.output))

    def test_resolve_and_fetch_skips_shorts_and_disabled_comments_from_buffer(self) -> None:
        from unittest.mock import MagicMock

        from collectors.youtube_collector import YouTubeCollector

        collector = YouTubeCollector.__new__(YouTubeCollector)
        collector.api_key = "AIzaSyFakeKey999"
        mock_yt = MagicMock()
        collector._youtube = mock_yt

        mock_yt.channels().list().execute.return_value = {
            "items": [
                {
                    "id": "UC_NEWS_000000000000001",
                    "snippet": {"title": "News Channel"},
                    "contentDetails": {"relatedPlaylists": {"uploads": "UU_NEWS_000000000000001"}},
                }
            ]
        }
        mock_yt.playlistItems().list().execute.return_value = {
            "items": [
                {"snippet": {"title": "Short 1"}, "contentDetails": {"videoId": "vid_short_1"}},
                {"snippet": {"title": "Disabled 1"}, "contentDetails": {"videoId": "vid_disabled"}},
                {"snippet": {"title": "Good 1"}, "contentDetails": {"videoId": "vid_good_1"}},
                {"snippet": {"title": "Good 2"}, "contentDetails": {"videoId": "vid_good_2"}},
            ]
        }
        mock_yt.videos().list().execute.return_value = {
            "items": [
                {"id": "vid_short_1", "contentDetails": {"duration": "PT45S"}, "statistics": {"commentCount": "50"}},
                {"id": "vid_disabled", "contentDetails": {"duration": "PT12M"}, "statistics": {"viewCount": "1000"}},
                {"id": "vid_good_1", "contentDetails": {"duration": "PT10M"}, "statistics": {"commentCount": "120"}},
                {"id": "vid_good_2", "contentDetails": {"duration": "PT8M"}, "statistics": {"commentCount": "80"}},
            ]
        }

        videos = collector.resolve_target(
            "@NewsChannel",
            max_videos=2,
            exclude_shorts=True,
            skip_disabled_comments=True,
        )
        self.assertEqual([v["video_id"] for v in videos], ["vid_good_1", "vid_good_2"])

    def test_youtube_channel_spills_over_until_min_new_comments(self) -> None:
        from collectors.youtube_collector import fetch_youtube_channel_comments

        candidates = [
            {"video_id": "v1", "title": "V1", "comment_count": 100},
            {"video_id": "v2", "title": "V2", "comment_count": 10},
            {"video_id": "v3", "title": "V3", "comment_count": 0},   # skipped in overflow
            {"video_id": "v4", "title": "V4", "comment_count": 80},
            {"video_id": "v5", "title": "V5", "comment_count": 90},  # should not be reached
        ]
        # v1 returns 10 already-known comments; v2 returns 10 new; v4 returns 50 new -> hits 50!
        fake_payloads = {
            "v1": {"comments": [{"comment_id": f"old_{i}"} for i in range(10)]},
            "v2": {"comments": [{"comment_id": f"new_v2_{i}"} for i in range(10)]},
            "v4": {"comments": [{"comment_id": f"new_v4_{i}"} for i in range(50)]},
            "v5": {"comments": [{"comment_id": f"new_v5_{i}"} for i in range(50)]},
        }
        calls: list[tuple[str, int]] = []

        def _fake_fetch(
            video_id: str,
            max_comments: int = 100,
            known_comment_ids: set[str] | None = None,
        ) -> dict:
            calls.append((video_id, max_comments))
            return fake_payloads[video_id]

        with (
            patch("collectors.youtube_collector.resolve_youtube_target", return_value=candidates),
            patch("collectors.youtube_collector.fetch_youtube_data", side_effect=_fake_fetch),
        ):
            summary = fetch_youtube_channel_comments(
                channel_target="@DemoChan",
                max_videos=2,
                max_comments_per_video=100,
                run_analysis=False,
                exclude_shorts=True,
                min_new_comments=50,
                known_comment_ids={f"old_{i}" for i in range(10)},
            )

        # v1 + v2 only yielded 10 new comments -> skipped v3 (0 comments) -> fetched v4 with 50 -> stopped before v5
        self.assertEqual(calls, [("v1", 100), ("v2", 100), ("v4", 50)])
        self.assertEqual(summary["new_comments"], 60)
        self.assertEqual(len(summary["fetched_files"]), 3)

    def test_youtube_and_reddit_paginate_past_known_comments_on_repeat_scan(self) -> None:
        from unittest.mock import MagicMock

        from collectors.reddit_collector import ArcticShiftClient
        from collectors.youtube_collector import YouTubeCollector

        # 1) YouTube: page 1 has only already-known comments -> automatically fetches page 2 (older unseen)
        yt = YouTubeCollector.__new__(YouTubeCollector)
        yt.api_key = "AIzaFake"
        yt._youtube = MagicMock()
        yt._youtube.commentThreads().list().execute.side_effect = [
            {
                "items": [
                    {"snippet": {"topLevelComment": {"id": "c_old_1", "snippet": {"textOriginal": "old 1"}}}},
                    {"snippet": {"topLevelComment": {"id": "c_old_2", "snippet": {"textOriginal": "old 2"}}}},
                ],
                "nextPageToken": "PAGE_2",
            },
            {
                "items": [
                    {"snippet": {"topLevelComment": {"id": "c_older_3", "snippet": {"textOriginal": "older 3"}}}},
                    {"snippet": {"topLevelComment": {"id": "c_older_4", "snippet": {"textOriginal": "older 4"}}}},
                ],
            },
        ]
        yt_new = yt.fetch_video_comments(
            video_id="vid12345678",
            max_results=2,
            known_comment_ids={"c_old_1", "c_old_2"},
        )
        self.assertEqual([c["comment_id"] for c in yt_new], ["c_older_3", "c_older_4"])

        # 2) Reddit Arctic Shift: page 1 has only already-known comments -> walks back with `before` to page 2
        arctic = ArcticShiftClient()
        page1 = [{"id": f"r_old_{i}", "created_utc": 2000 - i} for i in range(50)]
        page2 = [{"id": f"r_older_{i}", "created_utc": 1000 - i} for i in range(5)]
        with patch.object(arctic, "_get_json", side_effect=[{"data": page1}, {"data": page2}]):
            rd_new = arctic._fetch_paginated_comments(
                {"subreddit": "ukraine"},
                max_comments=50,
                known_comment_ids={f"r_old_{i}" for i in range(50)},
                target_unseen=5,
            )
        self.assertEqual([r["id"] for r in rd_new], [f"r_older_{i}" for i in range(5)])



class TestXSourceAndSample(unittest.TestCase):
    def test_normalize_source_and_resolve(self) -> None:
        self.assertEqual(normalize_source(None), "auto")
        self.assertEqual(normalize_source("PLAYWRIGHT"), "playwright")
        with self.assertRaises(ValueError):
            normalize_source("unknown_source")

        with patch.dict(os.environ, {"X_BEARER_TOKEN": "", "X_DATA_SOURCE": "sample"}, clear=False):
            st = resolve_x_source(source="sample")
            self.assertEqual(st.resolved, "sample")
            self.assertEqual(st.label, "Demo-Fallback")

    def test_generate_sample_x_data_schema(self) -> None:
        payload = generate_sample_x_data("#KI", count=20)
        self.assertEqual(payload["hashtag"], "KI")
        self.assertEqual(payload["source"], "sample_fallback")
        self.assertEqual(len(payload["tweets"]), 20)
        self.assertTrue(payload["users"])


class TestGeoAndDbHelpers(unittest.TestCase):
    def test_geo_normalization_and_stats(self) -> None:
        self.assertEqual(normalize_country_code("de"), "DE")
        self.assertEqual(normalize_country_code("UK"), "GB")
        self.assertEqual(normalize_country_code("DEU"), "DE")
        self.assertEqual(normalize_country_code(None, "Lagos, Nigeria"), "NG")
        self.assertEqual(normalize_country_code(None, "Living in New York City"), "US")
        self.assertIsNone(normalize_country_code(None, "Planet Mars"))

        acc_de = {"bot_score": 80.0, "bot_type": "Krypto/Phishing-Spam", "profile_metadata": {"country": "DE"}}
        acc_none = {"bot_score": 10.0, "bot_type": "Unauffällig", "profile_metadata": {}}
        self.assertEqual(extract_account_country(acc_de), ("DE", "DEU", "Deutschland"))
        self.assertEqual(extract_account_country(acc_none), (None, None, "Unbekannt"))

        df, cov = build_country_stats_dataframe([acc_de, acc_none])
        self.assertEqual(len(df), 1)
        self.assertEqual(df.iloc[0]["ISO2"], "DE")
        self.assertEqual(cov, {"total": 2, "with_country": 1, "without_country": 1, "countries_count": 1})

    def test_db_helpers(self) -> None:
        url = _ensure_sslmode("postgresql://u:p@host/db")
        self.assertIn("sslmode=require", url)
        self.assertEqual(_ensure_sslmode("postgresql://u:p@host/db?sslmode=disable"), "postgresql://u:p@host/db?sslmode=disable")
        self.assertEqual(DatabaseClient._canonicalize_watchlist_target("x", "KI"), "#KI")
        self.assertEqual(
            DatabaseClient._canonicalize_watchlist_target("youtube", "https://youtube.com/@Tagesschau"),
            "@Tagesschau",
        )
        self.assertEqual(
            DatabaseClient._canonicalize_watchlist_target("reddit", "https://www.reddit.com/r/de/"),
            "r/de",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
