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
