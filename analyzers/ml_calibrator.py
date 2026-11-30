"""Unsupervised anomaly detection (IsolationForest) and Human-in-the-Loop ML calibration.

This module uses only ``numpy`` and ``scikit-learn`` (already installed) and is imported
lazily from CLI analysis/recalibration pipelines — never at Streamlit UI startup.
"""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Any, Mapping, Optional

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


def extract_feature_vector(
    account: Mapping[str, Any],
    behavior: Optional[Mapping[str, Any]] = None,
    nlp_summary: Optional[Mapping[str, Any]] = None,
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
        inv_log_age = max(0.0, 1.0 - math.log1p(max(0.0, float(age_days))) / math.log1p(2000.0))

    has_numeric = 1.0 if beh.get("has_numeric_handle") else 0.0
    default_avatar = 1.0 if (beh.get("is_default_avatar") or account.get("is_default_avatar")) else 0.0
    susp_follow = 1.0 if beh.get("suspicious_follow_ratio") else 0.0
    low_act = 1.0 if (
        beh.get("yt_young_zero_video_hidden")
        or beh.get("reddit_low_karma_new")
        or beh.get("reddit_sleeper")
        or (beh.get("zero_videos") and beh.get("hidden_subscribers"))
    ) else 0.0
    susp_url = 1.0 if (beh.get("has_suspicious_url") or beh.get("has_scam_cta")) else 0.0
    obf = 1.0 if beh.get("has_unicode_obfuscation") else 0.0
    hijack = float(nlp.get("max_hashtag_hijacking_score") or 0.0)
    log_text_c = math.log1p(max(0, int(nlp.get("max_cluster_account_count") or 0)))
    log_narr_c = math.log1p(max(0, int(nlp.get("max_narrative_account_count") or 0)))
    burst = 1.0 if beh.get("in_sync_burst") else 0.0
    reply_chain = 1.0 if beh.get("in_scam_reply_chain") else 0.0
    coact = math.log1p(max(0, int(beh.get("coactivity_peer_count") or 0))) if beh.get("in_cross_target_coactivity") else 0.0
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
        behavior_by_account: Optional[Mapping[str, Mapping[str, Any]]] = None,
        nlp_summary_by_account: Optional[Mapping[str, Mapping[str, Any]]] = None,
    ) -> dict[str, dict[str, Any]]:
        """Run platform-grouped IsolationForest anomaly detection (0–100 anomaly score)."""
        by_platform: dict[str, list[str]] = defaultdict(list)
        for aid, acc in accounts.items():
            by_platform[str(acc.get("platform") or "unknown")].append(aid)

        results: dict[str, dict[str, Any]] = {}
        for _plat, aids in by_platform.items():
            if len(aids) < self.min_isolation_cohort:
                for aid in aids:
                    results[aid] = {
                        "ml_anomaly_score": None,
                        "is_ml_anomaly": False,
                        "cohort_size": len(aids),
                    }
                continue

            X = np.asarray(
                [
                    extract_feature_vector(
                        accounts[aid],
                        behavior=(behavior_by_account or {}).get(aid),
                        nlp_summary=(nlp_summary_by_account or {}).get(aid),
                    )
                    for aid in aids
                ],
                dtype=np.float64,
            )

            # Skip degenerate all-constant matrices (e.g. every account identical)
            if float(np.max(np.std(X, axis=0))) < 1e-6:
                for aid in aids:
                    results[aid] = {
                        "ml_anomaly_score": 0.0,
                        "is_ml_anomaly": False,
                        "cohort_size": len(aids),
                    }
                continue

            X_scaled = StandardScaler().fit_transform(X)
            iso = IsolationForest(
                n_estimators=100,
                contamination=self.contamination,
                random_state=self.random_state,
            )
            iso.fit(X_scaled)
            # decision_function: positive = inlier, negative = outlier
            decisions = iso.decision_function(X_scaled)
            # Smoothly map decision_function to [0, 100] (higher = more anomalous)
            d_min = float(np.min(decisions))
            d_max = float(np.max(decisions))
            span = max(1e-6, d_max - d_min)

            for aid, dec in zip(aids, decisions):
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
        behavior_by_account: Optional[Mapping[str, Mapping[str, Any]]] = None,
        nlp_summary_by_account: Optional[Mapping[str, Mapping[str, Any]]] = None,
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

        X_train = np.asarray(
            [
                extract_feature_vector(
                    accounts[aid],
                    behavior=(behavior_by_account or {}).get(aid),
                    nlp_summary=(nlp_summary_by_account or {}).get(aid),
                )
                for aid in labeled_aids
            ],
            dtype=np.float64,
        )
        y_train = np.asarray(y_vals, dtype=np.int32)

        scaler = StandardScaler()
        X_train_scaled = scaler.fit_transform(X_train)
        clf = LogisticRegression(
            C=1.0,
            class_weight="balanced",
            max_iter=500,
            random_state=self.random_state,
        )
        clf.fit(X_train_scaled, y_train)
        coefs = clf.coef_[0]

        # Smoothly ramp blend weight from 0.25 (at 12 labels) up to 0.40 (at 40+ labels)
        min_total = self.min_labels_per_class * 2
        ramp = min(1.0, max(0.0, (n_total - min_total) / max(1.0, 40.0 - min_total)))
        blend_weight = round(0.25 + 0.15 * ramp, 3)

        all_aids = list(accounts.keys())
        X_all = np.asarray(
            [
                extract_feature_vector(
                    accounts[aid],
                    behavior=(behavior_by_account or {}).get(aid),
                    nlp_summary=(nlp_summary_by_account or {}).get(aid),
                )
                for aid in all_aids
            ],
            dtype=np.float64,
        )
        X_all_scaled = scaler.transform(X_all)
        probs = clf.predict_proba(X_all_scaled)[:, 1] * 100.0

        predictions: dict[str, dict[str, Any]] = {}
        for idx, aid in enumerate(all_aids):
            contribs = X_all_scaled[idx] * coefs
            ranked = sorted(
                (
                    {
                        "feature": FEATURE_SPECS[fi][0],
                        "label": FEATURE_SPECS[fi][1],
                        "contribution": round(float(contribs[fi]), 3),
                    }
                    for fi in range(len(FEATURE_SPECS))
                    if abs(float(contribs[fi])) >= 0.05
                ),
                key=lambda item: abs(item["contribution"]),
                reverse=True,
            )[:4]
            predictions[aid] = {
                "ml_bot_probability": round(float(probs[idx]), 2),
                "top_ml_factors": ranked,
            }

        return {
            "active": True,
            "bot_labels": n_bot,
            "human_labels": n_human,
            "min_per_class": self.min_labels_per_class,
            "blend_weight": blend_weight,
            "predictions": predictions,
        }
