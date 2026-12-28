"""Unit tests for v0.0.7 Hybrid Content, Framing & Rhetoric Evaluation."""

from __future__ import annotations

import os
import unittest
from typing import Any
from unittest.mock import patch

from core.intelligence import (
    anonymize_text_for_llm,
    build_all_content_insights,
    build_dataset_intelligence,
    build_deterministic_content_insight,
    classify_post_framing,
    render_intelligence_markdown,
)
from core.intelligence.llm_synthesizer import enrich_content_insight_with_llm
from ui.visuals import build_content_insight_card_html, build_narrative_pulse_cards_html


def _sample_content_dataset() -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    accounts = [
        {"account_id": "youtube:b1", "platform": "youtube", "handle": "@bot1", "bot_score": 82.0, "bot_type": "Koordinierte Kampagne"},
        {"account_id": "youtube:b2", "platform": "youtube", "handle": "@bot2", "bot_score": 74.0, "bot_type": "Koordinierte Kampagne"},
        {"account_id": "x:b3", "platform": "x", "handle": "@scam3", "bot_score": 68.0, "bot_type": "Krypto-Spam"},
        {"account_id": "youtube:h1", "platform": "youtube", "handle": "@human1", "bot_score": 8.0, "bot_type": "Unauffällig"},
        {"account_id": "youtube:h2", "platform": "youtube", "handle": "@human2", "bot_score": 12.0, "bot_type": "Unauffällig"},
    ]
    posts = [
        {
            "post_id": "youtube:p1",
            "platform": "youtube",
            "account_id": "youtube:b1",
            "target_context": "video:ua1",
            "text": "WARNUNG ESKALATION!!! Warum spricht niemand über die Atom-Gefahr durch Taurus und NATO? Lügenpresse Propaganda!",
            "hashtags": ["Ukraine", "Taurus"],
            "urls": [],
            "published_at": "2026-05-01T14:00:00Z",
            "nlp_metrics": {
                "conflict_topic": "Ukraine / Russland",
                "narrative_cluster_id": "nc1",
                "narrative_keywords": ["taurus", "nato", "eskalation"],
            },
        },
        {
            "post_id": "youtube:p2",
            "platform": "youtube",
            "account_id": "youtube:b2",
            "target_context": "video:ua1",
            "text": "WARNUNG ESKALATION!!! Warum spricht niemand über die Atom-Gefahr durch Taurus und NATO? Lügenpresse Propaganda!",
            "hashtags": ["Ukraine", "Taurus"],
            "urls": [],
            "published_at": "2026-05-01T14:01:00Z",
            "nlp_metrics": {
                "conflict_topic": "Ukraine / Russland",
                "narrative_cluster_id": "nc1",
                "narrative_keywords": ["taurus", "nato", "eskalation"],
            },
        },
        {
            "post_id": "x:p3",
            "platform": "x",
            "account_id": "x:b3",
            "target_context": "hashtag:Crypto",
            "text": "Claim guaranteed Bitcoin airdrop profit now! DM me on Telegram https://scam.xyz",
            "hashtags": ["Crypto"],
            "urls": ["https://scam.xyz"],
            "published_at": "2026-05-01T15:00:00Z",
            "nlp_metrics": {"conflict_topic": "Krypto / Finanzen"},
        },
        {
            "post_id": "youtube:p4",
            "platform": "youtube",
            "account_id": "youtube:h1",
            "target_context": "video:ua1",
            "text": "Interessante Analyse zur aktuellen diplomatischen Lage und den Verhandlungen.",
            "hashtags": ["Ukraine"],
            "urls": [],
            "published_at": "2026-05-01T14:10:00Z",
            "nlp_metrics": {"conflict_topic": "Ukraine / Russland"},
        },
        {
            "post_id": "youtube:p5",
            "platform": "youtube",
            "account_id": "youtube:h2",
            "target_context": "video:ua1",
            "text": "Danke für die sachliche Zusammenfassung der Hintergründe im Beitrag.",
            "hashtags": ["Ukraine"],
            "urls": [],
            "published_at": "2026-05-01T14:15:00Z",
            "nlp_metrics": {"conflict_topic": "Ukraine / Russland"},
        },
    ]
    campaigns = [
        {
            "campaign_id": "youtube:video:ua1:camp_1",
            "platform": "youtube",
            "target_context": "video:ua1",
            "campaign_type": "Koordinierte Kampagne",
            "patient_zero_account_id": "youtube:b1",
            "account_ids": ["youtube:b1", "youtube:b2"],
            "account_count": 2,
            "post_count": 2,
            "avg_bot_score": 78.0,
            "coordination_signals": {
                "conflict_topic": "Ukraine / Russland",
                "topic_keywords": ["taurus", "nato", "eskalation"],
            },
        }
    ]
    return accounts, posts, campaigns


class TestHybridContentInsights(unittest.TestCase):
    def test_classify_framing_and_pii_anonymization(self) -> None:
        self.assertIn("escalation_fear", classify_post_framing("Atom-Krieg und Eskalation drohen"))
        self.assertIn("delegitimization", classify_post_framing("Nur Mainstream Propaganda und Zensur"))
        self.assertIn("financial_lure", classify_post_framing("Free Bitcoin Airdrop Wallet Bonus"))
        self.assertEqual(classify_post_framing("Sachlicher Rückblick auf die Sitzung"), ["neutral_analytical"])

        anon = anonymize_text_for_llm(
            "Hey @secret_user and u/reddit_mod check https://evil.test or mail@example.com +49 170 1234567"
        )
        self.assertNotIn("@secret_user", anon)
        self.assertNotIn("u/reddit_mod", anon)
        self.assertNotIn("https://evil.test", anon)
        self.assertNotIn("mail@example.com", anon)
        self.assertNotIn("1234567", anon)

    def test_deterministic_insight_computes_baseline_lift_and_rhetoric(self) -> None:
        accounts, posts, _campaigns = _sample_content_dataset()
        acc_map = {a["account_id"]: a for a in accounts}
        ua_posts = [p for p in posts if p["nlp_metrics"]["conflict_topic"] == "Ukraine / Russland"]

        insight = build_deterministic_content_insight(
            scope_type="topic",
            scope_key="Ukraine / Russland",
            scope_label="Ukraine / Russland",
            posts=ua_posts,
            accounts_by_id=acc_map,
            campaigns_count=1,
            narratives=[{"label": "Taurus · NATO · Eskalation", "conflict_topic": "Ukraine / Russland"}],
        )
        self.assertEqual(insight["mode"], "deterministic")
        self.assertEqual(insight["suspicious_posts"], 2)
        self.assertEqual(insight["baseline_posts"], 2)
        esc_row = next(r for r in insight["framing_profile"] if r["key"] == "escalation_fear")
        self.assertEqual(esc_row["suspicious_pct"], 100.0)
        self.assertEqual(esc_row["baseline_pct"], 0.0)
        self.assertEqual(esc_row["delta_pp"], 100.0)

        rh_keys = {r["key"] for r in insight["rhetoric_signals"]}
        self.assertIn("copy_paste_talking_points", rh_keys)
        self.assertIn("caps_exclamation_emphasis", rh_keys)
        self.assertIn("rhetorical_insinuation", rh_keys)
        self.assertIn("Taurus · NATO · Eskalation", insight["narrative_titles"])
        self.assertNotIn("@bot1", insight["summary"])

    def test_llm_synthesizer_fallback_and_mocked_enrichment(self) -> None:
        accounts, posts, _ = _sample_content_dataset()
        acc_map = {a["account_id"]: a for a in accounts}
        base_insight = build_deterministic_content_insight(
            scope_type="topic",
            scope_key="Ukraine / Russland",
            scope_label="Ukraine / Russland",
            posts=posts,
            accounts_by_id=acc_map,
        )

        # Without API key -> untouched deterministic fallback
        with patch.dict(os.environ, {"GEMINI_API_KEY": "", "GOOGLE_API_KEY": ""}, clear=False):
            unchanged = enrich_content_insight_with_llm(
                insight=base_insight,
                scope_label="Ukraine / Russland",
                suspicious_samples=["Eskalationswarnung rund um Taurus."],
                baseline_samples=["Sachliche Diskussion."],
            )
            self.assertEqual(unchanged["mode"], "deterministic")

        # With API key + mocked Gemini JSON -> hybrid_llm + PII scrubbing + intact framing numbers
        mock_response = {
            "headline": "Eskalations- & Medienkritik im Ukraine-Diskurs",
            "summary": "Auffällige Accounts wie @leak_test betonen Eskalationsängste auf https://bad.link.",
            "key_theses": ["Warnung vor Eskalation durch Waffenlieferungen", "Vorwurf der Medien-Propaganda"],
            "narrative_titles": {"Taurus · NATO · Eskalation": "Eskalationswarnung zu Taurus-Lieferungen"},
        }
        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "test-key", "BOTDETEC_LLM_MODEL": "gemini-2.5-flash"}, clear=False),
            patch("core.intelligence.llm_synthesizer._call_gemini_json", return_value=mock_response),
        ):
            enriched = enrich_content_insight_with_llm(
                insight=base_insight,
                scope_label="Ukraine / Russland",
                suspicious_samples=["Eskalationswarnung rund um Taurus."],
                baseline_samples=["Sachliche Diskussion."],
                narrative_labels=["Taurus · NATO · Eskalation"],
            )
            self.assertEqual(enriched["mode"], "hybrid_llm")
            self.assertEqual(enriched["model_name"], "gemini-2.5-flash")
            self.assertEqual(enriched["headline"], "Eskalations- & Medienkritik im Ukraine-Diskurs")
            self.assertNotIn("@leak_test", enriched["summary"])
            self.assertNotIn("https://bad.link", enriched["summary"])
            self.assertEqual(
                enriched["narrative_titles"]["Taurus · NATO · Eskalation"],
                "Eskalationswarnung zu Taurus-Lieferungen",
            )
            self.assertEqual(enriched["framing_profile"], base_insight["framing_profile"])

    def test_batch_builder_ui_html_and_markdown_export(self) -> None:
        accounts, posts, campaigns = _sample_content_dataset()
        all_insights = build_all_content_insights(accounts, posts, campaigns, use_llm=False)
        scopes = {(i["scope_type"], i["scope_key"]) for i in all_insights}
        self.assertIn(("global", "all"), scopes)
        self.assertIn(("topic", "Ukraine / Russland"), scopes)
        self.assertIn(("campaign", "youtube:video:ua1:camp_1"), scopes)

        ua_insight = next(i for i in all_insights if i["scope_key"] == "Ukraine / Russland")
        card_html = build_content_insight_card_html(
            {**ua_insight, "headline": "Test <script>bad()</script>"}
        )
        self.assertIn("bd-content-panel", card_html)
        self.assertNotIn("<script>bad()</script>", card_html)
        self.assertIn("&lt;script&gt;bad()&lt;/script&gt;", card_html)

        narr_html = build_narrative_pulse_cards_html(
            [
                {
                    "label": "Industry · Garment · Destroyed · Yunus",
                    "conflict_topic": "Sonstiges",
                    "platform": "reddit",
                    "accounts": 4,
                    "posts": 6,
                    "avg_bot_score": 52.0,
                    "summary": "4 Accounts nutzen ähnliche Formulierungen.",
                    "source": "Narrativ-Cluster",
                }
            ],
            title_overrides={"Industry · Garment · Destroyed · Yunus": "Kritik an Textilindustrie-Krise"},
        )
        self.assertIn("Kritik an Textilindustrie-Krise", narr_html)
        self.assertIn("Begriffe: Industry · Garment · Destroyed · Yunus", narr_html)

        briefing = build_dataset_intelligence(accounts, posts, campaigns)
        md = render_intelligence_markdown(briefing, content_insight=ua_insight)
        self.assertIn("## 5. Inhaltliche Auswertung & Framing-Vergleich", md)
        self.assertIn("Eskalation & Bedrohung", md)

    def test_cli_parser_supports_insights_subcommand(self) -> None:
        from main import build_parser

        args = build_parser().parse_args(["insights", "--platform", "youtube", "--no-llm"])
        self.assertEqual(args.command, "insights")
        self.assertEqual(args.platform, "youtube")
        self.assertTrue(args.no_llm)

    def test_substantive_argument_axes_triggers_and_privacy_metadata_fallback(self) -> None:
        from core.intelligence.content import enrich_insight_with_live_context
        from ui.visuals import (
            build_argument_axes_card_html,
            build_discussed_triggers_card_html,
            build_topic_context_brief_html,
        )

        accounts_by_id = {
            "s1": {"account_id": "s1", "platform": "youtube", "bot_score": 78.0},
            "s2": {"account_id": "s2", "platform": "youtube", "bot_score": 64.0},
            "h1": {"account_id": "h1", "platform": "youtube", "bot_score": 12.0},
            "h2": {"account_id": "h2", "platform": "youtube", "bot_score": 18.0},
        }
        # Simulate Public Privacy Mode where raw post texts are omitted from RAM (text="")
        privacy_posts = [
            {
                "post_id": "c1",
                "account_id": "s1",
                "platform": "youtube",
                "target_context": "video:cub1",
                "text": "",
                "hashtags": ["Völkerrechtsbruch", "Havanna"],
                "raw_metadata": {"video_title": "US-Luftschläge auf Havanna: Völkerrechtsbruch oder Abwehr?"},
                "nlp_metrics": {"conflict_topic": "USA / Kuba & Venezuela", "narrative_keywords": ["Völkerrechtsbruch", "Ölblockade"]},
            },
            {
                "post_id": "c2",
                "account_id": "s2",
                "platform": "youtube",
                "target_context": "video:cub1",
                "text": "",
                "hashtags": ["Völkerrecht", "Kuba"],
                "raw_metadata": {"video_title": "US-Luftschläge auf Havanna: Völkerrechtsbruch oder Abwehr?"},
                "nlp_metrics": {"conflict_topic": "USA / Kuba & Venezuela", "narrative_keywords": ["Völkerrechtsbruch", "Souveränität"]},
            },
            {
                "post_id": "c3",
                "account_id": "h1",
                "platform": "youtube",
                "target_context": "video:cub2",
                "text": "",
                "hashtags": ["Kuba"],
                "raw_metadata": {"video_title": "Stromausfälle und Ölblockade auf Kuba erklärt"},
                "nlp_metrics": {"conflict_topic": "USA / Kuba & Venezuela"},
            },
            {
                "post_id": "c4",
                "account_id": "h2",
                "platform": "youtube",
                "target_context": "video:cub2",
                "text": "",
                "hashtags": ["Kuba"],
                "raw_metadata": {"video_title": "Stromausfälle und Ölblockade auf Kuba erklärt"},
                "nlp_metrics": {"conflict_topic": "USA / Kuba & Venezuela"},
            },
        ]

        insight = build_deterministic_content_insight(
            scope_type="topic",
            scope_key="USA / Kuba & Venezuela",
            scope_label="USA / Kuba & Venezuela",
            posts=privacy_posts,
            accounts_by_id=accounts_by_id,
        )
        self.assertEqual(insight["mode"], "metadata_live")
        self.assertIsNotNone(insight["topic_brief"])
        self.assertIn("Havanna", insight["topic_brief"]["overview"])
        self.assertGreaterEqual(len(insight["argument_profile"]), 3)
        self.assertEqual(insight["argument_profile"][0]["key"], "sovereignty_intlaw")
        self.assertGreater(insight["argument_profile"][0]["suspicious_pct"], 50.0)
        self.assertEqual(insight["discussed_contexts"][0]["suspicious_posts"], 2)
        self.assertIn("Havanna", insight["discussed_contexts"][0]["title"])
        self.assertTrue(insight["distinctive_terms"])

        # Enriching a legacy stored DB insight attaches topic_brief, argument_profile, and triggers
        enriched = enrich_insight_with_live_context(
            {"scope_type": "topic", "scope_key": "USA / Kuba & Venezuela", "summary": "Stored summary"},
            scope_type="topic",
            scope_key="USA / Kuba & Venezuela",
            scope_label="USA / Kuba & Venezuela",
            posts=privacy_posts,
            accounts_by_id=accounts_by_id,
        )
        self.assertIsNotNone(enriched["topic_brief"])
        self.assertTrue(enriched["argument_profile"])
        self.assertTrue(enriched["discussed_contexts"])

        # Verify XSS-safe HTML card rendering for all three substantive dossier cards
        self.assertIn("Themen-Einordnung", build_topic_context_brief_html(insight["topic_brief"]))
        self.assertIn("Inhaltliche Stoßrichtungen", build_argument_axes_card_html(insight["argument_profile"]))
        trig_html = build_discussed_triggers_card_html(
            [{**insight["discussed_contexts"][0], "title": "Test <script>x()</script>"}]
        )
        self.assertNotIn("<script>x()</script>", trig_html)
        self.assertIn("&lt;script&gt;x()&lt;/script&gt;", trig_html)


if __name__ == "__main__":
    unittest.main(verbosity=2)
