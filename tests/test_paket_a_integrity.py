"""Regression unit and Streamlit AppTest suite for Paket A integrity, truth, and UI fixes."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import numpy as np
from streamlit.testing.v1 import AppTest

from analyzers.coordination_signals import detect_cross_target_duplicates
from analyzers.network_profiler import NetworkProfiler
from analyzers.nlp_features import NLPFeatureExtractor
from collectors.x_collector import fetch_x_hashtag_data
from collectors.x_source import resolve_x_source
from core.constants import BOT_TYPE_CRYPTO_SPAM
from core.geo_codes import normalize_country_code
from core.intelligence.content import (
    _compute_discussed_contexts,
    _extract_clean_tokens,
    classify_post_framing,
)
from core.intelligence.goals import extract_url_host
from core.intelligence.trends import _fast_day_key
from core.text_signals import detect_language
from database.db_client import DatabaseClient
from main import _handle_scan_watchlist, build_parser
from pipeline.normalizer import load_and_normalize_exports
from pipeline.runner import run_analyze_files
from ui.dashboard_data import (
    INVESTIGATION_MODE_ACCOUNTS,
    INVESTIGATION_MODE_POSTS,
    VIEW_INVESTIGATION,
    VIEW_NETWORKS,
)
from ui.globe_stage import _build_globe_arcs
from ui.views.overview_intelligence import resolve_scoped_content_insight


class _StubNLPExtractor(NLPFeatureExtractor):
    """Deterministic unit-norm stub avoiding PyTorch model downloads."""

    def __init__(self, vec_map: dict[str, list[float]]) -> None:
        super().__init__()
        self._vec_map = vec_map

    def _encode(self, texts):
        rows = []
        for t in texts:
            vec = np.asarray(self._vec_map.get(t, [1.0, 0.0, 0.0, 0.0]), dtype=np.float32)
            norm = float(np.linalg.norm(vec))
            rows.append(vec / norm if norm > 0 else vec)
        return np.asarray(rows, dtype=np.float32)


def _make_app_core_payload() -> dict[str, list[dict[str, Any]]]:
    accounts = [
        {
            "account_id": "youtube:acc_0",
            "platform": "youtube",
            "platform_account_id": "acc_0",
            "handle": "@yt_alpha",
            "display_name": "YT Alpha",
            "account_created_at": "2025-01-01T00:00:00Z",
            "account_age_days": 10.0,
            "followers_count": 5,
            "following_count": None,
            "media_count": 0,
            "hidden_subscribers": False,
            "is_default_avatar": False,
            "bot_score": 82.0,
            "bot_type": BOT_TYPE_CRYPTO_SPAM,
            "indicators": {
                "strong_signal_count": 3,
                "signals": [{"name": "suspicious_url_or_scam_cta", "weight": 22.0, "strong": True, "reason": "Test"}],
                "reasons": ["Test"],
                "nlp_summary": {},
                "behavior_summary": {},
            },
            "profile_metadata": {"country": "DE"},
        },
        {
            "account_id": "reddit:acc_1",
            "platform": "reddit",
            "platform_account_id": "acc_1",
            "handle": "u/rd_beta",
            "display_name": "u/rd_beta",
            "account_created_at": "2025-01-01T00:00:00Z",
            "account_age_days": 12.0,
            "followers_count": 2,
            "following_count": None,
            "media_count": None,
            "hidden_subscribers": False,
            "is_default_avatar": True,
            "bot_score": 74.0,
            "bot_type": BOT_TYPE_CRYPTO_SPAM,
            "indicators": {
                "strong_signal_count": 3,
                "signals": [{"name": "suspicious_url_or_scam_cta", "weight": 22.0, "strong": True, "reason": "Test"}],
                "reasons": ["Test"],
                "nlp_summary": {},
                "behavior_summary": {},
            },
            "profile_metadata": {},
        },
    ]
    posts = [
        {
            "post_id": "youtube:p_0",
            "platform": "youtube",
            "platform_post_id": "p_0",
            "account_id": "youtube:acc_0",
            "target_context": "video:vid12345678",
            "parent_post_id": None,
            "is_reply": False,
            "text": "Beispieltext YouTube https://drop.xyz",
            "hashtags": ["Ukraine"],
            "urls": ["https://drop.xyz"],
            "published_at": "2026-05-01T10:15:00Z",
            "like_count": 1,
            "cluster_id": None,
            "nlp_metrics": {"conflict_topic": "Ukraine / Russland"},
            "behavior_metrics": {"has_suspicious_url": True},
            "raw_metadata": {
                "video_id": "vid12345678",
                "video_title": "Test Video YT",
                "source_channel_handle": "@DemoYT",
                "source_channel_title": "Demo YT",
            },
        },
        {
            "post_id": "reddit:p_1",
            "platform": "reddit",
            "platform_post_id": "p_1",
            "account_id": "reddit:acc_1",
            "target_context": "subreddit:worldnews",
            "parent_post_id": None,
            "is_reply": False,
            "text": "Beispieltext Reddit https://drop.xyz",
            "hashtags": ["Ukraine"],
            "urls": ["https://drop.xyz"],
            "published_at": "2026-05-01T11:15:00Z",
            "like_count": 2,
            "cluster_id": None,
            "nlp_metrics": {"conflict_topic": "Ukraine / Russland"},
            "behavior_metrics": {"has_suspicious_url": True},
            "raw_metadata": {"subreddit": "r/worldnews", "post_id": "rd1", "post_title": "World News"},
        },
    ]
    return {"accounts": accounts, "posts": posts, "campaigns": []}


class TestPipelineAndDatabaseIntegrity(unittest.TestCase):
    def test_narrative_cluster_ids_do_not_collide_across_batches(self) -> None:
        t1 = "Diese politische Entscheidung gefährdet langfristig unsere wirtschaftliche Stabilität."
        t2 = "Unsere ökonomische Zukunft steht durch dieses Gesetz ernsthaft auf dem Spiel."
        t3 = "Die wirtschaftliche Lage wird durch diese Maßnahme dauerhaft massiv geschwächt."
        ext = _StubNLPExtractor({t1: [1, 0, 0, 0], t2: [1, 0, 0, 0], t3: [1, 0, 0, 0]})

        batch_a = [
            {"post_id": f"youtube:a{i}", "platform": "youtube", "target_context": f"video:v{i}", "account_id": f"youtube:u{i}", "text": txt, "hashtags": []}
            for i, txt in enumerate((t1, t2, t3), start=1)
        ]
        batch_b = [
            {"post_id": f"youtube:b{i}", "platform": "youtube", "target_context": f"video:w{i}", "account_id": f"youtube:x{i}", "text": txt, "hashtags": []}
            for i, txt in enumerate((t1, t2, t3), start=1)
        ]
        res_a = ext.analyze_posts(batch_a)
        res_b = ext.analyze_posts(batch_b)
        id_a = res_a["youtube:a1"]["narrative_cluster_id"]
        id_b = res_b["youtube:b1"]["narrative_cluster_id"]
        self.assertIsNotNone(id_a)
        self.assertIsNotNone(id_b)
        self.assertNotEqual(id_a, id_b)
        self.assertNotIn(":n0", str(id_a))

    def test_network_profiler_links_prefixed_parent_post_id(self) -> None:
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
                "parent_post_id": "youtube:c_root",
                "published_at": "2026-05-01T12:01:00Z",
                "nlp_metrics": {},
                "behavior_metrics": {"in_scam_reply_chain": True},
            },
        ]
        campaigns = NetworkProfiler().detect_campaigns(accounts=accounts, posts=posts)
        self.assertEqual(len(campaigns), 1)
        self.assertEqual(campaigns[0]["patient_zero_account_id"], "youtube:parent")
        self.assertEqual(campaigns[0]["coordination_signals"]["edge_counts"].get("youtube_reply_chain"), 1)

    def test_replace_campaigns_deletes_cross_target_by_platform_and_purge_checks_orphans(self) -> None:
        client = DatabaseClient.__new__(DatabaseClient)
        pool = MagicMock()
        conn = MagicMock()
        conn.closed = 0
        cursor = MagicMock()
        cursor.rowcount = 2
        conn.cursor.return_value.__enter__.return_value = cursor
        pool.getconn.return_value = conn
        client._pool = pool

        client.replace_campaigns(
            [],
            target_contexts=["video:v1"],
            cross_target_platforms=["youtube"],
        )
        executed_sql = [call.args[0] for call in cursor.execute.call_args_list]
        self.assertTrue(
            any("DELETE FROM campaigns WHERE platform = ANY(%s) AND target_context LIKE 'cross_target:%%';" in s for s in executed_sql)
        )

        cursor.execute.reset_mock()
        cursor.fetchone.return_value = (1,)
        client.purge_expired_data(retention_days=30, dry_run=False)
        purge_camp_sql = cursor.execute.call_args_list[1].args[0]
        self.assertIn("c.target_context LIKE 'cross_target:%%'", purge_camp_sql)
        self.assertIn("jsonb_array_elements_text(c.account_ids)", purge_camp_sql)

    def test_duplicate_post_id_across_x_files_does_not_flag_solo_duplicate(self) -> None:
        tweet = {
            "tweet_id": "999",
            "author_id": "42",
            "text": "Das ist ein vollkommen normaler Kommentar mit mindestens dreissig Zeichen.",
            "hashtags": ["KI"],
            "urls": [],
            "created_at": "2026-05-01T10:00:00Z",
        }
        users = {"42": {"username": "solo_user", "name": "Solo"}}
        with tempfile.TemporaryDirectory() as tmp:
            f1 = Path(tmp) / "x_KI.json"
            f2 = Path(tmp) / "x_AI.json"
            f1.write_text(json.dumps({"hashtag": "KI", "source": "x_api", "tweets": [tweet], "users": users}), encoding="utf-8")
            f2.write_text(json.dumps({"hashtag": "AI", "source": "x_api", "tweets": [tweet], "users": users}), encoding="utf-8")
            _accs, posts, _ctxs, _ref = load_and_normalize_exports([f1, f2])
        self.assertEqual(len(posts), 1)

        # Even if detect_cross_target_duplicates receives raw duplicates directly, it deduplicates by post_id
        dup_posts = [
            {"post_id": "x:999", "platform": "x", "account_id": "x:42", "target_context": "hashtag:KI", "text": tweet["text"]},
            {"post_id": "x:999", "platform": "x", "account_id": "x:42", "target_context": "hashtag:AI", "text": tweet["text"]},
        ]
        per_acc, edges = detect_cross_target_duplicates(dup_posts)
        self.assertEqual(per_acc, {})
        self.assertEqual(edges, {})

    def test_x_auto_mode_never_silently_falls_back_to_sample(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing_session = Path(tmp) / "missing_session.json"
            with patch.dict(os.environ, {"X_BEARER_TOKEN": "", "X_DATA_SOURCE": "auto", "X_SESSION_FILE": str(missing_session)}, clear=False):
                status = resolve_x_source()
                self.assertEqual(status.resolved, "unconfigured")
                with self.assertRaises(ValueError):
                    fetch_x_hashtag_data("#Ukraine", max_tweets=5)

            existing_session = Path(tmp) / "session.json"
            existing_session.write_text("{}", encoding="utf-8")
            with (
                patch.dict(os.environ, {"X_BEARER_TOKEN": "", "X_DATA_SOURCE": "auto", "X_SESSION_FILE": str(existing_session)}, clear=False),
                patch("collectors.x_scraper.scrape_x_hashtag", side_effect=RuntimeError("429 rate limited")),
                self.assertRaises(RuntimeError),
            ):
                fetch_x_hashtag_data("#Ukraine", max_tweets=5)

    def test_run_analyze_files_rejects_sample_fallback_without_flag(self) -> None:
        sample_payload = {
            "hashtag": "Ukraine",
            "source": "sample_fallback",
            "fetched_at": "2026-05-01T12:00:00Z",
            "tweets": [
                {
                    "tweet_id": "1",
                    "author_id": "10",
                    "text": "Synthetic tweet text for test",
                    "created_at": "2026-05-01T11:00:00Z",
                }
            ],
            "users": {"10": {"username": "demo"}},
        }
        with tempfile.TemporaryDirectory() as tmp:
            raw_file = Path(tmp) / "x_Ukraine.json"
            raw_file.write_text(json.dumps(sample_payload), encoding="utf-8")
            with self.assertRaises(ValueError):
                run_analyze_files([raw_file])

    def test_scan_watchlist_cli_exits_nonzero_when_all_targets_fail(self) -> None:
        args = build_parser().parse_args(["scan-watchlist"])
        with (
            patch("main.run_scan_watchlist", return_value={"total": 2, "succeeded": 0, "failed": 2}),
            self.assertRaises(SystemExit) as ctx,
        ):
            _handle_scan_watchlist(args)
        self.assertEqual(ctx.exception.code, 1)


class TestIntelligenceAndGeoTruth(unittest.TestCase):
    def test_classify_post_framing_word_boundaries_and_urls(self) -> None:
        self.assertEqual(classify_post_framing("Ich war gestern im Kino"), ["neutral_analytical"])
        self.assertEqual(classify_post_framing("Das wurde gezielt gezeigt"), ["neutral_analytical"])
        self.assertEqual(classify_post_framing("CDU gewinnt Wahl"), ["neutral_analytical"])
        self.assertEqual(
            classify_post_framing("Bericht https://tagesschau.de/news", urls=["https://tagesschau.de/news"]),
            ["neutral_analytical"],
        )
        self.assertIn("escalation_fear", classify_post_framing("The war is escalating rapidly"))
        self.assertIn(
            "financial_lure",
            classify_post_framing("Check https://bonus.xyz/airdrop", urls=["https://bonus.xyz/airdrop"]),
        )

    def test_extract_clean_tokens_strips_lowercase_pii_placeholders(self) -> None:
        tokens = _extract_clean_tokens("Hey @alice check https://example.com mail@test.de +49 170 1234567 wichtig", set())
        low = [t.lower() for t in tokens]
        for placeholder in ("account", "link", "email", "nummer"):
            self.assertNotIn(placeholder, low)
        self.assertIn("wichtig", low)

    def test_discussed_contexts_keeps_distinct_subreddit_threads_separate(self) -> None:
        posts = [
            {
                "post_id": "reddit:c1",
                "platform": "reddit",
                "account_id": "reddit:a1",
                "target_context": "subreddit:worldnews",
                "raw_metadata": {"subreddit": "r/worldnews", "post_id": "t1", "post_title": "Thread Alpha"},
            },
            {
                "post_id": "reddit:c2",
                "platform": "reddit",
                "account_id": "reddit:a2",
                "target_context": "subreddit:worldnews",
                "raw_metadata": {"subreddit": "r/worldnews", "post_id": "t2", "post_title": "Thread Beta"},
            },
        ]
        accs = {
            "reddit:a1": {"bot_score": 80.0},
            "reddit:a2": {"bot_score": 75.0},
        }
        res = _compute_discussed_contexts(posts, accs)
        titles = {r["title"] for r in res}
        self.assertEqual(titles, {"Thread Alpha", "Thread Beta"})

    def test_geo_codes_us_states_and_slash_tags(self) -> None:
        for loc in (
            "Los Angeles, CA",
            "Chicago, IL",
            "Denver, CO",
            "Atlanta, GA",
            "Indianapolis, IN",
            "Baltimore, MD",
            "Phoenix, AZ",
            "Wilmington, DE",
            "New Orleans, LA",
        ):
            self.assertEqual(normalize_country_code(None, loc), "US", msg=loc)
        self.assertEqual(normalize_country_code(None, "Berlin, DE"), "DE")
        self.assertIsNone(normalize_country_code(None, "Dev / QA"))
        self.assertIsNone(normalize_country_code(None, "AI / ML"))
        self.assertEqual(normalize_country_code("CA"), "CA")
        self.assertEqual(normalize_country_code("IL"), "IL")

    def test_detect_language_ja_before_zh_and_uk_dominance(self) -> None:
        self.assertEqual(detect_language("日本語のニュースコメントです。とても面白い。"), "ja")
        self.assertEqual(detect_language("Das ist ein deutscher Kommentar über Київ in Europa."), "de")

    def test_fast_day_key_utc_and_invalid_dates(self) -> None:
        self.assertEqual(_fast_day_key("2026-05-01T23:30:00-05:00"), "2026-05-02")
        self.assertEqual(_fast_day_key("2026-99-99"), "")

    def test_extract_url_host_userinfo_and_trailing_dot(self) -> None:
        self.assertEqual(extract_url_host("https://user:pass@evil.xyz./path"), "evil.xyz")


class TestUITruthAndInteractions(unittest.TestCase):
    def test_globe_html_has_no_fabricated_sparkline(self) -> None:
        html_path = Path(__file__).resolve().parent.parent / "ui" / "components" / "globe_command" / "index.html"
        content = html_path.read_text(encoding="utf-8")
        self.assertNotIn("[0, 1, 0, 2, 1, 3]", content)

    def test_globe_arcs_require_real_origin_conflict_overlap(self) -> None:
        conflicts = [
            {
                "topic": "Ukraine / Russland",
                "shortLabel": "Ukraine / RU",
                "lat": 49.4,
                "lon": 31.4,
                "regionId": "europe",
                "color": "#EF4444",
                "originCountries": {"US": 2},
            },
            {
                "topic": "Taiwan / Indopazifik",
                "shortLabel": "Indopazifik",
                "lat": 23.7,
                "lon": 121.0,
                "regionId": "indopacific",
                "color": "#F59E0B",
                "originCountries": {},
            },
        ]
        # Global hotspots contain NG & CN, which did NOT post in either conflict
        hotspots = [{"iso2": "NG", "country": "Nigeria"}, {"iso2": "CN", "country": "China"}, {"iso2": "US", "country": "USA"}]
        arcs = _build_globe_arcs(conflicts, hotspots)
        self.assertEqual(len(arcs), 1)
        self.assertEqual(arcs[0]["fromIso"], "US")
        self.assertEqual(arcs[0]["topic"], "Ukraine / Russland")
        self.assertEqual(arcs[0]["accountCount"], 2)

        # No overlap -> zero arcs (no synthetic conflict-to-conflict fallback)
        conflicts[0]["originCountries"] = {}
        self.assertEqual(_build_globe_arcs(conflicts, hotspots), [])

    def test_content_insight_cache_does_not_collide_across_filter_scopes(self) -> None:
        accs = {"youtube:a1": {"bot_score": 80.0}, "x:a2": {"bot_score": 75.0}}
        yt_posts = [{"post_id": "p1", "platform": "youtube", "account_id": "youtube:a1", "target_context": "video:v1", "text": "Eskalation und Angriff drohen"}]
        x_posts = [{"post_id": "p2", "platform": "x", "account_id": "x:a2", "target_context": "hashtag:Crypto", "text": "Free Bitcoin Airdrop Wallet"}]
        ins_yt = resolve_scoped_content_insight(
            stored_insights={},
            snapshot_version=999,
            scope_type="global",
            scope_key="all",
            scope_label="Gesamtlagebild",
            posts=yt_posts,
            accounts_by_id=accs,
            filter_scope_key=("youtube",),
            use_stored=False,
        )
        ins_x = resolve_scoped_content_insight(
            stored_insights={},
            snapshot_version=999,
            scope_type="global",
            scope_key="all",
            scope_label="Gesamtlagebild",
            posts=x_posts,
            accounts_by_id=accs,
            filter_scope_key=("x",),
            use_stored=False,
        )
        self.assertIsNotNone(ins_yt)
        self.assertIsNotNone(ins_x)
        assert ins_yt is not None and ins_x is not None
        self.assertNotEqual(ins_yt["framing_profile"], ins_x["framing_profile"])

    def test_apptest_dossier_jump_from_posts_mode_and_filtered_compare(self) -> None:
        payload = _make_app_core_payload()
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

            # 1. Visit Investigation and switch to Posts mode
            at.sidebar.radio[0].set_value(VIEW_INVESTIGATION).run()
            self.assertFalse(at.exception)
            at.session_state["inv_mode_selector"] = INVESTIGATION_MODE_POSTS
            at.session_state["investigation_mode"] = INVESTIGATION_MODE_POSTS
            at.run()
            self.assertFalse(at.exception)

            # 2. Jump back to Overview and click "Dossier →" -> must land in Accounts mode
            at.sidebar.radio[0].set_value("Lagebild").run()
            dossier_buttons = [b for b in at.button if b.label == "Dossier →"]
            self.assertTrue(dossier_buttons)
            dossier_buttons[0].click().run()
            self.assertFalse(at.exception, f"Dossier jump from Posts mode failed: {at.exception}")
            self.assertEqual(at.session_state["active_view"], VIEW_INVESTIGATION)
            self.assertEqual(at.session_state["investigation_mode"], INVESTIGATION_MODE_ACCOUNTS)

            # 3. Navigate to Networks -> Benchmark and apply platform filter "YouTube"
            at.sidebar.radio[0].set_value(VIEW_NETWORKS).run()
            self.assertFalse(at.exception)
            at.session_state["networks_submode"] = "Quellen-Benchmark"
            at.session_state["gf_platform"] = "youtube"
            at.run()
            self.assertFalse(at.exception, f"Filtered Benchmark failed: {at.exception}")
            ms_list = [ms for ms in at.multiselect if str(ms.key or "").startswith("cmp_select_")]
            self.assertEqual(len(ms_list), 1)
            self.assertTrue(all("youtube" in str(opt).lower() or "yt" in str(opt).lower() for opt in ms_list[0].options))


if __name__ == "__main__":
    unittest.main(verbosity=2)
