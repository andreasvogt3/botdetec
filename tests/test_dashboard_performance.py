"""Unit and Streamlit AppTest tests for dashboard performance optimizations."""

from __future__ import annotations

import unittest
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

from psycopg2 import OperationalError
from streamlit.testing.v1 import AppTest

from core.geo_codes import normalize_country_code
from database.db_client import DatabaseClient
from ui.access import redact_post_text
from ui.comparison import build_comparison_distribution_figure, build_comparison_entities
from ui.dashboard_data import (
    FILTER_ALL_CONTEXTS,
    FILTER_ALL_PLATFORMS,
    FILTER_ALL_TOPICS,
    FILTER_ALL_YT_CHANNELS,
    VIEW_INVESTIGATION,
    VIEW_NETWORKS,
    VIEW_OVERVIEW,
    VIEW_SYSTEM,
    extract_yt_channel_label,
)
from ui.sidebar import DashboardData, FilterState, apply_global_filters
from ui.theme import get_banner_data_uri, get_logo_data_uri
from ui.views.overview import _build_risk_charts_cached


def _make_sample_core_payload(n_accounts: int = 12) -> dict[str, list[dict[str, Any]]]:
    """Generate a compact synthetic Neon payload covering YouTube, X, and Reddit."""
    accounts: list[dict[str, Any]] = []
    posts: list[dict[str, Any]] = []
    platforms = ("youtube", "x", "reddit")

    for i in range(n_accounts):
        plat = platforms[i % 3]
        aid = f"{plat}:acc_{i}"
        score = float(min(95, (i * 11) % 100))
        accounts.append(
            {
                "account_id": aid,
                "platform": plat,
                "platform_account_id": f"acc_{i}",
                "handle": f"@user_{i}" if plat != "reddit" else f"u/user_{i}",
                "display_name": f"User {i}",
                "account_created_at": "2025-01-01T00:00:00Z",
                "account_age_days": 10.0 if score >= 70 else 400.0,
                "followers_count": 5 + i,
                "following_count": 200 if plat == "x" else None,
                "media_count": 0 if plat == "youtube" else 4,
                "hidden_subscribers": False,
                "is_default_avatar": score >= 70,
                "bot_score": score,
                "bot_type": "Wiederkehrendes Krypto-/Link-Spam-Muster" if score >= 70 else "Unauffällig",
                "indicators": {
                    "strong_signal_count": 3 if score >= 70 else 0,
                    "signals": [
                        {"name": "suspicious_url_or_scam_cta", "weight": 22.0, "strong": True, "reason": "Test"}
                    ]
                    if score >= 70
                    else [],
                    "reasons": ["Test-Begründung"] if score >= 70 else [],
                    "nlp_summary": {},
                    "behavior_summary": {},
                },
                "profile_metadata": {"country": "DE"} if plat != "reddit" else {},
            }
        )
        ctx = (
            "video:vid12345678"
            if plat == "youtube"
            else ("hashtag:Ukraine" if plat == "x" else "subreddit:worldnews")
        )
        raw_meta = (
            {
                "video_id": "vid12345678",
                "video_title": "Test Video",
                "source_channel_handle": "@DemoChan",
                "source_channel_title": "Demo Channel",
            }
            if plat == "youtube"
            else (
                {"hashtag": "#Ukraine", "tweet_url": f"https://x.com/u/status/{i}"}
                if plat == "x"
                else {"subreddit": "r/worldnews", "post_id": f"rd{i}", "post_title": "World News"}
            )
        )
        posts.append(
            {
                "post_id": f"{plat}:p_{i}",
                "platform": plat,
                "platform_post_id": f"p_{i}",
                "account_id": aid,
                "target_context": ctx,
                "parent_post_id": None,
                "is_reply": False,
                "text": f"Beispieltext Nummer {i} https://drop.xyz",
                "hashtags": ["Ukraine", "News"] if plat == "x" else [],
                "urls": ["https://drop.xyz"] if score >= 70 else [],
                "published_at": f"2026-05-01T{i % 24:02d}:15:00Z",
                "like_count": i,
                "cluster_id": f"{plat}:{ctx}:c0" if score >= 70 else None,
                "nlp_metrics": {},
                "behavior_metrics": {"has_suspicious_url": score >= 70, "in_sync_burst": score >= 70},
                "raw_metadata": raw_meta,
            }
        )

    campaigns = [
        {
            "campaign_id": "youtube:video:vid12345678:camp_1",
            "platform": "youtube",
            "target_context": "video:vid12345678",
            "cluster_id": "youtube:video:vid12345678:c0",
            "campaign_type": "Wiederkehrendes Krypto-/Link-Spam-Muster",
            "patient_zero_account_id": "youtube:acc_0",
            "account_ids": ["youtube:acc_0", "youtube:acc_3", "youtube:acc_6"],
            "account_count": 3,
            "post_count": 3,
            "avg_bot_score": 78.0,
            "first_post_at": "2026-05-01T00:15:00Z",
            "last_post_at": "2026-05-01T06:15:00Z",
            "coordination_signals": {
                "graph_density": 1.0,
                "edge_count": 3,
                "conflict_topic": "Ukraine / Russland",
                "topic_keywords": ["ukraine", "nato"],
            },
        }
    ]
    return {"accounts": accounts, "posts": posts, "campaigns": campaigns}


class TestPerformanceOptimizations(unittest.TestCase):
    def test_webp_ui_assets_are_compact(self) -> None:
        logo_uri = get_logo_data_uri()
        banner_uri = get_banner_data_uri()
        self.assertTrue(logo_uri.startswith("data:image/webp;base64,"))
        self.assertTrue(banner_uri.startswith("data:image/webp;base64,"))
        # Combined inline payload stays well under 80 KB (down from ~1,350 KB PNG)
        self.assertLess(len(logo_uri) + len(banner_uri), 80_000)

    def test_redact_post_text_uses_precomputed_text_len(self) -> None:
        redacted = redact_post_text("", privacy_mode=True, text_len=142)
        self.assertEqual(
            redacted,
            "[Originaltext im öffentlichen Modus ausgeblendet · 142 Zeichen]",
        )
        self.assertEqual(redact_post_text("Hallo", privacy_mode=False, text_len=999), "Hallo")

    def test_geo_single_pass_regex_and_cache(self) -> None:
        self.assertEqual(normalize_country_code(None, "Living in New York City"), "US")
        self.assertEqual(normalize_country_code(None, "Seoul, South Korea"), "KR")
        self.assertIsNone(normalize_country_code(None, "Somewhere on Planet Mars"))
        # Repeated call hits lru_cache with identical result
        self.assertIsNone(normalize_country_code(None, "Somewhere on Planet Mars"))

    def test_db_pool_discards_broken_connection_and_retries_read(self) -> None:
        client = DatabaseClient.__new__(DatabaseClient)
        pool = MagicMock()
        broken_conn = MagicMock()
        broken_conn.closed = 0
        healthy_conn = MagicMock()
        healthy_conn.closed = 0
        pool.getconn.side_effect = [broken_conn, healthy_conn]
        client._pool = pool

        attempts = 0

        def _flaky_query() -> str:
            nonlocal attempts
            attempts += 1
            with client.get_connection() as _conn:
                if attempts == 1:
                    raise OperationalError("SSL connection has been closed unexpectedly")
                return "ok"

        self.assertEqual(client.run_read_with_retry(_flaky_query), "ok")
        self.assertEqual(attempts, 2)
        # First connection must be returned with close=True; second with close=False
        self.assertEqual(pool.putconn.call_args_list[0].kwargs.get("close"), True)
        self.assertEqual(pool.putconn.call_args_list[1].kwargs.get("close"), False)

    def test_load_dashboard_core_single_connection_and_privacy_sql(self) -> None:
        client = DatabaseClient.__new__(DatabaseClient)
        pool = MagicMock()
        conn = MagicMock()
        conn.closed = 0
        cursor = MagicMock()
        cursor.fetchall.side_effect = [[], [], []]
        conn.cursor.return_value.__enter__.return_value = cursor
        pool.getconn.return_value = conn
        client._pool = pool

        result = client.load_dashboard_core(omit_post_text=True)
        self.assertEqual(result, {"accounts": [], "posts": [], "campaigns": []})
        # All 3 queries ran on a single connection checkout
        self.assertEqual(pool.getconn.call_count, 1)
        self.assertEqual(cursor.execute.call_count, 3)
        posts_sql = cursor.execute.call_args_list[1].args[0]
        self.assertIn("LENGTH(BTRIM(text)) AS _text_len", posts_sql)
        accounts_sql = cursor.execute.call_args_list[0].args[0]
        self.assertIn("profile_metadata - 'description' - 'bio'", accounts_sql)

    def test_unfiltered_scope_fast_path_defers_accounts_df(self) -> None:
        payload = _make_sample_core_payload(6)
        data = DashboardData(
            accounts=payload["accounts"],
            posts=payload["posts"],
            campaigns=payload["campaigns"],
            watchlist_items=[],
            account_labels={},
            accounts_by_id={a["account_id"]: a for a in payload["accounts"]},
            posts_by_account_all={p["account_id"]: [p] for p in payload["posts"]},
            context_labels={},
            channel_to_contexts={},
            yt_channel_options=[],
            available_bot_types=[],
            snapshot_version=42,
            total_high_risk_all=2,
        )
        filters = FilterState(
            platform_choice=FILTER_ALL_PLATFORMS,
            selected_yt_channel=FILTER_ALL_YT_CHANNELS,
            selected_context=FILTER_ALL_CONTEXTS,
            min_score=0,
            selected_bot_types=[],
            selected_conflict_topic=FILTER_ALL_TOPICS,
        )
        scoped = apply_global_filters(data, filters, include_accounts_df=False)
        # Unfiltered fast-path returns the exact list references without copying
        self.assertIs(scoped.accounts, data.accounts)
        self.assertIs(scoped.posts, data.posts)
        self.assertTrue(scoped.accounts_df.empty)

    def test_conflict_topic_filter_scopes_posts_accounts_and_campaigns(self) -> None:
        payload = _make_sample_core_payload(6)
        data = DashboardData(
            accounts=payload["accounts"],
            posts=payload["posts"],
            campaigns=payload["campaigns"],
            watchlist_items=[],
            account_labels={},
            accounts_by_id={a["account_id"]: a for a in payload["accounts"]},
            posts_by_account_all={p["account_id"]: [p] for p in payload["posts"]},
            context_labels={},
            channel_to_contexts={},
            yt_channel_options=[],
            available_bot_types=[],
            snapshot_version=43,
            total_high_risk_all=2,
            context_conflict_topics={
                "video:vid12345678": "Ukraine / Russland",
                "hashtag:Ukraine": "Ukraine / Russland",
                "subreddit:worldnews": "Nahost / Gaza / Iran",
            },
            available_conflict_topics=["Ukraine / Russland", "Nahost / Gaza / Iran"],
        )
        filters = FilterState(
            platform_choice=FILTER_ALL_PLATFORMS,
            selected_yt_channel=FILTER_ALL_YT_CHANNELS,
            selected_context=FILTER_ALL_CONTEXTS,
            min_score=0,
            selected_bot_types=[],
            selected_conflict_topic="Ukraine / Russland",
        )
        scoped = apply_global_filters(data, filters, include_accounts_df=False)
        self.assertTrue(all(p["target_context"] != "subreddit:worldnews" for p in scoped.posts))
        self.assertEqual(len(scoped.campaigns), 1)
        self.assertIn("Thema: Ukraine / Russland", scoped.active_pills)

    def test_prebinned_histogram_and_precomputed_boxplot_keep_payloads_small(self) -> None:
        payload = _make_sample_core_payload(300)
        fig_types, fig_hist = _build_risk_charts_cached(
            1, ("Alle",), False, False, payload["accounts"]
        )
        self.assertIsNotNone(fig_types)
        self.assertIsNotNone(fig_hist)
        assert fig_hist is not None
        # Each platform trace sends exactly 20 pre-binned bars instead of 100 raw points
        self.assertEqual(len(fig_hist.data), 3)
        for trace in fig_hist.data:
            self.assertEqual(len(trace.x), 20)
            self.assertEqual(len(trace.y), 20)

        ordered_ids, ent_data = build_comparison_entities(
            posts=payload["posts"],
            accounts_by_id={a["account_id"]: a for a in payload["accounts"]},
            campaigns=payload["campaigns"],
            context_labels={},
            extract_yt_channel_label=extract_yt_channel_label,
            entity_mode="Plattformen",
        )
        fig_box = build_comparison_distribution_figure(ordered_ids, ent_data)
        self.assertEqual(len(fig_box.data), 3)
        for trace in fig_box.data:
            self.assertIsNone(trace.x)
            self.assertEqual(len(trace.q1), 1)
            self.assertEqual(len(trace.median), 1)
            self.assertEqual(len(trace.q3), 1)


class TestStreamlitAppSmoke(unittest.TestCase):
    def test_all_workspaces_render_and_navigate_cleanly(self) -> None:
        payload = _make_sample_core_payload(12)
        fake_db = MagicMock()
        fake_db.load_dashboard_core.return_value = payload
        fake_db.list_watchlist_items.return_value = [
            {
                "id": 1,
                "platform": "youtube",
                "target_value": "@DemoChan",
                "display_label": "Demo Channel",
                "config": {"max_videos": 3, "max_items": 100},
                "is_active": True,
                "last_scanned_at": "2026-05-01T12:00:00Z",
            }
        ]
        fake_db.list_account_labels.return_value = {}
        fake_db.run_read_with_retry.side_effect = lambda fn: fn()

        with patch("ui.cache.get_db_client", return_value=fake_db):
            from ui.cache import clear_all_dashboard_caches

            clear_all_dashboard_caches()
            app_path = Path(__file__).resolve().parent.parent / "app.py"
            at = AppTest.from_file(app_path, default_timeout=15)
            at.run()
            self.assertFalse(at.exception, f"Overview failed: {at.exception}")
            self.assertEqual(at.session_state["active_view"], VIEW_OVERVIEW)

            # Switch through all 4 consolidated workspaces via the sidebar radio
            for target_view in (
                VIEW_NETWORKS,
                VIEW_INVESTIGATION,
                VIEW_SYSTEM,
                VIEW_OVERVIEW,
            ):
                at.sidebar.radio[0].set_value(target_view).run()
                self.assertFalse(at.exception, f"View {target_view} failed: {at.exception}")
                self.assertEqual(at.session_state["active_view"], target_view)

            # Programmatic navigation ("Dossier →" button on Overview) must not raise widget-key errors
            dossier_buttons = [b for b in at.button if b.label == "Dossier →"]
            self.assertTrue(dossier_buttons)
            dossier_buttons[0].click().run()
            self.assertFalse(at.exception, f"Dossier jump failed: {at.exception}")
            self.assertEqual(at.session_state["active_view"], VIEW_INVESTIGATION)

            # Only 1 core DB load happened across ALL renders!
            self.assertEqual(fake_db.load_dashboard_core.call_count, 1)

    def test_conflict_brennpunkt_focus_and_dossier_roundtrip(self) -> None:
        payload = _make_sample_core_payload(12)
        fake_db = MagicMock()
        fake_db.load_dashboard_core.return_value = payload
        fake_db.list_watchlist_items.return_value = []
        fake_db.list_account_labels.return_value = {}
        fake_db.run_read_with_retry.side_effect = lambda fn: fn()

        with patch("ui.cache.get_db_client", return_value=fake_db):
            from ui.cache import clear_all_dashboard_caches

            clear_all_dashboard_caches()
            app_path = Path(__file__).resolve().parent.parent / "app.py"
            at = AppTest.from_file(app_path, default_timeout=15)
            at.run()
            self.assertFalse(at.exception, f"Initial Konflikt-Lagebild failed: {at.exception}")

            # 1-click Fokus -> on a Conflict Brennpunkt card enters Konflikt-Dossier cleanly
            focus_buttons = [b for b in at.button if b.label == "Fokus →"]
            self.assertTrue(focus_buttons, "Expected at least one Conflict Brennpunkt Fokus button")
            focus_buttons[0].click().run()
            self.assertFalse(at.exception, f"Konflikt-Dossier failed: {at.exception}")
            self.assertNotEqual(at.session_state["gf_topic"], FILTER_ALL_TOPICS)

            # Clicking ← Zurück zum Lagebild returns cleanly to global Konflikt-Lagebild
            back_buttons = [b for b in at.button if b.label == "← Zurück zum Lagebild"]
            self.assertTrue(back_buttons, "Expected ← Zurück zum Lagebild button in Dossier")
            back_buttons[0].click().run()
            self.assertFalse(at.exception, f"Return to Alle Konflikte failed: {at.exception}")
            self.assertEqual(at.session_state["gf_topic"], FILTER_ALL_TOPICS)
            self.assertEqual(fake_db.load_dashboard_core.call_count, 1)

    def test_hero_2d_world_map_switch_and_region_preset_works(self) -> None:
        payload = _make_sample_core_payload(12)
        fake_db = MagicMock()
        fake_db.load_dashboard_core.return_value = payload
        fake_db.list_watchlist_items.return_value = []
        fake_db.list_account_labels.return_value = {}
        fake_db.list_content_insights.return_value = []
        fake_db.run_read_with_retry.side_effect = lambda fn: fn()

        with patch("ui.cache.get_db_client", return_value=fake_db):
            from ui.cache import clear_all_dashboard_caches

            clear_all_dashboard_caches()
            app_path = Path(__file__).resolve().parent.parent / "app.py"
            at = AppTest.from_file(app_path, default_timeout=15)
            at.run()
            self.assertFalse(at.exception, f"Initial overview failed: {at.exception}")

            # Switch hero map mode from 3D-Globus directly to 2D-Weltkarte
            at.session_state["ov_hero_map_mode"] = "2D-Weltkarte"
            at.run()
            self.assertFalse(at.exception, f"2D-Weltkarte hero view failed: {at.exception}")
            # Verify hero 2D map region selector is rendered and accepts regional preset change
            hero_region_boxes = [sb for sb in at.selectbox if sb.key == "hero_geo_map_scope"]
            self.assertEqual(len(hero_region_boxes), 1)
            hero_region_boxes[0].set_value("Nahost & Persischer Golf").run()
            self.assertFalse(at.exception, f"2D region preset switch failed: {at.exception}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
