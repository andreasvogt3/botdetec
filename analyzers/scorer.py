"""Weighted bot scoring (0-100), false-positive protection, and bot-type classification."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from core.constants import (
    BOT_TYPE_BENIGN,
    BOT_TYPE_CAMPAIGN,
    BOT_TYPE_CLICKBAIT,
    BOT_TYPE_CRYPTO_SPAM,
    BOT_TYPE_ENGAGEMENT,
    RISK_CAMPAIGN_THRESHOLD,
    RISK_CRITICAL_THRESHOLD,
)

# Signal weights (points before dampening / false-positive caps)
WEIGHT_VERY_YOUNG_ACCOUNT = 18.0
WEIGHT_YOUNG_ACCOUNT = 10.0
WEIGHT_NUMERIC_HANDLE = 14.0
WEIGHT_DEFAULT_AVATAR_X = 14.0
WEIGHT_SUSPICIOUS_FOLLOW_RATIO = 16.0
WEIGHT_YT_BURNER_CHANNEL = 12.0
WEIGHT_YT_ZERO_VIDEOS_HIDDEN = 10.0
WEIGHT_YT_ZERO_VIDEOS_ONLY = 4.0
WEIGHT_REDDIT_LOW_KARMA_NEW = 16.0
WEIGHT_REDDIT_SLEEPER = 12.0
WEIGHT_REDDIT_AUTO_HANDLE = 10.0
WEIGHT_DEFAULT_AVATAR_REDDIT = 8.0
WEIGHT_HASHTAG_HIJACKING = 18.0
WEIGHT_MODERATE_HASHTAG_HIJACKING = 10.0
WEIGHT_HASHTAG_STUFFING = 10.0
WEIGHT_SUSPICIOUS_URL_OR_CTA = 22.0
WEIGHT_UNICODE_OBFUSCATION = 15.0
WEIGHT_TEXT_CLUSTER = 18.0
WEIGHT_NARRATIVE_CLUSTER = 14.0
WEIGHT_SYNC_BURST = 14.0
WEIGHT_SCAM_REPLY_CHAIN = 16.0
WEIGHT_CROSS_TARGET_COACTIVITY = 16.0
WEIGHT_REGULAR_CADENCE = 14.0
WEIGHT_NO_SLEEP_24H = 16.0
WEIGHT_ML_ANOMALY_OUTLIER = 10.0
WEIGHT_CROSS_TARGET_DUPLICATE = 18.0
WEIGHT_RAPID_UPLOAD_SWARM = 12.0

# Signal activation & false-positive protection thresholds
HIJACKING_HIGH_THRESHOLD = 0.50
HIJACKING_MODERATE_THRESHOLD = 0.35
HIJACKING_MODERATE_MIN_TAGS = 4
STUFFING_MIN_TAGS = 5
STUFFING_MIN_HETEROGENEITY = 0.45
ORGANIC_MIN_AGE_DAYS = 365.0
ORGANIC_MAX_HIJACKING = 0.45
ORGANIC_DAMPENING_FACTOR = 0.35
FP_CAP_ZERO_STRONG = 20.0
FP_CAP_ONE_STRONG = 35.0
FP_CAP_TWO_STRONG = 64.0
FP_CAP_UNLIMITED = 100.0
AL_ZERO_STRONG_MAX_SCORE = 35.0
CRYPTO_SPAM_HIJACKING_THRESHOLD = 0.45

_BEHAVIOR_SUMMARY_KEYS = (
    "account_age_days",
    "has_numeric_handle",
    "is_default_avatar",
    "follower_following_ratio",
    "suspicious_follow_ratio",
    "zero_videos",
    "hidden_subscribers",
    "yt_young_zero_video_hidden",
    "reddit_low_karma_new",
    "reddit_sleeper",
    "has_suspicious_url",
    "has_scam_cta",
    "has_unicode_obfuscation",
    "in_sync_burst",
    "in_scam_reply_chain",
    "in_cross_target_coactivity",
    "coactivity_peer_count",
    "coactivity_shared_targets",
    "coactivity_sync_targets",
    "in_cross_target_duplicate",
    "duplicate_target_count",
    "duplicate_peer_count",
    "in_rapid_upload_swarm",
    "regular_posting_cadence",
    "no_sleep_window_24h",
    "hourly_entropy",
    "max_sleep_gap_hours",
    "inter_arrival_cv",
)

_SignalAdder = Callable[[str, float, str, bool], None]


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
            "is_bot": score >= RISK_CRITICAL_THRESHOLD,
            "bot_score": round(score, 2),
            "bot_type": bot_type,
        }

    def score_account(
        self,
        platform: str,
        account_behavior: Mapping[str, Any],
        account_posts_nlp: Sequence[Mapping[str, Any]],
        *,
        ml_anomaly: Mapping[str, Any] | None = None,
        ml_calibration: Mapping[str, Any] | None = None,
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

        nlp_summary = self._aggregate_nlp_summary(account_posts_nlp)
        anomaly_info = ml_anomaly or {}
        cal = ml_calibration or {}

        self._collect_profile_signals(platform, account_behavior, add_signal)
        self._collect_x_hashtag_signals(platform, nlp_summary, add_signal)
        self._collect_content_and_coordination_signals(
            platform, account_behavior, nlp_summary, anomaly_info, add_signal
        )

        raw_score = sum(s["weight"] for s in signals)
        strong_count = sum(1 for s in signals if s["strong"])
        is_established_organic = self._is_established_organic(
            account_behavior,
            float(nlp_summary["max_hashtag_hijacking_score"]),
        )
        dampened = is_established_organic and strong_count <= 1
        if dampened:
            raw_score *= ORGANIC_DAMPENING_FACTOR

        rule_score, final_score, cap, fp_cap_applied = self._apply_fp_gate_and_calibration(
            raw_score=raw_score,
            strong_count=strong_count,
            ml_calibration=cal,
        )

        bot_type = self._determine_bot_type(
            bot_score=final_score,
            strong_signal_count=strong_count,
            behavior=account_behavior,
            nlp_summary=nlp_summary,
        )

        reasons = self._build_reasons(
            signals=signals,
            fp_cap_applied=fp_cap_applied,
            cap=cap,
            strong_count=strong_count,
            ml_calibration=cal,
        )
        ml_calibrator_meta = self._build_ml_meta(
            anomaly_info=anomaly_info,
            ml_calibration=cal,
            rule_score=rule_score,
        )
        behavior_summary = {key: account_behavior.get(key) for key in _BEHAVIOR_SUMMARY_KEYS}

        indicators = {
            "bot_score": final_score,
            "raw_score": round(raw_score, 2),
            "bot_type": bot_type,
            "strong_signal_count": strong_count,
            "false_positive_cap_applied": fp_cap_applied,
            "established_organic_dampening": dampened,
            "signals": signals,
            "nlp_summary": nlp_summary,
            "ml_calibrator": ml_calibrator_meta,
            "behavior_summary": behavior_summary,
            "reasons": reasons,
        }

        return {
            "bot_score": final_score,
            "bot_type": bot_type,
            "indicators": indicators,
        }

    @staticmethod
    def _aggregate_nlp_summary(account_posts_nlp: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        """Aggregate per-post NLP metrics into an account-level summary."""
        max_hijacking = max(
            (float(m.get("hashtag_hijacking_score") or 0.0) for m in account_posts_nlp),
            default=0.0,
        )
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
        clusters = sorted({str(m["cluster_id"]) for m in account_posts_nlp if m.get("cluster_id")})
        max_cluster_accounts = max(
            (int(m.get("cluster_account_count") or 0) for m in account_posts_nlp),
            default=0,
        )
        narrative_clusters = sorted(
            {str(m["narrative_cluster_id"]) for m in account_posts_nlp if m.get("narrative_cluster_id")}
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

        return {
            "max_hashtag_hijacking_score": round(max_hijacking, 4),
            "max_hashtag_heterogeneity": round(max_heterogeneity, 4),
            "min_target_hashtag_similarity": round(min_target_sim, 4) if min_target_sim is not None else None,
            "max_hashtag_count": max_hashtag_count,
            "clusters": clusters,
            "max_cluster_account_count": max_cluster_accounts,
            "narrative_clusters": narrative_clusters,
            "max_narrative_account_count": max_narrative_accounts,
            "max_narrative_similarity": round(max_narrative_sim, 4) if max_narrative_sim is not None else None,
        }

    @staticmethod
    def _collect_profile_signals(
        platform: str,
        account_behavior: Mapping[str, Any],
        add_signal: _SignalAdder,
    ) -> None:
        """Evaluate account age, handle pattern, and platform-specific profile signals."""
        age_days = account_behavior.get("account_age_days")
        if account_behavior.get("is_very_young_account"):
            add_signal(
                "very_young_account",
                WEIGHT_VERY_YOUNG_ACCOUNT,
                f"Sehr junger Account ({age_days:.1f} Tage alt, < 14 Tage).",
                True,
            )
        elif account_behavior.get("is_young_account"):
            add_signal(
                "young_account",
                WEIGHT_YOUNG_ACCOUNT,
                f"Junger Account ({age_days:.1f} Tage alt, < 30 Tage).",
                True,
            )

        if account_behavior.get("has_numeric_handle"):
            add_signal(
                "numeric_handle",
                WEIGHT_NUMERIC_HANDLE,
                f"Auffälliges numerisches Handle-Muster (Ziffernfolge: {account_behavior.get('trailing_digit_run')}, Ziffernanteil: {account_behavior.get('digit_ratio'):.0%}).",
                True,
            )

        if platform == "x":
            BotScorer._collect_x_profile_signals(account_behavior, add_signal)
        elif platform == "youtube":
            BotScorer._collect_youtube_profile_signals(account_behavior, age_days, add_signal)
        elif platform == "reddit":
            BotScorer._collect_reddit_profile_signals(account_behavior, age_days, add_signal)

    @staticmethod
    def _collect_x_profile_signals(
        account_behavior: Mapping[str, Any],
        add_signal: _SignalAdder,
    ) -> None:
        if account_behavior.get("is_default_avatar"):
            add_signal(
                "default_avatar",
                WEIGHT_DEFAULT_AVATAR_X,
                "Standard-Profilbild (Default-Avatar) aktiv.",
                True,
            )
        if account_behavior.get("suspicious_follow_ratio"):
            ratio = account_behavior.get("follower_following_ratio")
            add_signal(
                "suspicious_follow_ratio",
                WEIGHT_SUSPICIOUS_FOLLOW_RATIO,
                f"Stark unausgewogenes Follower/Following-Verhältnis ({ratio:.4f}).",
                True,
            )

    @staticmethod
    def _collect_youtube_profile_signals(
        account_behavior: Mapping[str, Any],
        age_days: Any,
        add_signal: _SignalAdder,
    ) -> None:
        if account_behavior.get("yt_young_zero_video_hidden"):
            add_signal(
                "yt_burner_channel",
                WEIGHT_YT_BURNER_CHANNEL,
                f"Junger YouTube-Kanal ({age_days:.1f} Tage) mit 0 Videos und versteckten/minimalen Abos (allein kein Spam-Beweis).",
                False,
            )
        elif account_behavior.get("zero_videos") and account_behavior.get("hidden_subscribers"):
            add_signal(
                "yt_zero_videos_hidden_subs",
                WEIGHT_YT_ZERO_VIDEOS_HIDDEN,
                "YouTube-Kanal hat 0 Videos und versteckte Abonnentenzahl.",
                False,
            )
        elif account_behavior.get("zero_videos"):
            add_signal(
                "yt_zero_videos_only",
                WEIGHT_YT_ZERO_VIDEOS_ONLY,
                "YouTube-Kanal ohne eigene Videos (allein unauffällig bei normalen Zuschauern).",
                False,
            )

    @staticmethod
    def _collect_reddit_profile_signals(
        account_behavior: Mapping[str, Any],
        age_days: Any,
        add_signal: _SignalAdder,
    ) -> None:
        if account_behavior.get("reddit_low_karma_new"):
            karma = account_behavior.get("reddit_total_karma")
            add_signal(
                "reddit_low_karma_new",
                WEIGHT_REDDIT_LOW_KARMA_NEW,
                f"Junger Reddit-Account ({age_days:.1f} Tage) mit minimalem/negativem Karma ({karma}).",
                True,
            )
        elif account_behavior.get("reddit_sleeper"):
            karma = account_behavior.get("reddit_total_karma")
            add_signal(
                "reddit_sleeper_account",
                WEIGHT_REDDIT_SLEEPER,
                f"Möglicher Sleeper-Account ({age_days:.0f} Tage alt, nur {karma} Gesamt-Karma).",
                False,
            )
        if account_behavior.get("reddit_auto_handle") and not account_behavior.get("reddit_established_human"):
            add_signal(
                "reddit_auto_handle",
                WEIGHT_REDDIT_AUTO_HANDLE,
                "Auto-generiertes Reddit-Standard-Handle (Wort-Wort-Ziffern).",
                False,
            )
        if account_behavior.get("is_default_avatar") and not account_behavior.get("reddit_established_human"):
            add_signal(
                "default_avatar",
                WEIGHT_DEFAULT_AVATAR_REDDIT,
                "Standard-Reddit-Avatar (Default-Snoo) aktiv.",
                False,
            )

    @staticmethod
    def _collect_x_hashtag_signals(
        platform: str,
        nlp_summary: Mapping[str, Any],
        add_signal: _SignalAdder,
    ) -> None:
        """Evaluate semantic hashtag hijacking and stuffing signals on X."""
        if platform != "x":
            return
        max_hijacking = float(nlp_summary["max_hashtag_hijacking_score"])
        max_heterogeneity = float(nlp_summary["max_hashtag_heterogeneity"])
        max_hashtag_count = int(nlp_summary["max_hashtag_count"])
        min_target_sim = nlp_summary["min_target_hashtag_similarity"]

        if max_hijacking >= HIJACKING_HIGH_THRESHOLD:
            add_signal(
                "hashtag_hijacking",
                WEIGHT_HASHTAG_HIJACKING,
                f"Starkes Hashtag-Hijacking erkannt (Score={max_hijacking:.2f}, Ziel-Ähnlichkeit={min_target_sim}, Hashtag-Heterogenität={max_heterogeneity:.2f}).",
                True,
            )
        elif max_hijacking >= HIJACKING_MODERATE_THRESHOLD and max_hashtag_count >= HIJACKING_MODERATE_MIN_TAGS:
            add_signal(
                "moderate_hashtag_hijacking",
                WEIGHT_MODERATE_HASHTAG_HIJACKING,
                f"Erhöhte Hashtag-Streuung ({max_hashtag_count} Hashtags, Heterogenität={max_heterogeneity:.2f}).",
                True,
            )

        if max_hashtag_count >= STUFFING_MIN_TAGS and max_heterogeneity >= STUFFING_MIN_HETEROGENEITY:
            add_signal(
                "hashtag_stuffing",
                WEIGHT_HASHTAG_STUFFING,
                f"Hashtag-Stuffing mit {max_hashtag_count} thematisch gestreuten Hashtags.",
                True,
            )

    @staticmethod
    def _collect_content_and_coordination_signals(
        platform: str,
        account_behavior: Mapping[str, Any],
        nlp_summary: Mapping[str, Any],
        anomaly_info: Mapping[str, Any],
        add_signal: _SignalAdder,
    ) -> None:
        """Evaluate URL/CTA spam, obfuscation, coordination clusters, temporal anomalies, and ML outliers."""
        if account_behavior.get("has_suspicious_url") or account_behavior.get("has_scam_cta"):
            add_signal(
                "suspicious_url_or_scam_cta",
                WEIGHT_SUSPICIOUS_URL_OR_CTA,
                "Verdächtige Krypto-/Airdrop-/Phishing-URL oder typischer Scam-Call-to-Action erkannt.",
                True,
            )

        if account_behavior.get("has_unicode_obfuscation"):
            add_signal(
                "unicode_obfuscation",
                WEIGHT_UNICODE_OBFUSCATION,
                "Unicode-/Homoglyphen- oder Sonderzeichen-Obfuskation im Text erkannt.",
                True,
            )

        clusters = nlp_summary["clusters"]
        narrative_clusters = nlp_summary["narrative_clusters"]
        if clusters:
            add_signal(
                "text_cluster_coordination",
                WEIGHT_TEXT_CLUSTER,
                f"Identischer oder Spintax-ähnlicher Text über {nlp_summary['max_cluster_account_count']} Accounts im Cluster ({', '.join(clusters[:2])}).",
                True,
            )
        elif narrative_clusters:
            max_narrative_sim = nlp_summary["max_narrative_similarity"]
            sim_note = f", Ø Ähnlichkeit {max_narrative_sim:.2f}" if max_narrative_sim is not None else ""
            add_signal(
                "narrative_cluster_coordination",
                WEIGHT_NARRATIVE_CLUSTER,
                f"Semantisches Narrativ-Cluster (umformulierte Kernbotschaft über {nlp_summary['max_narrative_account_count']} Accounts{sim_note}).",
                True,
            )

        if account_behavior.get("in_sync_burst"):
            peers = account_behavior.get("max_burst_peer_count", 0)
            add_signal(
                "temporal_sync_burst",
                WEIGHT_SYNC_BURST,
                f"Zeitlich synchroner Posting-Burst mit {peers} weiteren Accounts innerhalb von <= 60s.",
                True,
            )

        if account_behavior.get("in_scam_reply_chain"):
            chain_plat = "YouTube" if platform == "youtube" else "Reddit"
            add_signal(
                "scam_reply_chain",
                WEIGHT_SCAM_REPLY_CHAIN,
                f"Teilnahme an verdächtiger {chain_plat}-Scam-Antwortkette.",
                True,
            )

        if account_behavior.get("in_cross_target_coactivity"):
            co_peers = int(account_behavior.get("coactivity_peer_count") or 0)
            co_targets = int(account_behavior.get("coactivity_shared_targets") or 0)
            co_sync = int(account_behavior.get("coactivity_sync_targets") or 0)
            add_signal(
                "cross_target_coactivity",
                WEIGHT_CROSS_TARGET_COACTIVITY,
                f"Zielübergreifende Ko-Aktivität mit {co_peers} Account(s) über {co_targets} geteilte Ziele ({co_sync} zeitnah synchron).",
                True,
            )

        BotScorer._collect_temporal_and_ml_signals(account_behavior, anomaly_info, add_signal)

    @staticmethod
    def _collect_temporal_and_ml_signals(
        account_behavior: Mapping[str, Any],
        anomaly_info: Mapping[str, Any],
        add_signal: _SignalAdder,
    ) -> None:
        """Evaluate temporal cadence/24h, cross-target copy-paste, upload swarm, and ML anomaly signals."""
        if account_behavior.get("regular_posting_cadence"):
            cv_val = account_behavior.get("inter_arrival_cv")
            add_signal(
                "regular_posting_cadence",
                WEIGHT_REGULAR_CADENCE,
                f"Maschinell regelmäßige Posting-Taktung (Inter-Arrival-Variationskoeffizient CV={cv_val:.3f} <= 0,18).",
                True,
            )

        if account_behavior.get("no_sleep_window_24h"):
            sleep_h = account_behavior.get("max_sleep_gap_hours")
            add_signal(
                "no_sleep_window_24h",
                WEIGHT_NO_SLEEP_24H,
                f"Durchgehende 24/7-Aktivität ohne menschliche Schlafpause (längste Inaktivität: {sleep_h}h).",
                True,
            )

        if account_behavior.get("in_cross_target_duplicate"):
            dup_targets = int(account_behavior.get("duplicate_target_count") or 0)
            dup_peers = int(account_behavior.get("duplicate_peer_count") or 0)
            peer_note = f" (geteilt mit {dup_peers} weiteren Account(s))" if dup_peers else ""
            add_signal(
                "cross_target_duplicate",
                WEIGHT_CROSS_TARGET_DUPLICATE,
                f"Identischer substanzieller Text über {dup_targets} verschiedene Ziele hinweg{peer_note}.",
                True,
            )

        if account_behavior.get("in_rapid_upload_swarm"):
            add_signal(
                "rapid_upload_swarm",
                WEIGHT_RAPID_UPLOAD_SWARM,
                "Teilnahme an frühem Kommentar-Schwarm innerhalb weniger Minuten nach Video-Upload.",
                True,
            )

        if anomaly_info.get("is_ml_anomaly"):
            anom_score = float(anomaly_info.get("ml_anomaly_score") or 0.0)
            add_signal(
                "ml_anomaly_outlier",
                WEIGHT_ML_ANOMALY_OUTLIER,
                f"Statistischer Verhaltens-Ausreißer laut IsolationForest (Anomalie-Score {anom_score:.1f}/100).",
                False,
            )

    @staticmethod
    def _is_established_organic(account_behavior: Mapping[str, Any], max_hijacking: float) -> bool:
        """Check whether an established organic account qualifies for credibility dampening."""
        age_days = account_behavior.get("account_age_days")
        established_profile = (
            age_days is not None
            and age_days >= ORGANIC_MIN_AGE_DAYS
            and not account_behavior.get("is_default_avatar")
        ) or bool(account_behavior.get("reddit_established_human"))
        if not established_profile or max_hijacking >= ORGANIC_MAX_HIJACKING:
            return False

        disqualifying_flags = (
            "has_suspicious_url",
            "has_scam_cta",
            "has_numeric_handle",
            "suspicious_follow_ratio",
            "in_sync_burst",
            "in_cross_target_coactivity",
            "in_cross_target_duplicate",
            "in_rapid_upload_swarm",
            "regular_posting_cadence",
            "no_sleep_window_24h",
        )
        return not any(account_behavior.get(flag) for flag in disqualifying_flags)

    @staticmethod
    def _apply_fp_gate_and_calibration(
        *,
        raw_score: float,
        strong_count: int,
        ml_calibration: Mapping[str, Any],
    ) -> tuple[float, float, float, bool]:
        """Apply multi-signal false-positive cap and optional Active-Learning blend."""
        if strong_count == 0:
            cap = FP_CAP_ZERO_STRONG
        elif strong_count == 1:
            cap = FP_CAP_ONE_STRONG
        elif strong_count == 2:
            cap = FP_CAP_TWO_STRONG
        else:
            cap = FP_CAP_UNLIMITED

        rule_score = min(raw_score, cap)
        fp_cap_applied = cap < FP_CAP_UNLIMITED and raw_score > cap

        final_score = rule_score
        if ml_calibration.get("active") and ml_calibration.get("ml_bot_probability") is not None:
            blend_w = float(ml_calibration.get("blend_weight") or 0.0)
            ml_prob = float(ml_calibration["ml_bot_probability"])
            blended = (1.0 - blend_w) * rule_score + blend_w * ml_prob
            # Preserve FP safety: accounts with 0 strong signals stay <= 35 even after blending
            if strong_count == 0:
                blended = min(blended, AL_ZERO_STRONG_MAX_SCORE)
            final_score = blended

        clamped_score = round(max(0.0, min(100.0, final_score)), 2)
        return rule_score, clamped_score, cap, fp_cap_applied

    @staticmethod
    def _build_reasons(
        *,
        signals: Sequence[Mapping[str, Any]],
        fp_cap_applied: bool,
        cap: float,
        strong_count: int,
        ml_calibration: Mapping[str, Any],
    ) -> list[str]:
        reasons = [str(s["reason"]) for s in signals]
        if fp_cap_applied:
            reasons.append(
                f"False-Positive-Schutz aktiv: Score auf {cap:.0f} begrenzt ({strong_count} starke(s) Signal(e) reichen allein nicht für > 70)."
            )
        if ml_calibration.get("active") and ml_calibration.get("ml_bot_probability") is not None:
            reasons.append(
                f"Active-Learning-Kalibrierung aktiv: ML-Bot-Wahrscheinlichkeit {float(ml_calibration['ml_bot_probability']):.1f}% (Gewicht {float(ml_calibration.get('blend_weight') or 0):.0%})."
            )
        if not reasons:
            reasons.append("Keine auffälligen Bot-Indikatoren erkannt.")
        return reasons

    @staticmethod
    def _build_ml_meta(
        *,
        anomaly_info: Mapping[str, Any],
        ml_calibration: Mapping[str, Any],
        rule_score: float,
    ) -> dict[str, Any]:
        return {
            "anomaly_score": anomaly_info.get("ml_anomaly_score"),
            "is_anomaly": bool(anomaly_info.get("is_ml_anomaly", False)),
            "cohort_size": int(anomaly_info.get("cohort_size") or 0),
            "active_learning_active": bool(ml_calibration.get("active", False)),
            "ml_bot_probability": ml_calibration.get("ml_bot_probability"),
            "blend_weight": float(ml_calibration.get("blend_weight") or 0.0),
            "bot_labels": int(ml_calibration.get("bot_labels") or 0),
            "human_labels": int(ml_calibration.get("human_labels") or 0),
            "top_ml_factors": list(ml_calibration.get("top_ml_factors") or []),
            "rule_score_before_blend": round(rule_score, 2),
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
        if bot_score < RISK_CAMPAIGN_THRESHOLD or strong_signal_count < 2:
            return BOT_TYPE_BENIGN

        has_susp_url = bool(behavior.get("has_suspicious_url"))
        has_scam_cta = bool(behavior.get("has_scam_cta"))
        has_obfuscation = bool(behavior.get("has_unicode_obfuscation"))
        in_burst = bool(behavior.get("in_sync_burst"))
        has_cluster = bool(nlp_summary.get("clusters"))
        has_narrative = bool(nlp_summary.get("narrative_clusters"))
        in_coactivity = bool(
            behavior.get("in_cross_target_coactivity")
            or behavior.get("in_cross_target_duplicate")
            or behavior.get("in_rapid_upload_swarm")
        )
        susp_follow = bool(behavior.get("suspicious_follow_ratio"))
        in_scam_chain = bool(behavior.get("in_scam_reply_chain"))
        cadence_anom = bool(
            behavior.get("regular_posting_cadence") or behavior.get("no_sleep_window_24h")
        )

        if has_scam_cta or (
            has_susp_url
            and (
                nlp_summary.get("max_hashtag_hijacking_score", 0.0) >= CRYPTO_SPAM_HIJACKING_THRESHOLD
                or in_scam_chain
            )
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
