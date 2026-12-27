"""Unit tests for PostgreSQL migration (Neon -> Aiven) and DB egress/TTL optimizations."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

from psycopg2.extras import Json

import app
import main
from database.db_client import DatabaseClient
from pipeline.runner import (
    _account_recal_signature,
    _post_recal_signature,
    run_analyze_files,
    run_recalibrate,
)
from scripts.migrate_db import (
    TABLE_SPECS_BY_NAME,
    _normalize_row,
    _select_specs,
    copy_table,
    mask_db_url,
    migrate_database,
)


def _make_mock_db_client() -> tuple[DatabaseClient, MagicMock]:
    client = DatabaseClient.__new__(DatabaseClient)
    pool = MagicMock()
    conn = MagicMock()
    conn.closed = 0
    cursor = MagicMock()
    conn.cursor.return_value.__enter__.return_value = cursor
    pool.getconn.return_value = conn
    client._pool = pool
    return client, cursor


class TestMigrateDbScript(unittest.TestCase):
    def test_mask_db_url_redacts_password(self) -> None:
        raw = "postgres://avnadmin:SuperSecret123@pg-123.aivencloud.com:12345/defaultdb?sslmode=require"
        masked = mask_db_url(raw)
        self.assertNotIn("SuperSecret123", masked)
        self.assertIn("avnadmin:***@pg-123.aivencloud.com:12345", masked)

    def test_select_specs_preserves_foreign_key_order(self) -> None:
        specs = _select_specs(["account_labels", "posts", "accounts"])
        self.assertEqual([s.name for s in specs], ["accounts", "posts", "account_labels"])
        with self.assertRaises(ValueError):
            _select_specs(["nonexistent_table"])

    def test_normalize_row_wraps_only_jsonb_columns(self) -> None:
        spec = TABLE_SPECS_BY_NAME["watchlist"]
        row = ("youtube", "@tagesschau", "tagesschau", {"tier": 1}, True, None, "2026-12-01T00:00:00Z")
        normalized = _normalize_row(row, spec)
        self.assertIsInstance(normalized[3], Json)
        self.assertEqual(normalized[3].adapted, {"tier": 1})
        self.assertIsNone(normalized[5])

    def test_migrate_database_rejects_identical_urls(self) -> None:
        url = "postgres://user:pw@host.example:5432/db"
        with self.assertRaises(ValueError):
            migrate_database(url, f"{url}?sslmode=require")

    def test_copy_table_dry_run_and_idempotent_merge(self) -> None:
        spec = TABLE_SPECS_BY_NAME["account_labels"]
        src_conn = MagicMock()
        dst_conn = MagicMock()
        src_cur = MagicMock()
        dst_cur = MagicMock()
        src_conn.cursor.return_value.__enter__.return_value = src_cur
        dst_conn.cursor.return_value.__enter__.return_value = dst_cur

        # Dry run: counts only, no writes
        src_cur.fetchone.return_value = (3,)
        dst_cur.fetchone.side_effect = [("public.account_labels",), (1,)]
        dry_stats = copy_table(src_conn, dst_conn, spec, dry_run=True)
        self.assertEqual(dry_stats["source_rows"], 3)
        self.assertEqual(dry_stats["target_before"], 1)
        self.assertEqual(dry_stats["inserted"], 0)
        dst_conn.commit.assert_not_called()

        # Real copy with batch_size=2 and 1 conflicting row already present
        src_cur.fetchone.return_value = (3,)
        src_cur.fetchmany.side_effect = [
            [
                ("youtube:a1", "youtube", "bot", "note", "2026-12-01T00:00:00Z"),
                ("youtube:a2", "youtube", "human", None, "2026-12-01T00:00:00Z"),
            ],
            [
                ("youtube:a3", "youtube", "bot", None, "2026-12-02T00:00:00Z"),
            ],
            [],
        ]
        dst_cur.fetchone.side_effect = [("public.account_labels",), (1,), (3,)]

        with patch("scripts.migrate_db.execute_values") as mock_exec_vals:
            stats = copy_table(src_conn, dst_conn, spec, batch_size=2, dry_run=False)

        self.assertEqual(mock_exec_vals.call_count, 2)
        insert_sql = mock_exec_vals.call_args_list[0].args[1]
        self.assertIn("ON CONFLICT (account_id) DO NOTHING", insert_sql)
        dst_conn.commit.assert_called_once()
        self.assertEqual(stats["inserted"], 2)
        self.assertEqual(stats["skipped"], 1)
        self.assertEqual(stats["target_after"], 3)


class TestDbEfficiencyAndTtl(unittest.TestCase):
    def test_upsert_accounts_and_posts_respect_touch_updated_at(self) -> None:
        client, _cursor = _make_mock_db_client()
        acc = {
            "account_id": "youtube:a1",
            "platform": "youtube",
            "platform_account_id": "a1",
            "bot_score": 42.0,
        }
        post = {
            "post_id": "youtube:p1",
            "platform": "youtube",
            "platform_post_id": "p1",
            "account_id": "youtube:a1",
            "target_context": "video:v1",
            "text": "Hallo Welt",
        }
        with patch("database.db_client.execute_values") as mock_ev:
            client.upsert_accounts([acc], touch_updated_at=True)
            sql_acc_touch = mock_ev.call_args.args[1]
            self.assertIn("updated_at = NOW()", sql_acc_touch)
            self.assertIn("last_seen_at = NOW()", sql_acc_touch)

            client.upsert_accounts([acc], touch_updated_at=False)
            sql_acc_no_touch = mock_ev.call_args.args[1]
            self.assertNotIn("updated_at = NOW()", sql_acc_no_touch)
            self.assertNotIn("last_seen_at = NOW()", sql_acc_no_touch)

            client.upsert_posts([post], touch_updated_at=True)
            sql_post_touch = mock_ev.call_args.args[1]
            self.assertIn("updated_at = NOW()", sql_post_touch)

            client.upsert_posts([post], touch_updated_at=False)
            sql_post_no_touch = mock_ev.call_args.args[1]
            self.assertNotIn("updated_at = NOW()", sql_post_no_touch)

    def test_purge_expired_data_uses_created_at_first(self) -> None:
        client, cursor = _make_mock_db_client()
        cursor.rowcount = 5
        stats = client.purge_expired_data(retention_days=30, dry_run=False)
        self.assertEqual(stats["posts"], 5)
        delete_posts_sql = cursor.execute.call_args_list[0].args[0]
        self.assertIn("COALESCE(created_at, updated_at) < NOW() - %s::interval", delete_posts_sql)

    def test_recalibrate_diff_writes_only_changed_rows_without_bumping_updated_at(self) -> None:
        raw_acc = {
            "account_id": "youtube:a1",
            "platform": "youtube",
            "platform_account_id": "a1",
            "handle": "@user1",
            "account_age_days": 100.0,
            "bot_score": 12.5,
            "bot_type": "Unauffällig",
            "indicators": {"reasons": []},
            "profile_metadata": {},
        }
        raw_post = {
            "post_id": "youtube:p1",
            "platform": "youtube",
            "platform_post_id": "p1",
            "account_id": "youtube:a1",
            "target_context": "video:v1",
            "text": "Normaler deutscher Kommentar ohne Auffälligkeiten.",
            "lang": "de",
            "hashtags": [],
            "urls": [],
            "published_at": "2026-12-20T10:00:00Z",
            "like_count": 1,
            "cluster_id": None,
            "nlp_metrics": {},
            "behavior_metrics": {},
            "raw_metadata": {},
        }
        self.assertEqual(_account_recal_signature(raw_acc), _account_recal_signature(dict(raw_acc)))
        self.assertEqual(_post_recal_signature(raw_post), _post_recal_signature(dict(raw_post)))

        mock_db = MagicMock()
        mock_db.__enter__.return_value = mock_db
        mock_db.list_accounts.return_value = [dict(raw_acc)]
        mock_db.list_posts.return_value = [dict(raw_post)]
        mock_db.list_account_labels.return_value = {}

        def _fake_scoring(**kwargs: Any) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, Any]]:
            # Leave account & post untouched to verify 0 diff writes
            return [], {}, {"active": False, "bot_labels": 0, "human_labels": 0, "min_per_class": 6}

        with (
            patch("pipeline.runner.DatabaseClient", return_value=mock_db),
            patch("pipeline.runner._run_behavior_scoring_and_campaigns", side_effect=_fake_scoring),
        ):
            res = run_recalibrate()

        self.assertEqual(res["updated_accounts"], 0)
        self.assertEqual(res["updated_posts"], 0)
        mock_db.upsert_accounts.assert_not_called()
        mock_db.upsert_posts.assert_not_called()
        mock_db.replace_campaigns.assert_called_once()

    def test_run_analyze_files_reuses_preloaded_scan_context(self) -> None:
        yt_payload = {
            "video_id": "dQw4w9WgXcQ",
            "fetched_at": "2026-12-26T12:00:00Z",
            "video_metadata": {
                "video_id": "dQw4w9WgXcQ",
                "video_title": "Test Video",
                "channel_id": "UC_SRC_1",
                "channel_title": "Source Channel",
            },
            "comments": [
                {
                    "comment_id": "cmt1",
                    "author_channel_id": "UC_AUTH_1",
                    "author_display_name": "@Viewer1",
                    "text_original": "Ein normaler Kommentar zum Testvideo.",
                    "like_count": 1,
                    "published_at": "2026-12-26T11:00:00Z",
                }
            ],
            "channels": {
                "UC_AUTH_1": {
                    "channel_id": "UC_AUTH_1",
                    "title": "Viewer One",
                    "publishedAt": "2020-01-01T00:00:00Z",
                    "country": "DE",
                }
            },
        }
        mock_db = MagicMock()
        mock_db.get_table_counts.return_value = {"accounts": 1, "posts": 1, "campaigns": 0}
        shared_activity: list[dict[str, Any]] = []

        with tempfile.TemporaryDirectory() as tmp:
            yt_file = Path(tmp) / "youtube_dQw4w9WgXcQ.json"
            yt_file.write_text(json.dumps(yt_payload), encoding="utf-8")

            with (
                patch("pipeline.runner.DatabaseClient") as mock_db_cls,
                patch("analyzers.NLPFeatureExtractor") as mock_nlp_cls,
                patch("pipeline.runner._run_behavior_scoring_and_campaigns", return_value=([], {}, {})),
                patch("pipeline.runner.render_analysis_report"),
            ):
                mock_nlp_cls.return_value.analyze_posts.return_value = {"youtube:cmt1": {}}
                summary = run_analyze_files(
                    [yt_file],
                    db=mock_db,
                    historical_activity=shared_activity,
                    human_labels={},
                    existing_accounts_map={},
                )

        mock_db_cls.assert_not_called()
        mock_db.list_post_activity_summary.assert_not_called()
        mock_db.list_account_labels.assert_not_called()
        mock_db.upsert_accounts.assert_called_once()
        mock_db.upsert_posts.assert_called_once()
        self.assertEqual(summary["posts"], 1)
        self.assertEqual(len(shared_activity), 1)
        self.assertEqual(shared_activity[0]["post_id"], "youtube:cmt1")

    def test_build_watchlist_scan_context_loads_once(self) -> None:
        mock_db = MagicMock()
        mock_db.list_post_activity_summary.return_value = [{"post_id": "youtube:p1"}]
        mock_db.list_account_labels.return_value = {}
        ctx = main._build_watchlist_scan_context(mock_db)
        self.assertIs(ctx["db"], mock_db)
        self.assertEqual(len(ctx["historical_activity"]), 1)
        mock_db.list_accounts.assert_not_called()

    def test_format_db_connection_error_detects_quota_errors(self) -> None:
        quota_exc = RuntimeError(
            'connection to server at "ep-test.neon.tech" failed: ERROR: Your account or project has exceeded the quota.'
        )
        quota_msg = app._format_db_connection_error(quota_exc)
        self.assertIn("Datenbank-Kontingent überschritten", quota_msg)
        self.assertNotIn("Prüfe `DATABASE_URL` in `.env`.", quota_msg)

        auth_exc = RuntimeError("password authentication failed for user")
        auth_msg = app._format_db_connection_error(auth_exc)
        self.assertIn("Verbindung zur PostgreSQL-Datenbank fehlgeschlagen", auth_msg)
        self.assertIn("DATABASE_URL", auth_msg)


if __name__ == "__main__":
    unittest.main(verbosity=2)
