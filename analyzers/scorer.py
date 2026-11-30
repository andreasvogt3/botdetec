"""Weighted bot scoring (0-100), false-positive protection, and bot-type classification."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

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
    ) -> dict[str, Any]:
        """Score an account using all NLP and behavioral signals with FP protection.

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
                # Weak signal only: many legitimate viewers never upload videos!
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

        # --- 6. Cross-account coordination (DBSCAN cluster, temporal burst, scam reply chain) ---
        if clusters:
            add_signal(
                "text_cluster_coordination",
                18.0,
                f"Identischer oder Spintax-ähnlicher Text über {max_cluster_accounts} Accounts im Cluster ({', '.join(clusters[:2])}).",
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

        final_score = min(raw_score, cap)
        if cap < 100.0 and raw_score > cap:
            fp_cap_applied = True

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
        if not reasons:
            reasons.append("Keine auffälligen Bot-Indikatoren erkannt.")

        indicators = {
            "bot_score": final_score,
            "raw_score": round(raw_score, 2),
            "bot_type": bot_type,
            "strong_signal_count": strong_count,
            "false_positive_cap_applied": fp_cap_applied,
            "established_organic_dampening": is_established_organic and strong_count <= 1,
            "signals": signals,
            "nlp_summary": nlp_summary,
            "behavior_summary": {
                "account_age_days": account_behavior.get("account_age_days"),
                "has_numeric_handle": account_behavior.get("has_numeric_handle"),
                "is_default_avatar": account_behavior.get("is_default_avatar"),
                "follower_following_ratio": account_behavior.get("follower_following_ratio"),
                "suspicious_follow_ratio": account_behavior.get("suspicious_follow_ratio"),
                "zero_videos": account_behavior.get("zero_videos"),
                "hidden_subscribers": account_behavior.get("hidden_subscribers"),
                "has_suspicious_url": account_behavior.get("has_suspicious_url"),
                "has_scam_cta": account_behavior.get("has_scam_cta"),
                "has_unicode_obfuscation": account_behavior.get("has_unicode_obfuscation"),
                "in_sync_burst": account_behavior.get("in_sync_burst"),
                "in_scam_reply_chain": account_behavior.get("in_scam_reply_chain"),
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
        susp_follow = bool(behavior.get("suspicious_follow_ratio"))
        in_scam_chain = bool(behavior.get("in_scam_reply_chain"))

        if has_scam_cta or (
            has_susp_url
            and (nlp_summary.get("max_hashtag_hijacking_score", 0.0) >= 0.45 or in_scam_chain)
        ):
            return BOT_TYPE_CRYPTO_SPAM

        if has_susp_url or has_obfuscation or in_scam_chain:
            return BOT_TYPE_CLICKBAIT

        if has_cluster and in_burst:
            return BOT_TYPE_CAMPAIGN

        if susp_follow or in_burst:
            return BOT_TYPE_ENGAGEMENT

        if has_cluster:
            return BOT_TYPE_CAMPAIGN

        return BOT_TYPE_BENIGN
