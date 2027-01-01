"""Unit tests for v0.0.6 Theater Command conflict intelligence and SVG UI visuals."""

from __future__ import annotations

import unittest
from typing import Any

from core.intelligence import build_dataset_intelligence
from ui.visuals import (
    build_conflict_card_html,
    build_mini_arc_gauge_svg,
    build_narrative_pulse_cards_html,
    build_orientation_strip_html,
    build_platform_split_bar_html,
    build_radial_gauge_svg,
    build_sparkline_svg,
    build_theater_hero_banner_html,
)


def _sample_conflict_dataset() -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    accounts = [
        {
            "account_id": "youtube:u1",
            "platform": "youtube",
            "handle": "@bot_ua",
            "bot_score": 82.0,
            "bot_type": "Koordinierte Kampagne",
            "indicators": {
                "signals": [{"name": "narrative_cluster_coordination", "weight": 20.0, "strong": True}]
            },
            "profile_metadata": {"country": "RU"},
        },
        {
            "account_id": "x:u2",
            "platform": "x",
            "handle": "@bot_x",
            "bot_score": 65.0,
            "bot_type": "Wiederkehrendes Krypto-/Link-Spam-Muster",
            "indicators": {
                "signals": [{"name": "suspicious_url_or_scam_cta", "weight": 22.0, "strong": True}]
            },
            "profile_metadata": {"country": "DE"},
        },
        {
            "account_id": "reddit:u3",
            "platform": "reddit",
            "handle": "u/normal_user",
            "bot_score": 12.0,
            "bot_type": "Unauffällig",
            "indicators": {"signals": []},
            "profile_metadata": {},
        },
    ]
    posts = [
        {
            "post_id": "youtube:p1",
            "platform": "youtube",
            "account_id": "youtube:u1",
            "target_context": "video:ua1",
            "text": "Ukraine NATO Taurus Eskalation",
            "hashtags": ["Ukraine", "Taurus"],
            "urls": [],
            "published_at": "2026-05-01T14:00:00Z",
            "nlp_metrics": {
                "conflict_topic": "Ukraine / Russland",
                "narrative_cluster_id": "nc1",
                "narrative_keywords": ["taurus", "nato"],
            },
            "raw_metadata": {"video_title": "Ukraine Analyse"},
        },
        {
            "post_id": "x:p2",
            "platform": "x",
            "account_id": "x:u2",
            "target_context": "hashtag:Ukraine",
            "text": "Ukraine crypto drop https://drop.xyz",
            "hashtags": ["Ukraine"],
            "urls": ["https://drop.xyz"],
            "published_at": "2026-05-02T15:00:00Z",
            "nlp_metrics": {"conflict_topic": "Ukraine / Russland"},
            "raw_metadata": {"hashtag": "#Ukraine"},
        },
        {
            "post_id": "reddit:p3",
            "platform": "reddit",
            "account_id": "reddit:u3",
            "target_context": "subreddit:gaza",
            "text": "Diskussion zu Nahost und Gaza",
            "hashtags": ["Gaza"],
            "urls": [],
            "published_at": "2026-05-02T16:00:00Z",
            "nlp_metrics": {"conflict_topic": "Nahost / Israel-Gaza"},
            "raw_metadata": {"subreddit": "r/gaza"},
        },
    ]
    campaigns = [
        {
            "campaign_id": "youtube:video:ua1:camp_1",
            "platform": "youtube",
            "target_context": "video:ua1",
            "campaign_type": "Koordinierte Kampagne",
            "patient_zero_account_id": "youtube:u1",
            "account_ids": ["youtube:u1"],
            "account_count": 3,
            "post_count": 5,
            "avg_bot_score": 82.0,
            "coordination_signals": {
                "conflict_topic": "Ukraine / Russland",
                "topic_keywords": ["taurus", "nato", "eskalation"],
            },
        }
    ]
    return accounts, posts, campaigns


class TestTheaterCommandIntelligence(unittest.TestCase):
    def test_enriched_conflict_breakdown_matrix_and_sankey(self) -> None:
        accounts, posts, campaigns = _sample_conflict_dataset()
        briefing = build_dataset_intelligence(accounts, posts, campaigns)
        narr = briefing["narratives"]

        breakdown = narr["conflict_breakdown"]
        self.assertGreaterEqual(len(breakdown), 2)
        ua_row = next(r for r in breakdown if r["topic"] == "Ukraine / Russland")
        self.assertEqual(ua_row["suspicious"], 2)
        self.assertEqual(ua_row["high_risk"], 1)
        self.assertEqual(ua_row["campaigns"], 1)
        self.assertGreater(ua_row["threat_score"], 50.0)
        self.assertEqual(ua_row["platforms"]["youtube"], 1)
        self.assertEqual(ua_row["platforms"]["x"], 1)
        self.assertEqual(ua_row["daily_sparkline"], [1, 1])
        self.assertIn("taurus", ua_row["top_keywords"])

        active_narratives = narr["active_narratives"]
        self.assertGreaterEqual(len(active_narratives), 1)
        first_narr = active_narratives[0]
        self.assertEqual(first_narr["avg_bot_score"], 82.0)
        self.assertTrue(first_narr["summary"])
        self.assertIn("YouTube", first_narr["summary"])
        self.assertNotIn("@bot_ua", first_narr["summary"])

        matrix = narr["conflict_platform_matrix"]
        self.assertIn("Ukraine / Russland", matrix["topics"])
        self.assertEqual(matrix["platforms"], ["youtube", "x", "reddit"])

        sankey = narr["sankey_flows"]
        self.assertTrue(len(sankey["nodes"]) >= 3)
        self.assertTrue(len(sankey["links"]) >= 2)
        node_groups = {n["group"] for n in sankey["nodes"]}
        self.assertEqual(node_groups, {"platform", "narrative", "motive"})
        plat_labels = {n["label"] for n in sankey["nodes"] if n["group"] == "platform"}
        self.assertEqual(plat_labels, {"YouTube", "X"})

    def test_narrative_cluster_uses_real_avg_score_and_plain_summary(self) -> None:
        accounts = [
            {"account_id": "reddit:a1", "platform": "reddit", "handle": "u/s1", "bot_score": 60.0},
            {"account_id": "reddit:a2", "platform": "reddit", "handle": "u/s2", "bot_score": 20.0},
        ]
        posts = [
            {
                "post_id": "reddit:p1",
                "platform": "reddit",
                "account_id": "reddit:a1",
                "target_context": "subreddit:worldnews",
                "text": "Industry garment factory report",
                "published_at": "2026-05-01T12:00:00Z",
                "nlp_metrics": {
                    "conflict_topic": "Allgemein / Sonstiges",
                    "narrative_cluster_id": "nc_garment",
                    "narrative_keywords": ["industry", "garment", "destroyed", "yunus"],
                },
                "raw_metadata": {"subreddit": "r/worldnews"},
            },
            {
                "post_id": "reddit:p2",
                "platform": "reddit",
                "account_id": "reddit:a2",
                "target_context": "subreddit:worldnews",
                "text": "Garment industry destroyed",
                "published_at": "2026-05-01T12:05:00Z",
                "nlp_metrics": {
                    "conflict_topic": "Allgemein / Sonstiges",
                    "narrative_cluster_id": "nc_garment",
                    "narrative_keywords": ["industry", "garment", "destroyed", "yunus"],
                },
                "raw_metadata": {"subreddit": "r/worldnews"},
            },
        ]
        briefing = build_dataset_intelligence(accounts, posts, campaigns=[])
        active = briefing["narratives"]["active_narratives"]
        self.assertEqual(len(active), 1)
        cluster_item = active[0]
        self.assertEqual(cluster_item["source"], "Narrativ-Cluster")
        self.assertEqual(cluster_item["avg_bot_score"], 40.0)
        self.assertIn("2 Accounts", cluster_item["summary"])
        self.assertIn("Reddit", cluster_item["summary"])
        self.assertIn("r/worldnews", cluster_item["summary"])
        self.assertNotIn("u/s1", cluster_item["summary"])

        # Verify 0-suspicious cluster phrasing avoids paradoxical "0 auffällig ... auffällig"
        benign_accounts = [
            {"account_id": "youtube:b1", "platform": "youtube", "handle": "@b1", "bot_score": 5.0},
            {"account_id": "youtube:b2", "platform": "youtube", "handle": "@b2", "bot_score": 10.0},
        ]
        benign_posts = [
            {
                "post_id": "youtube:bp1",
                "platform": "youtube",
                "account_id": "youtube:b1",
                "target_context": "video:v1",
                "text": "Same comment text here",
                "published_at": "2026-05-01T12:00:00Z",
                "nlp_metrics": {
                    "conflict_topic": "Sonstiges",
                    "narrative_cluster_id": "nc_benign",
                    "narrative_keywords": ["alpha", "beta"],
                },
            },
            {
                "post_id": "youtube:bp2",
                "platform": "youtube",
                "account_id": "youtube:b2",
                "target_context": "video:v1",
                "text": "Same comment text here",
                "published_at": "2026-05-01T12:02:00Z",
                "nlp_metrics": {
                    "conflict_topic": "Sonstiges",
                    "narrative_cluster_id": "nc_benign",
                    "narrative_keywords": ["alpha", "beta"],
                },
            },
        ]
        benign_briefing = build_dataset_intelligence(
            benign_accounts,
            benign_posts,
            campaigns=[],
            context_labels={"video:v1": "YT · Ein extrem langer YouTube Videotitel ueber Politik und Medien"},
        )
        b_item = benign_briefing["narratives"]["active_narratives"][0]
        self.assertIn("bisher unauffällig", b_item["summary"])
        self.assertNotIn("YT · ", b_item["summary"])
        self.assertIn("…»", b_item["summary"])


class TestTheaterCommandVisuals(unittest.TestCase):
    def test_svg_generators_handle_bounds_and_empty_inputs(self) -> None:
        empty_spark = build_sparkline_svg([], color="#38BDF8", grad_id="g0")
        self.assertIn("<svg", empty_spark)
        self.assertIn("<polyline", empty_spark)

        flat_spark = build_sparkline_svg([0, 0, 0], color="#EF4444", grad_id="g1")
        self.assertIn("<polygon", flat_spark)

        gauge = build_radial_gauge_svg(142.5, level_label="KRITISCH", color="#EF4444")
        self.assertIn(">100</text>", gauge)
        self.assertIn("KRITISCH", gauge)

        mini = build_mini_arc_gauge_svg(-10.0, color="#14B8A6")
        self.assertIn(">0%</text>", mini)

        mini_score = build_mini_arc_gauge_svg(64.2, color="#F59E0B", suffix="")
        self.assertIn(">64</text>", mini_score)

    def test_html_card_builders_escape_untrusted_text(self) -> None:
        intro_html = build_orientation_strip_html()
        self.assertIn("bd-intro-strip", intro_html)
        self.assertIn("Bot Detector", intro_html)
        self.assertIn("Konflikt wählen", intro_html)

        plat_bar = build_platform_split_bar_html({"youtube": 4, "x": 2, "reddit": 1})
        self.assertIn("YT 4", plat_bar)
        self.assertIn("X 2", plat_bar)

        card_html = build_conflict_card_html(
            {
                "topic": "Test <script>",
                "bot_rate_pct": 38.4,
                "suspicious": 12,
                "accounts": 30,
                "campaigns": 2,
                "daily_sparkline": [1, 3, 2, 5],
                "platforms": {"youtube": 8, "x": 4, "reddit": 0},
                "top_keywords": ["alpha", "<b>tag</b>"],
            },
            is_active=True,
            card_idx=0,
        )
        self.assertIn("bd-conflict-card-active", card_html)
        self.assertIn("auffällig", card_html)
        self.assertNotIn("<script>", card_html)
        self.assertIn("&lt;script&gt;", card_html)

        narr_html = build_narrative_pulse_cards_html(
            [
                {
                    "label": "Taurus · NATO",
                    "conflict_topic": "Ukraine / Russland",
                    "platform": "youtube",
                    "accounts": 14,
                    "posts": 29,
                    "avg_bot_score": 78.0,
                    "source": "Kampagne",
                    "summary": "Koordinierte Kampagne <script>x</script> auf YouTube.",
                }
            ]
        )
        self.assertIn("bd-narr-card-grid", narr_html)
        self.assertIn(">78</text>", narr_html)
        self.assertIn("Ø Score", narr_html)
        self.assertIn("bd-narr-card-desc", narr_html)
        self.assertNotIn("<script>x</script>", narr_html)
        self.assertIn("&lt;script&gt;x&lt;/script&gt;", narr_html)

        hero_html = build_theater_hero_banner_html(
            "Ukraine / Russland",
            {
                "suspicious_count": 42,
                "high_risk_count": 18,
                "suspicious_rate_pct": 38.4,
                "campaigns_count": 4,
                "total_posts": 310,
                "avg_score": 54.2,
                "risk_level": "KRITISCH",
            },
            {"threat_score": 76.0, "top_keywords": ["taurus", "nato"]},
            {"direction": "Steigend", "delta_pp": 12.4, "days_covered": 14},
        )
        self.assertIn("bd-theater-hero", hero_html)
        self.assertIn(">76</text>", hero_html)
        self.assertIn("+12.4 Pp.", hero_html)


class TestGlobeAndConstellationStages(unittest.TestCase):
    def test_earth_dot_matrix_decodes_cleanly(self) -> None:
        import base64

        from ui.globe_data import EARTH_DOTS_B64, EARTH_DOTS_COUNT, NIGHT_CITY_HUBS

        raw = base64.b64decode(EARTH_DOTS_B64)
        self.assertEqual(len(raw), EARTH_DOTS_COUNT * 3)
        self.assertGreater(EARTH_DOTS_COUNT, 1500)
        self.assertGreater(len(NIGHT_CITY_HUBS), 20)

    def test_3d_globe_stage_payload_and_xss_safe_html(self) -> None:
        from ui.globe_stage import build_globe_command_stage_html, build_globe_stage_payload

        accounts, posts, campaigns = _sample_conflict_dataset()
        briefing = build_dataset_intelligence(accounts, posts, campaigns)
        payload = build_globe_stage_payload(
            briefing=briefing,
            total_accounts_all=len(accounts),
            total_posts_all=len(posts),
            available_topics=["Ukraine / Russland", "Nahost / Israel-Gaza"],
        )
        self.assertGreaterEqual(len(payload["conflicts"]), 2)
        self.assertGreaterEqual(len(payload["arcs"]), 1)
        self.assertEqual(payload["conflicts"][0]["topic"], "Ukraine / Russland")
        self.assertGreaterEqual(len(payload["narratives"]), 1)
        self.assertEqual(payload["narratives"][0]["avgScore"], 82)
        self.assertTrue(payload["narratives"][0]["summary"])

        stage_html = build_globe_command_stage_html(payload)
        self.assertIn("globeCanvas", stage_html)
        self.assertIn("KONFLIKT-BRENNPUNKTE", stage_html.upper())
        self.assertIn("% = AUFFÄLLIG", stage_html)
        self.assertIn("riskChip", stage_html)
        # Verify closing-script XSS protection
        payload["riskLevel"] = "</script><script>alert(1)</script>"
        safe_html = build_globe_command_stage_html(payload)
        self.assertNotIn("</script><script>alert(1)", safe_html)

    def test_3d_globe_pins_cuba_and_separates_non_conflict_topics(self) -> None:
        from ui.globe_stage import build_globe_stage_payload
        from ui.visuals import build_theater_hero_banner_html

        fake_briefing = {
            "summary": {"suspicious_count": 14, "suspicious_rate_pct": 25.0, "high_risk_rate_pct": 10.0},
            "narratives": {
                "conflict_breakdown": [
                    {"topic": "USA / Kuba & Venezuela", "bot_rate_pct": 42.0, "suspicious": 6, "accounts": 14},
                    {"topic": "Deutschland & Europa", "bot_rate_pct": 12.0, "suspicious": 4, "accounts": 33},
                    {"topic": "Krypto / Finanzen", "bot_rate_pct": 88.0, "suspicious": 4, "accounts": 5},
                ],
                "active_narratives": [],
            },
            "trends": {"direction": "Steigend", "delta_pp": 4.2},
            "origin": {"country_hotspots": [{"iso2": "US"}]},
        }
        payload = build_globe_stage_payload(
            briefing=fake_briefing,
            total_accounts_all=52,
            total_posts_all=90,
            available_topics=["USA / Kuba & Venezuela", "Deutschland & Europa", "Krypto / Finanzen", "Iran"],
        )
        pinned_topics = [c["topic"] for c in payload["conflicts"]]
        self.assertEqual(pinned_topics, ["USA / Kuba & Venezuela"])
        self.assertAlmostEqual(payload["conflicts"][0]["lat"], 23.1, places=1)
        # Top pill bar contains geopolitical conflicts only
        self.assertIn("Iran / Persischer Golf", payload["topicPills"])
        self.assertNotIn("Deutschland & Europa", payload["topicPills"])
        self.assertNotIn("Krypto / Finanzen", payload["topicPills"])
        # Non-conflict themes live in their own separated nonConflicts bucket
        non_conf_topics = [c["topic"] for c in payload["nonConflicts"]]
        self.assertIn("Deutschland & Europa", non_conf_topics)
        self.assertIn("Sonstiges", non_conf_topics)
        # Theater hero banner distinguishes conflict vs non-conflict eyebrow
        self.assertIn(
            "THEMEN-DOSSIER · KEIN KONFLIKT",
            build_theater_hero_banner_html("Deutschland & Europa", {}, None, {}),
        )
        self.assertIn(
            "KONFLIKTFELD-DOSSIER",
            build_theater_hero_banner_html("USA / Kuba & Venezuela", {}, None, {}),
        )

    def test_live_physics_constellation_payload_and_html(self) -> None:
        from ui.constellation_stage import build_constellation_payload, build_constellation_stage_html

        accounts, posts, campaigns = _sample_conflict_dataset()
        accounts_by_id = {a["account_id"]: a for a in accounts}
        payload, _ = build_constellation_payload(
            campaigns[0],
            accounts_by_id,
            posts,
            title="Test Konstellation",
            privacy_mode=True,
        )
        self.assertEqual(len(payload["nodes"]), 1)
        self.assertTrue(payload["nodes"][0]["isPz"])
        html_out = build_constellation_stage_html(payload)
        self.assertIn("stepPhysics", html_out)
        self.assertIn("Test Konstellation", html_out)

    def test_offline_vector_coastlines_and_region_resolvers(self) -> None:
        import base64

        from ui.globe_data import (
            COASTLINE_PATHS_B64,
            COASTLINE_VERTEX_COUNT,
            COUNTRY_BORDER_VERTEX_COUNT,
            COUNTRY_BORDERS_B64,
            GLOBE_REGIONS,
            get_country_centroid,
            resolve_region_for_coords,
            resolve_region_for_iso2,
        )

        raw_coasts = base64.b64decode(COASTLINE_PATHS_B64)
        raw_borders = base64.b64decode(COUNTRY_BORDERS_B64)
        self.assertEqual(len(raw_coasts), COASTLINE_VERTEX_COUNT * 3)
        self.assertEqual(len(raw_borders), COUNTRY_BORDER_VERTEX_COUNT * 3)
        self.assertGreater(COASTLINE_VERTEX_COUNT, 1500)
        self.assertGreater(COUNTRY_BORDER_VERTEX_COUNT, 800)

        # Decode sample vertices and verify lat/lon stay within valid geographic bounds
        for blob in (raw_coasts[:300], raw_borders[:300]):
            for i in range(0, len(blob), 3):
                v = (blob[i] << 16) | (blob[i + 1] << 8) | blob[i + 2]
                lat = ((v >> 12) & 0x7FF) * (180.0 / 2047.0) - 90.0
                lon = (v & 0xFFF) * (360.0 / 4095.0) - 180.0
                self.assertGreaterEqual(lat, -90.1)
                self.assertLessEqual(lat, 90.1)
                self.assertGreaterEqual(lon, -180.1)
                self.assertLessEqual(lon, 180.1)

        self.assertEqual(len(GLOBE_REGIONS), 5)
        self.assertEqual(resolve_region_for_coords(49.4, 31.4), "europe")
        self.assertEqual(resolve_region_for_coords(31.5, 34.8), "mena")
        self.assertEqual(resolve_region_for_coords(32.4, 53.6), "mena")
        self.assertEqual(resolve_region_for_coords(23.1, -82.4), "americas")
        self.assertEqual(resolve_region_for_coords(23.7, 121.0), "indopacific")
        self.assertEqual(resolve_region_for_iso2("DE"), "europe")
        self.assertEqual(resolve_region_for_iso2("IR"), "mena")
        self.assertIsNotNone(get_country_centroid("UA"))

    def test_globe_payload_includes_regions_country_nodes_and_zoom_controls(self) -> None:
        from ui.globe_stage import build_globe_command_stage_html, build_globe_stage_payload

        accounts, posts, campaigns = _sample_conflict_dataset()
        briefing = build_dataset_intelligence(accounts, posts, campaigns)
        payload = build_globe_stage_payload(
            briefing=briefing,
            total_accounts_all=len(accounts),
            total_posts_all=len(posts),
            available_topics=["Ukraine / Russland", "Nahost / Israel-Gaza"],
        )
        self.assertEqual(len(payload["regions"]), 5)
        region_by_id = {r["id"]: r for r in payload["regions"]}
        self.assertTrue(region_by_id["europe"]["hasActivity"])
        self.assertGreaterEqual(region_by_id["europe"]["conflictCount"], 1)
        self.assertGreaterEqual(len(payload["countryNodes"]), 2)
        isos = {cn["iso2"] for cn in payload["countryNodes"]}
        self.assertIn("RU", isos)
        self.assertIn("DE", isos)
        self.assertEqual(payload["conflicts"][0]["regionId"], "europe")
        self.assertIn("fromRegion", payload["arcs"][0])
        self.assertIn("toRegion", payload["arcs"][0])

        html_out = build_globe_command_stage_html(payload)
        self.assertIn("coastlinePathsB64", html_out)
        self.assertIn("countryBordersB64", html_out)
        self.assertIn("sectorBar", html_out)
        self.assertIn("zoomReadout", html_out)
        self.assertIn("screenToLatLon", html_out)

    def test_world_map_regional_presets_and_country_click_zoom(self) -> None:
        from ui.geo import (
            WORLD_MAP_REGION_PRESETS,
            build_country_stats_dataframe,
            build_world_map_figure,
            extract_selected_country_iso2,
        )

        accounts, _, _ = _sample_conflict_dataset()
        country_df, _ = build_country_stats_dataframe(accounts)

        self.assertIn("Nahost & Persischer Golf", WORLD_MAP_REGION_PRESETS)
        self.assertIn("Osteuropa & Ukraine", WORLD_MAP_REGION_PRESETS)

        fig_mena = build_world_map_figure(country_df, region_preset="Nahost & Persischer Golf")
        self.assertEqual(list(fig_mena.layout.geo.lataxis.range), [12.0, 43.0])
        self.assertEqual(list(fig_mena.layout.geo.lonaxis.range), [25.0, 65.0])

        fig_zoom = build_world_map_figure(country_df, focus_iso2="DE")
        self.assertEqual(fig_zoom.layout.geo.projection.type, "mercator")
        self.assertAlmostEqual(fig_zoom.layout.geo.center.lat, 51.2, places=1)
        # Choropleth + cyan focus marker trace
        self.assertEqual(len(fig_zoom.data), 2)

        # Selection parsing works from both customdata and ISO-3 location fallback
        self.assertEqual(
            extract_selected_country_iso2({"selection": {"points": [{"customdata": ["DE", "Deutschland"]}]}}),
            "DE",
        )
        self.assertEqual(
            extract_selected_country_iso2({"selection": {"points": [{"location": "RUS"}]}}),
            "RU",
        )
        self.assertIsNone(extract_selected_country_iso2({"selection": {"points": []}}))


if __name__ == "__main__":
    unittest.main(verbosity=2)
