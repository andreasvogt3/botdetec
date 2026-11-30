"""Unsupervised anomaly detection (IsolationForest) and Human-in-the-Loop ML calibration.

This module uses only ``numpy`` and ``scikit-learn`` (already installed) and is imported
lazily from CLI analysis/recalibration pipelines — never at Streamlit UI startup.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

FEATURE_SPECS: list[tuple[str, str]] = [
    ("inv_log_age", "Junges Account-Alter"),
    ("has_numeric_handle", "Numerisches Handle"),
    ("is_default_avatar", "Standard-Avatar"),
    ("suspicious_follow_ratio", "Follower/Following-Anomalie"),
    ("low_activity_profile", "0-Video / Minimal-Karma-Profil"),
    ("has_suspicious_url_or_cta", "Verdächtige URL / Scam-CTA"),
    ("has_unicode_obfuscation", "Unicode-Obfuskation"),
    ("hashtag_hijacking_score", "Hashtag-Hijacking-Score"),
    ("log_text_cluster", "DBSCAN-Text-Cluster"),
    ("log_narrative_cluster", "Semantisches Narrativ-Cluster"),
    ("in_sync_burst", "Zeitlicher Sync-Burst"),
    ("in_scam_reply_chain", "Scam-Antwortkette"),
    ("cross_target_coactivity", "Zielübergreifende Ko-Aktivität"),
    ("temporal_cadence_anomaly", "Taktungs-/24h-Schlaf-Anomalie"),
]

MIN_ISOLATION_COHORT = 15
ANOMALY_SCORE_THRESHOLD = 78.0
MIN_LABELS_PER_CLASS = 6

AGE_SCALE_MAX_DAYS = 2000.0
DEGENERATE_STD_EPS = 1e-6
ISOLATION_N_ESTIMATORS = 100
BLEND_WEIGHT_BASE = 0.25
BLEND_WEIGHT_BONUS = 0.15
BLEND_WEIGHT_FULL_LABELS = 40.0
MIN_FACTOR_CONTRIBUTION = 0.05
TOP_ML_FACTORS_LIMIT = 4


def extract_feature_vector(
    account: Mapping[str, Any],
    behavior: Mapping[str, Any] | None = None,
    nlp_summary: Mapping[str, Any] | None = None,
) -> list[float]:
    """Extract a 14-dimensional numeric feature vector for ML anomaly detection & calibration.

    Works identically during live ``analyze`` (with fresh ``behavior``/``nlp_summary``) and
    during ``recalibrate`` (reading persisted ``account['indicators']`` from Neon).
    """
    ind = account.get("indicators") or {}
    beh = behavior if behavior is not None else (ind.get("behavior_summary") or {})
    nlp = nlp_summary if nlp_summary is not None else (ind.get("nlp_summary") or {})

    age_days = beh.get("account_age_days")
    if age_days is None:
        age_days = account.get("account_age_days")
    if age_days is None:
        inv_log_age = 0.0
    else:
        # Maps 0 days -> 1.0, 30 days -> ~0.55, 365 days -> ~0.22, 2000 days -> ~0.0
        inv_log_age = max(0.0, 1.0 - math.log1p(max(0.0, float(age_days))) / math.log1p(AGE_SCALE_MAX_DAYS))

    has_numeric = 1.0 if beh.get("has_numeric_handle") else 0.0
    default_avatar = 1.0 if (beh.get("is_default_avatar") or account.get("is_default_avatar")) else 0.0
    susp_follow = 1.0 if beh.get("suspicious_follow_ratio") else 0.0
    low_act = (
        1.0
        if (
            beh.get("yt_young_zero_video_hidden")
            or beh.get("reddit_low_karma_new")
            or beh.get("reddit_sleeper")
            or (beh.get("zero_videos") and beh.get("hidden_subscribers"))
        )
        else 0.0
    )
    susp_url = 1.0 if (beh.get("has_suspicious_url") or beh.get("has_scam_cta")) else 0.0
    obf = 1.0 if beh.get("has_unicode_obfuscation") else 0.0
    hijack = float(nlp.get("max_hashtag_hijacking_score") or 0.0)
    log_text_c = math.log1p(max(0, int(nlp.get("max_cluster_account_count") or 0)))
    log_narr_c = math.log1p(max(0, int(nlp.get("max_narrative_account_count") or 0)))
    burst = 1.0 if beh.get("in_sync_burst") else 0.0
    reply_chain = 1.0 if beh.get("in_scam_reply_chain") else 0.0
    coact = (
        math.log1p(max(0, int(beh.get("coactivity_peer_count") or 0)))
        if beh.get("in_cross_target_coactivity")
        else 0.0
    )
    cadence = 1.0 if (beh.get("regular_posting_cadence") or beh.get("no_sleep_window_24h")) else 0.0

    return [
        round(inv_log_age, 4),
        has_numeric,
        default_avatar,
        susp_follow,
        low_act,
        susp_url,
        obf,
        round(hijack, 4),
        round(log_text_c, 4),
        round(log_narr_c, 4),
        burst,
        reply_chain,
        round(coact, 4),
        cadence,
    ]


def _build_feature_matrix(
    account_ids: Sequence[str],
    accounts: Mapping[str, Mapping[str, Any]],
    behavior_by_account: Mapping[str, Mapping[str, Any]] | None,
    nlp_summary_by_account: Mapping[str, Mapping[str, Any]] | None,
) -> np.ndarray:
    """Build a float64 feature matrix aligned to ``account_ids``."""
    beh_map = behavior_by_account or {}
    nlp_map = nlp_summary_by_account or {}
    return np.asarray(
        [
            extract_feature_vector(
                accounts[aid],
                behavior=beh_map.get(aid),
                nlp_summary=nlp_map.get(aid),
            )
            for aid in account_ids
        ],
        dtype=np.float64,
    )


class MLBotCalibrator:
    """Combines unsupervised IsolationForest outlier scoring with Human-in-the-Loop calibration."""

    def __init__(
        self,
        *,
        contamination: float = 0.12,
        min_isolation_cohort: int = MIN_ISOLATION_COHORT,
        min_labels_per_class: int = MIN_LABELS_PER_CLASS,
        random_state: int = 42,
    ) -> None:
        self.contamination = contamination
        self.min_isolation_cohort = min_isolation_cohort
        self.min_labels_per_class = min_labels_per_class
        self.random_state = random_state

    def compute_unsupervised_anomalies(
        self,
        accounts: Mapping[str, Mapping[str, Any]],
        behavior_by_account: Mapping[str, Mapping[str, Any]] | None = None,
        nlp_summary_by_account: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Run platform-grouped IsolationForest anomaly detection (0–100 anomaly score)."""
        by_platform: dict[str, list[str]] = defaultdict(list)
        for aid, acc in accounts.items():
            by_platform[str(acc.get("platform") or "unknown")].append(aid)

        results: dict[str, dict[str, Any]] = {}
        for aids in by_platform.values():
            if len(aids) < self.min_isolation_cohort:
                for aid in aids:
                    results[aid] = {
                        "ml_anomaly_score": None,
                        "is_ml_anomaly": False,
                        "cohort_size": len(aids),
                    }
                continue

            features = _build_feature_matrix(aids, accounts, behavior_by_account, nlp_summary_by_account)

            # Skip degenerate all-constant matrices (e.g. every account identical)
            if float(np.max(np.std(features, axis=0))) < DEGENERATE_STD_EPS:
                for aid in aids:
                    results[aid] = {
                        "ml_anomaly_score": 0.0,
                        "is_ml_anomaly": False,
                        "cohort_size": len(aids),
                    }
                continue

            features_scaled = StandardScaler().fit_transform(features)
            iso = IsolationForest(
                n_estimators=ISOLATION_N_ESTIMATORS,
                contamination=self.contamination,
                random_state=self.random_state,
            )
            iso.fit(features_scaled)
            # decision_function: positive = inlier, negative = outlier
            decisions = iso.decision_function(features_scaled)
            d_min = float(np.min(decisions))
            d_max = float(np.max(decisions))
            span = max(DEGENERATE_STD_EPS, d_max - d_min)

            for aid, dec in zip(aids, decisions, strict=True):
                norm_score = (d_max - float(dec)) / span * 100.0
                score_clamped = round(max(0.0, min(100.0, norm_score)), 2)
                is_outlier = bool(dec < 0.0 and score_clamped >= ANOMALY_SCORE_THRESHOLD)
                results[aid] = {
                    "ml_anomaly_score": score_clamped,
                    "is_ml_anomaly": is_outlier,
                    "cohort_size": len(aids),
                }

        return results

    def calibrate_with_human_labels(
        self,
        accounts: Mapping[str, Mapping[str, Any]],
        human_labels: Mapping[str, Mapping[str, Any]],
        behavior_by_account: Mapping[str, Mapping[str, Any]] | None = None,
        nlp_summary_by_account: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Train an explainable L2 LogisticRegression on analyst-verified labels (Active Learning).

        Activates once at least ``min_labels_per_class`` verified ``bot`` and ``human`` labels
        exist in Neon ``account_labels``. Returns metadata plus per-account probabilities and
        linear feature contributions (white-box explainability).
        """
        labeled_aids: list[str] = []
        y_vals: list[int] = []
        for aid, lbl_row in human_labels.items():
            if aid not in accounts:
                continue
            lbl = str(lbl_row.get("label") or "").strip().lower()
            if lbl == "bot":
                labeled_aids.append(aid)
                y_vals.append(1)
            elif lbl == "human":
                labeled_aids.append(aid)
                y_vals.append(0)

        n_bot = sum(y_vals)
        n_human = len(y_vals) - n_bot
        n_total = len(y_vals)

        if n_bot < self.min_labels_per_class or n_human < self.min_labels_per_class:
            return {
                "active": False,
                "bot_labels": n_bot,
                "human_labels": n_human,
                "min_per_class": self.min_labels_per_class,
                "blend_weight": 0.0,
                "predictions": {},
            }

        x_train = _build_feature_matrix(labeled_aids, accounts, behavior_by_account, nlp_summary_by_account)
        y_train = np.asarray(y_vals, dtype=np.int32)

        scaler = StandardScaler()
        x_train_scaled = scaler.fit_transform(x_train)
        clf = LogisticRegression(
            C=1.0,
            class_weight="balanced",
            max_iter=500,
            random_state=self.random_state,
        )
        clf.fit(x_train_scaled, y_train)
        coefs = clf.coef_[0]

        # Smoothly ramp blend weight from 0.25 (at 12 labels) up to 0.40 (at 40+ labels)
        min_total = self.min_labels_per_class * 2
        ramp = min(1.0, max(0.0, (n_total - min_total) / max(1.0, BLEND_WEIGHT_FULL_LABELS - min_total)))
        blend_weight = round(BLEND_WEIGHT_BASE + BLEND_WEIGHT_BONUS * ramp, 3)

        all_aids = list(accounts.keys())
        x_all = _build_feature_matrix(all_aids, accounts, behavior_by_account, nlp_summary_by_account)
        x_all_scaled = scaler.transform(x_all)
        probs = clf.predict_proba(x_all_scaled)[:, 1] * 100.0

        predictions: dict[str, dict[str, Any]] = {}
        for idx, aid in enumerate(all_aids):
            contribs = x_all_scaled[idx] * coefs
            raw_factors: list[tuple[float, dict[str, Any]]] = []
            for fi, (feat_key, feat_label) in enumerate(FEATURE_SPECS):
                contrib_val = round(float(contribs[fi]), 3)
                if abs(contrib_val) >= MIN_FACTOR_CONTRIBUTION:
                    raw_factors.append(
                        (
                            abs(contrib_val),
                            {
                                "feature": feat_key,
                                "label": feat_label,
                                "contribution": contrib_val,
                            },
                        )
                    )
            raw_factors.sort(key=lambda pair: pair[0], reverse=True)
            predictions[aid] = {
                "ml_bot_probability": round(float(probs[idx]), 2),
                "top_ml_factors": [item for _, item in raw_factors[:TOP_ML_FACTORS_LIMIT]],
            }

        return {
            "active": True,
            "bot_labels": n_bot,
            "human_labels": n_human,
            "min_per_class": self.min_labels_per_class,
            "blend_weight": blend_weight,
            "predictions": predictions,
        }
