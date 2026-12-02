"""Characterization tests for main.py normalizer/CLI parser and pure app.py helpers."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import app
import main


class TestMainNormalizerAndParser(unittest.TestCase):
    def test_load_and_normalize_youtube_and_platform_filter(self) -> None:
        yt_payload = {
            "video_id": "dQw4w9WgXcQ",
            "fetched_at": "2026-05-10T12:00:00Z",
            "video_metadata": {
                "video_id": "dQw4w9WgXcQ",
                "video_title": "Test Video Title",
                "channel_id": "UC_SRC_CHANNEL_00000001",
                "channel_title": "Source Channel",
                "channel_handle": "@sourcechan",
                "video_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            },
            "comments": [
                {
                    "comment_id": "cmt1",
                    "author_channel_id": "UC_AUTH_00000000000001",
                    "author_display_name": "@Viewer1",
                    "text_original": "Spannendes Video!",
                    "like_count": 5,
                    "published_at": "2026-05-10T11:00:00Z",
                    "is_reply": False,
                    "parent_id": None,
                }
            ],
            "channels": {
                "UC_AUTH_00000000000001": {
                    "channel_id": "UC_AUTH_00000000000001",
                    "title": "Viewer One",
                    "publishedAt": "2020-01-01T00:00:00Z",
                    "country": "DE",
                    "customUrl": "@viewer1",
                    "subscriberCount": 12,
                    "hiddenSubscriberCount": False,
                    "videoCount": 0,
                    "viewCount": 50,
                }
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            yt_file = Path(tmp) / "youtube_dQw4w9WgXcQ.json"
            yt_file.write_text(json.dumps(yt_payload), encoding="utf-8")

            accounts, posts, contexts, _ref = main._load_and_normalize_exports([yt_file])
            self.assertEqual(contexts, ["video:dQw4w9WgXcQ"])
            self.assertEqual(len(accounts), 1)
            self.assertEqual(len(posts), 1)
            acc = accounts["youtube:UC_AUTH_00000000000001"]
            self.assertEqual(acc["profile_metadata"]["country"], "DE")
            self.assertEqual(posts[0]["raw_metadata"]["source_channel_handle"], "@sourcechan")

            # Filtering to another platform skips YouTube
            acc_x, posts_x, ctx_x, _ = main._load_and_normalize_exports([yt_file], platform_filter="x")
            self.assertEqual(acc_x, {})
            self.assertEqual(posts_x, [])
            self.assertEqual(ctx_x, [])

    def test_cli_parser_subcommands(self) -> None:
        parser = main.build_parser()
        args = parser.parse_args(["fetch-youtube", "--channel", "@Tagesschau", "--videos", "3", "--exclude-shorts"])
        self.assertEqual(args.command, "fetch-youtube")
        self.assertEqual(args.channel, "@Tagesschau")
        self.assertTrue(args.exclude_shorts)

        args_x = parser.parse_args(["fetch-x", "--hashtag", "KI", "--source", "sample"])
        self.assertEqual(args_x.source, "sample")

        args_rd = parser.parse_args(["fetch-reddit", "--subreddit", "r/de", "--sample"])
        self.assertTrue(args_rd.sample)

        args_rec = parser.parse_args(["recalibrate", "--platform", "reddit"])
        self.assertEqual(args_rec.platform, "reddit")

    def test_watchlist_batch_deduplication_and_secret_redaction(self) -> None:
        items = [
            {"id": 4, "platform": "youtube", "target_value": "https://www.youtube.com/@ben_ungeskriptet"},
            {"id": 20, "platform": "youtube", "target_value": "@ben_ungeskriptet"},
            {"id": 21, "platform": "youtube", "target_value": "@BEN_UNGESKRIPTET"},
            {"id": 30, "platform": "reddit", "target_value": "https://www.reddit.com/r/ukraine/"},
            {"id": 31, "platform": "reddit", "target_value": "r/Ukraine"},
        ]
        deduped = main._deduplicate_watchlist_batch(items)
        self.assertEqual(len(deduped), 2)
        self.assertEqual(deduped[0]["target_value"], "@ben_ungeskriptet")
        self.assertEqual(deduped[1]["target_value"], "r/ukraine")

        redacted = main._redact_secrets("error at https://api.example/v3?key=AIzaSecret123&x=1")
        self.assertNotIn("AIzaSecret123", redacted)
        self.assertIn("key=***REDACTED***", redacted)


class TestAppPureHelpers(unittest.TestCase):
    def test_formatting_and_watchlist_helpers(self) -> None:
        self.assertEqual(app._humanize_signal("hashtag_hijacking"), "Hashtag-Hijacking")
        self.assertEqual(app._humanize_signal("custom_new_signal"), "Custom New Signal")
        self.assertEqual(app._format_dt_short("2026-05-01T14:30:00Z"), "01.05.2026, 14:30 UTC")
        self.assertEqual(app._format_dt_short(None), "Noch nie")
        self.assertEqual(app._parse_hashtag_list("#KI, Politik, #KI , "), ["KI", "Politik"])

        lbl_x, url_x = app._clean_watchlist_display("x", "KI")
        self.assertEqual((lbl_x, url_x), ("#KI", "https://x.com/hashtag/KI"))

        lbl_yt, url_yt = app._clean_watchlist_display("youtube", "https://www.youtube.com/@Tagesschau")
        self.assertEqual((lbl_yt, url_yt), ("@Tagesschau", "https://www.youtube.com/@Tagesschau"))

        lbl_rd, url_rd = app._clean_watchlist_display("reddit", "r/de")
        self.assertEqual((lbl_rd, url_rd), ("r/de", "https://www.reddit.com/r/de"))

    def test_campaign_label_and_post_helpers(self) -> None:
        camp = {
            "campaign_id": "x:hashtag:Ukraine:camp_2",
            "target_context": "hashtag:Ukraine",
            "platform": "x",
            "account_count": 5,
        }
        self.assertEqual(
            app._format_campaign_label(camp, {"hashtag:Ukraine": "X · #Ukraine"}),
            "X · #Ukraine — Kampagne #2 (5 Accounts)",
        )
        ct_camp = {
            "campaign_id": "youtube:cross_target:camp_1",
            "target_context": "cross_target:youtube",
            "platform": "youtube",
            "account_count": 4,
        }
        self.assertEqual(
            app._format_campaign_label(ct_camp, {}, include_count=False),
            "YT · Zielübergreifend — Kampagne #1",
        )

        post = {
            "post_id": "youtube:c1",
            "platform": "youtube",
            "platform_post_id": "c1",
            "account_id": "youtube:a1",
            "target_context": "video:dQw4w9WgXcQ",
            "text": "Claim airdrop https://drop.xyz",
            "published_at": "2026-05-01T12:00:00Z",
            "like_count": 0,
            "cluster_id": "youtube:video:dQw4w9WgXcQ:c0",
            "nlp_metrics": {},
            "behavior_metrics": {"has_suspicious_url": True, "in_sync_burst": True, "burst_peer_count": 3},
            "raw_metadata": {
                "video_id": "dQw4w9WgXcQ",
                "video_title": "Demo Video",
                "source_channel_handle": "@DemoChan",
                "source_channel_title": "Demo Channel",
            },
        }
        account = {
            "account_id": "youtube:a1",
            "platform": "youtube",
            "handle": "@bot1",
            "bot_score": 82.0,
            "bot_type": "Krypto/Phishing-Spam",
            "account_age_days": 5.0,
            "indicators": {
                "strong_signal_count": 4,
                "signals": [{"name": "suspicious_url_or_scam_cta", "weight": 22.0}],
                "reasons": ["Verdächtige URL"],
                "behavior_summary": {"has_numeric_handle": True},
            },
            "profile_metadata": {"country": "DE"},
        }
        self.assertTrue(app._is_post_suspicious(post, account))
        chips = app._build_post_suspicion_chips(post, account)
        self.assertIn("Krypto-/Phishing-URL", chips)
        self.assertIn("Spintax-Cluster c0", chips)
        self.assertIn("Sync-Burst (3 Peers)", chips)

        ctx_labels, ch_to_ctx, yt_chans = app.build_context_catalog([post])
        self.assertEqual(yt_chans, ["@DemoChan (Demo Channel)"])
        self.assertIn("video:dQw4w9WgXcQ", ctx_labels)
        self.assertIn("video:dQw4w9WgXcQ", ch_to_ctx["@DemoChan (Demo Channel)"])

        acc_df = app.build_accounts_dataframe([account], {"youtube:a1": [post]}, ctx_labels)
        self.assertEqual(len(acc_df), 1)
        self.assertEqual(acc_df.iloc[0]["Bot-Score"], 82.0)

        susp_df = app.build_suspicious_posts_dataframe([post], {"youtube:a1": account}, ctx_labels)
        self.assertEqual(len(susp_df), 1)
        self.assertNotIn("_chips", app.build_export_csv(susp_df).decode("utf-8"))

        fig, edge_counts = app.build_campaign_network_figure(
            campaign={
                "campaign_id": "youtube:video:dQw4w9WgXcQ:camp_1",
                "platform": "youtube",
                "target_context": "video:dQw4w9WgXcQ",
                "account_ids": ["youtube:a1", "youtube:a2"],
                "patient_zero_account_id": "youtube:a1",
            },
            accounts_by_id={
                "youtube:a1": account,
                "youtube:a2": {**account, "account_id": "youtube:a2", "handle": "@bot2"},
            },
            campaign_posts=[
                post,
                {**post, "post_id": "youtube:c2", "account_id": "youtube:a2", "published_at": "2026-05-01T12:00:10Z"},
            ],
        )
        self.assertGreaterEqual(len(fig.data), 2)
        self.assertEqual(edge_counts.get("shared_text_cluster"), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
