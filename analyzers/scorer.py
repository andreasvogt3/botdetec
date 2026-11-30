"""Weighted bot scoring (0-100), false-positive protection, and bot-type classification."""

from __future__ import annotations

from typing import Any, Mapping, Optional, Sequence

BOT_TYPE_CRYPTO_SPAM = "Krypto/Phishing-Spam"
BOT_TYPE_CAMPAIGN = "Koordinierte Kampagne / Astroturfing"
BOT_TYPE_ENGAGEMENT = "Engagement-Farming"
BOT_TYPE_CLICKBAIT = "Klick-Bait/Malware"
BOT_TYPE_BENIGN = "Unauffällig"


class BotScorer:
    """Combines NLP and behavioral features into a calibrated 0-100 bot score.

    Enforces a multi-signal false-positive gate so no single isolated heuristic
    (such as ironic ``#Satire`` usage or an established YouTube channel with 0
    uploaded videos) can trigger a high bot score on its own.
    """

    def compute_score(
        self,
        nlp_features: Mapping[str, Any],
        behavior_features: Mapping[str, Any],
    ) -> float:
        """Calculate a calibrated bot score in the range [0.0, 100.0]."""
        result = self.score_account(
            platform=str(behavior_features.get("platform") or "unknown"),
            account_behavior=behavior_features,
            account_posts_nlp=[nlp_features] if nlp_features else [],
        )
        return float(result["bot_score"])

    def classify_bot_type(
        self,
        score: float,
        features: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Classify bot type from score and aggregated feature flags."""
        bot_type = self._determine_bot_type(
            bot_score=score,
            strong_signal_count=int(features.get("strong_signal_count", 0)),
            behavior=features,
            nlp_summary=features,
        )
        return {
            "is_bot": score >= 70.0,
            "bot_score": round(score, 2),
            "bot_type": bot_type,
        }

    def score_account(
        self,
        platform: str,
        account_behavior: Mapping[str, Any],
        account_posts_nlp: Sequence[Mapping[str, Any]],
        *,
        ml_anomaly: Optional[Mapping[str, Any]] = None,
        ml_calibration: Optional[Mapping[str, Any]] = None,
    ) -> dict[str, Any]:
        """Score an account using NLP, behavioral, temporal-entropy, co-activity, and ML signals.

        Returns:
            Dictionary with ``bot_score`` (0-100), ``bot_type``, and structured
            ``indicators`` JSON ready for storage in ``accounts.indicators``.
        """
        signals: list[dict[str, Any]] = []

        def add_signal(name: str, weight: float, reason: str, strong: bool = True) -> None:
            signals.append(
                {
                    "name": name,
                    "weight": round(weight, 2),
                    "strong": strong,
                    "reason": reason,
                }
            )

        # --- Aggregate NLP metrics across the account's posts ---
        hijacking_scores = [
            float(m.get("hashtag_hijacking_score") or 0.0) for m in account_posts_nlp
        ]
        max_hijacking = max(hijacking_scores, default=0.0)
        max_heterogeneity = max(
            (float(m.get("hashtag_heterogeneity") or 0.0) for m in account_posts_nlp),
            default=0.0,
        )
        max_hashtag_count = max(
            (int(m.get("hashtag_count") or 0) for m in account_posts_nlp),
            default=0,
        )
        target_sims = [
            float(m["target_hashtag_similarity"])
            for m in account_posts_nlp
            if m.get("target_hashtag_similarity") is not None
        ]
        min_target_sim = min(target_sims) if target_sims else None
        clusters = sorted(
            {
                str(m["cluster_id"])
                for m in account_posts_nlp
                if m.get("cluster_id")
            }
        )
        max_cluster_accounts = max(
            (int(m.get("cluster_account_count") or 0) for m in account_posts_nlp),
            default=0,
        )
        narrative_clusters = sorted(
            {
                str(m["narrative_cluster_id"])
                for m in account_posts_nlp
                if m.get("narrative_cluster_id")
            }
        )
        max_narrative_accounts = max(
            (int(m.get("narrative_account_count") or 0) for m in account_posts_nlp),
            default=0,
        )
        narrative_sims = [
            float(m["narrative_avg_similarity"])
            for m in account_posts_nlp
            if m.get("narrative_avg_similarity") is not None
        ]
        max_narrative_sim = max(narrative_sims) if narrative_sims else None

        # --- 1. Account age signals ---
        age_days = account_behavior.get("account_age_days")
        if account_behavior.get("is_very_young_account"):
            add_signal(
                "very_young_account",
                18.0,
                f"Sehr junger Account ({age_days:.1f} Tage alt, < 14 Tage).",
                strong=True,
            )
        elif account_behavior.get("is_young_account"):
            add_signal(
                "young_account",
                10.0,
                f"Junger Account ({age_days:.1f} Tage alt, < 30 Tage).",
                strong=True,
            )

        # --- 2. Handle pattern ---
        if account_behavior.get("has_numeric_handle"):
            add_signal(
                "numeric_handle",
                14.0,
                f"Auffälliges numerisches Handle-Muster (Ziffernfolge: {account_behavior.get('trailing_digit_run')}, Ziffernanteil: {account_behavior.get('digit_ratio'):.0%}).",
                strong=True,
            )

        # --- 3. Platform-specific profile signals ---
        if platform == "x":
            if account_behavior.get("is_default_avatar"):
                add_signal(
                    "default_avatar",
                    14.0,
                    "Standard-Profilbild (Default-Avatar) aktiv.",
                    strong=True,
                )
            if account_behavior.get("suspicious_follow_ratio"):
                ratio = account_behavior.get("follower_following_ratio")
                add_signal(
                    "suspicious_follow_ratio",
                    16.0,
                    f"Stark unausgewogenes Follower/Following-Verhältnis ({ratio:.4f}).",
                    strong=True,
                )
        elif platform == "youtube":
            if account_behavior.get("yt_young_zero_video_hidden"):
                add_signal(
                    "yt_burner_channel",
                    12.0,
                    f"Junger YouTube-Kanal ({age_days:.1f} Tage) mit 0 Videos und versteckten/minimalen Abos (allein kein Spam-Beweis).",
                    strong=False,
                )
            elif account_behavior.get("zero_videos") and account_behavior.get("hidden_subscribers"):
                add_signal(
                    "yt_zero_videos_hidden_subs",
                    10.0,
                    "YouTube-Kanal hat 0 Videos und versteckte Abonnentenzahl.",
                    strong=False,
                )
            elif account_behavior.get("zero_videos"):
                add_signal(
                    "yt_zero_videos_only",
                    4.0,
                    "YouTube-Kanal ohne eigene Videos (allein unauffällig bei normalen Zuschauern).",
                    strong=False,
                )
        elif platform == "reddit":
            if account_behavior.get("reddit_low_karma_new"):
                karma = account_behavior.get("reddit_total_karma")
                add_signal(
                    "reddit_low_karma_new",
                    16.0,
                    f"Junger Reddit-Account ({age_days:.1f} Tage) mit minimalem/negativem Karma ({karma}).",
                    strong=True,
                )
            elif account_behavior.get("reddit_sleeper"):
                karma = account_behavior.get("reddit_total_karma")
                add_signal(
                    "reddit_sleeper_account",
                    12.0,
                    f"Möglicher Sleeper-Account ({age_days:.0f} Tage alt, nur {karma} Gesamt-Karma).",
                    strong=False,
                )
            if account_behavior.get("reddit_auto_handle") and not account_behavior.get("reddit_established_human"):
                add_signal(
                    "reddit_auto_handle",
                    10.0,
                    "Auto-generiertes Reddit-Standard-Handle (Wort-Wort-Ziffern).",
                    strong=False,
                )
            if account_behavior.get("is_default_avatar") and not account_behavior.get("reddit_established_human"):
                add_signal(
                    "default_avatar",
                    8.0,
                    "Standard-Reddit-Avatar (Default-Snoo) aktiv.",
                    strong=False,
                )

        # --- 4. NLP hashtag hijacking & stuffing (X) ---
        if platform == "x":
            if max_hijacking >= 0.50:
                add_signal(
                    "hashtag_hijacking",
                    18.0,
                    f"Starkes Hashtag-Hijacking erkannt (Score={max_hijacking:.2f}, Ziel-Ähnlichkeit={min_target_sim}, Hashtag-Heterogenität={max_heterogeneity:.2f}).",
                    strong=True,
                )
            elif max_hijacking >= 0.35 and max_hashtag_count >= 4:
                add_signal(
                    "moderate_hashtag_hijacking",
                    10.0,
                    f"Erhöhte Hashtag-Streuung ({max_hashtag_count} Hashtags, Heterogenität={max_heterogeneity:.2f}).",
                    strong=True,
                )

            if max_hashtag_count >= 5 and max_heterogeneity >= 0.45:
                add_signal(
                    "hashtag_stuffing",
                    10.0,
                    f"Hashtag-Stuffing mit {max_hashtag_count} thematisch gestreuten Hashtags.",
                    strong=True,
                )

        # --- 5. Suspicious URLs / Scam CTAs / Unicode obfuscation ---
        if account_behavior.get("has_suspicious_url") or account_behavior.get("has_scam_cta"):
            add_signal(
                "suspicious_url_or_scam_cta",
                22.0,
                "Verdächtige Krypto-/Airdrop-/Phishing-URL oder typischer Scam-Call-to-Action erkannt.",
                strong=True,
            )

        if account_behavior.get("has_unicode_obfuscation"):
            add_signal(
                "unicode_obfuscation",
                15.0,
                "Unicode-/Homoglyphen- oder Sonderzeichen-Obfuskation im Text erkannt.",
                strong=True,
            )

        # --- 6. Cross-account coordination (DBSCAN Spintax, LLM narrative cluster, burst, reply chain, co-activity) ---
        if clusters:
            add_signal(
                "text_cluster_coordination",
                18.0,
                f"Identischer oder Spintax-ähnlicher Text über {max_cluster_accounts} Accounts im Cluster ({', '.join(clusters[:2])}).",
                strong=True,
            )
        elif narrative_clusters:
            sim_note = f", Ø Ähnlichkeit {max_narrative_sim:.2f}" if max_narrative_sim is not None else ""
            add_signal(
                "narrative_cluster_coordination",
                14.0,
                f"Semantisches Narrativ-Cluster (umformulierte Kernbotschaft über {max_narrative_accounts} Accounts{sim_note}).",
                strong=True,
            )

        if account_behavior.get("in_sync_burst"):
            peers = account_behavior.get("max_burst_peer_count", 0)
            add_signal(
                "temporal_sync_burst",
                14.0,
                f"Zeitlich synchroner Posting-Burst mit {peers} weiteren Accounts innerhalb von <= 60s.",
                strong=True,
            )

        if account_behavior.get("in_scam_reply_chain"):
            chain_plat = "YouTube" if platform == "youtube" else "Reddit"
            add_signal(
                "scam_reply_chain",
                16.0,
                f"Teilnahme an verdächtiger {chain_plat}-Scam-Antwortkette.",
                strong=True,
            )

        if account_behavior.get("in_cross_target_coactivity"):
            co_peers = int(account_behavior.get("coactivity_peer_count") or 0)
            co_targets = int(account_behavior.get("coactivity_shared_targets") or 0)
            co_sync = int(account_behavior.get("coactivity_sync_targets") or 0)
            add_signal(
                "cross_target_coactivity",
                16.0,
                f"Zielübergreifende Ko-Aktivität mit {co_peers} Account(s) über {co_targets} geteilte Ziele ({co_sync} zeitnah synchron).",
                strong=True,
            )

        # --- 6b. Temporal entropy & sleep-gap automation anomalies ---
        if account_behavior.get("regular_posting_cadence"):
            cv_val = account_behavior.get("inter_arrival_cv")
            add_signal(
                "regular_posting_cadence",
                14.0,
                f"Maschinell regelmäßige Posting-Taktung (Inter-Arrival-Variationskoeffizient CV={cv_val:.3f} <= 0,18).",
                strong=True,
            )

        if account_behavior.get("no_sleep_window_24h"):
            sleep_h = account_behavior.get("max_sleep_gap_hours")
            add_signal(
                "no_sleep_window_24h",
                16.0,
                f"Durchgehende 24/7-Aktivität ohne menschliche Schlafpause (längste Inaktivität: {sleep_h}h).",
                strong=True,
            )

        # --- 6c. Unsupervised ML Anomaly Detection (IsolationForest — weak booster, respects FP gate) ---
        anomaly_info = ml_anomaly or {}
        if anomaly_info.get("is_ml_anomaly"):
            anom_score = float(anomaly_info.get("ml_anomaly_score") or 0.0)
            add_signal(
                "ml_anomaly_outlier",
                10.0,
                f"Statistischer Verhaltens-Ausreißer laut IsolationForest (Anomalie-Score {anom_score:.1f}/100).",
                strong=False,
            )

        # --- 7. Weighted aggregation + False-Positive Protection Gate ---
        raw_score = sum(s["weight"] for s in signals)
        strong_signals = [s for s in signals if s["strong"]]
        strong_count = len(strong_signals)

        # Human credibility dampening for established organic accounts with zero high-risk indicators
        is_established_organic = bool(
            (
                (
                    age_days is not None
                    and age_days >= 365.0
                    and not account_behavior.get("is_default_avatar")
                )
                or account_behavior.get("reddit_established_human")
            )
            and not account_behavior.get("has_suspicious_url")
            and not account_behavior.get("has_scam_cta")
            and not account_behavior.get("has_numeric_handle")
            and not account_behavior.get("suspicious_follow_ratio")
            and not account_behavior.get("in_sync_burst")
            and not account_behavior.get("in_cross_target_coactivity")
            and not account_behavior.get("regular_posting_cadence")
            and not account_behavior.get("no_sleep_window_24h")
            and max_hijacking < 0.45
        )
        if is_established_organic and strong_count <= 1:
            raw_score *= 0.35

        # Multi-signal gate: prevent any single isolated signal from driving a high bot score
        fp_cap_applied = False
        if strong_count == 0:
            cap = 20.0
        elif strong_count == 1:
            cap = 35.0
        elif strong_count == 2:
            cap = 64.0
        else:
            cap = 100.0

        rule_score = min(raw_score, cap)
        if cap < 100.0 and raw_score > cap:
            fp_cap_applied = True

        # Optional Human-in-the-Loop Active-Learning probability blend
        cal = ml_calibration or {}
        final_score = rule_score
        if cal.get("active") and cal.get("ml_bot_probability") is not None:
            blend_w = float(cal.get("blend_weight") or 0.0)
            ml_prob = float(cal["ml_bot_probability"])
            blended = (1.0 - blend_w) * rule_score + blend_w * ml_prob
            # Preserve FP safety: accounts with 0 strong signals stay <= 35 even after blending
            if strong_count == 0:
                blended = min(blended, 35.0)
            final_score = blended

        final_score = round(max(0.0, min(100.0, final_score)), 2)

        nlp_summary = {
            "max_hashtag_hijacking_score": round(max_hijacking, 4),
            "max_hashtag_heterogeneity": round(max_heterogeneity, 4),
            "min_target_hashtag_similarity": round(min_target_sim, 4)
            if min_target_sim is not None
            else None,
            "max_hashtag_count": max_hashtag_count,
            "clusters": clusters,
            "max_cluster_account_count": max_cluster_accounts,
            "narrative_clusters": narrative_clusters,
            "max_narrative_account_count": max_narrative_accounts,
            "max_narrative_similarity": round(max_narrative_sim, 4)
            if max_narrative_sim is not None
            else None,
        }

        bot_type = self._determine_bot_type(
            bot_score=final_score,
            strong_signal_count=strong_count,
            behavior=account_behavior,
            nlp_summary=nlp_summary,
        )

        reasons = [s["reason"] for s in signals]
        if fp_cap_applied:
            reasons.append(
                f"False-Positive-Schutz aktiv: Score auf {cap:.0f} begrenzt ({strong_count} starke(s) Signal(e) reichen allein nicht für > 70)."
            )
        if cal.get("active") and cal.get("ml_bot_probability") is not None:
            reasons.append(
                f"Active-Learning-Kalibrierung aktiv: ML-Bot-Wahrscheinlichkeit {float(cal['ml_bot_probability']):.1f}% (Gewicht {float(cal.get('blend_weight') or 0):.0%})."
            )
        if not reasons:
            reasons.append("Keine auffälligen Bot-Indikatoren erkannt.")

        ml_calibrator_meta = {
            "anomaly_score": anomaly_info.get("ml_anomaly_score"),
            "is_anomaly": bool(anomaly_info.get("is_ml_anomaly", False)),
            "cohort_size": int(anomaly_info.get("cohort_size") or 0),
            "active_learning_active": bool(cal.get("active", False)),
            "ml_bot_probability": cal.get("ml_bot_probability"),
            "blend_weight": float(cal.get("blend_weight") or 0.0),
            "bot_labels": int(cal.get("bot_labels") or 0),
            "human_labels": int(cal.get("human_labels") or 0),
            "top_ml_factors": list(cal.get("top_ml_factors") or []),
            "rule_score_before_blend": round(rule_score, 2),
        }

        indicators = {
            "bot_score": final_score,
            "raw_score": round(raw_score, 2),
            "bot_type": bot_type,
            "strong_signal_count": strong_count,
            "false_positive_cap_applied": fp_cap_applied,
            "established_organic_dampening": is_established_organic and strong_count <= 1,
            "signals": signals,
            "nlp_summary": nlp_summary,
            "ml_calibrator": ml_calibrator_meta,
            "behavior_summary": {
                "account_age_days": account_behavior.get("account_age_days"),
                "has_numeric_handle": account_behavior.get("has_numeric_handle"),
                "is_default_avatar": account_behavior.get("is_default_avatar"),
                "follower_following_ratio": account_behavior.get("follower_following_ratio"),
                "suspicious_follow_ratio": account_behavior.get("suspicious_follow_ratio"),
                "zero_videos": account_behavior.get("zero_videos"),
                "hidden_subscribers": account_behavior.get("hidden_subscribers"),
                "yt_young_zero_video_hidden": account_behavior.get("yt_young_zero_video_hidden"),
                "reddit_low_karma_new": account_behavior.get("reddit_low_karma_new"),
                "reddit_sleeper": account_behavior.get("reddit_sleeper"),
                "has_suspicious_url": account_behavior.get("has_suspicious_url"),
                "has_scam_cta": account_behavior.get("has_scam_cta"),
                "has_unicode_obfuscation": account_behavior.get("has_unicode_obfuscation"),
                "in_sync_burst": account_behavior.get("in_sync_burst"),
                "in_scam_reply_chain": account_behavior.get("in_scam_reply_chain"),
                "in_cross_target_coactivity": account_behavior.get("in_cross_target_coactivity"),
                "coactivity_peer_count": account_behavior.get("coactivity_peer_count"),
                "coactivity_shared_targets": account_behavior.get("coactivity_shared_targets"),
                "coactivity_sync_targets": account_behavior.get("coactivity_sync_targets"),
                "regular_posting_cadence": account_behavior.get("regular_posting_cadence"),
                "no_sleep_window_24h": account_behavior.get("no_sleep_window_24h"),
                "hourly_entropy": account_behavior.get("hourly_entropy"),
                "max_sleep_gap_hours": account_behavior.get("max_sleep_gap_hours"),
                "inter_arrival_cv": account_behavior.get("inter_arrival_cv"),
            },
            "reasons": reasons,
        }

        return {
            "bot_score": final_score,
            "bot_type": bot_type,
            "indicators": indicators,
        }

    def _determine_bot_type(
        self,
        *,
        bot_score: float,
        strong_signal_count: int,
        behavior: Mapping[str, Any],
        nlp_summary: Mapping[str, Any],
    ) -> str:
        """Assign one of the five standardized bot_type labels."""
        if bot_score < 45.0 or strong_signal_count < 2:
            return BOT_TYPE_BENIGN

        has_susp_url = bool(behavior.get("has_suspicious_url"))
        has_scam_cta = bool(behavior.get("has_scam_cta"))
        has_obfuscation = bool(behavior.get("has_unicode_obfuscation"))
        in_burst = bool(behavior.get("in_sync_burst"))
        has_cluster = bool(nlp_summary.get("clusters"))
        has_narrative = bool(nlp_summary.get("narrative_clusters"))
        in_coactivity = bool(behavior.get("in_cross_target_coactivity"))
        susp_follow = bool(behavior.get("suspicious_follow_ratio"))
        in_scam_chain = bool(behavior.get("in_scam_reply_chain"))
        cadence_anom = bool(
            behavior.get("regular_posting_cadence") or behavior.get("no_sleep_window_24h")
        )

        if has_scam_cta or (
            has_susp_url
            and (nlp_summary.get("max_hashtag_hijacking_score", 0.0) >= 0.45 or in_scam_chain)
        ):
            return BOT_TYPE_CRYPTO_SPAM

        if has_susp_url or has_obfuscation or in_scam_chain:
            return BOT_TYPE_CLICKBAIT

        if (has_cluster and in_burst) or in_coactivity or has_narrative:
            return BOT_TYPE_CAMPAIGN

        if susp_follow or in_burst or cadence_anom:
            return BOT_TYPE_ENGAGEMENT

        if has_cluster:
            return BOT_TYPE_CAMPAIGN

        return BOT_TYPE_BENIGN
