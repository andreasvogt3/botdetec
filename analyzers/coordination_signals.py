"""High-precision political & cross-target coordination signal detectors.

Provides zero-ML behavioral detectors that work both during live scans and
during lightweight global ``recalibrate`` passes across Neon:
- ``detect_cross_target_duplicates``: finds accounts posting identical substantive
  texts across multiple targets or sharing exact copy-paste fingerprints across
  multiple accounts & targets.
- ``flag_rapid_upload_swarms``: flags accounts swarming a fresh YouTube video
  within a tight window after ``video_published_at`` (with strict FP guards so
  normal early subscribers are not flagged).
"""

from __future__ import annotations

import itertools
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from core.text import parse_iso_datetime
from core.text_signals import normalize_text_fingerprint

RAPID_SWARM_WINDOW_SECONDS = 300.0
RAPID_SWARM_MIN_ACCOUNTS = 3
DUPLICATE_MIN_TEXT_LEN = 30
DUPLICATE_MAX_ACCOUNTS_PER_FP = 80


def detect_cross_target_duplicates(
    posts: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, dict[str, Any]], dict[str, list[tuple[str, str, dict[str, Any]]]]]:
    """Detect accounts repeating substantive copy-paste texts across targets or accounts.

    Flags an account when either:
    - the same account repeats the same normalized text (``>= 30 chars``) across
      ``>= 2`` distinct targets, OR
    - ``>= 2`` distinct accounts post the exact same normalized text across
      ``>= 2`` distinct targets (coordinated cross-target copy-paste).

    Returns:
        Tuple of ``(per_account_summary, edges_by_platform)``.
    """
    by_plat_fp: dict[str, dict[str, list[tuple[str, str]]]] = defaultdict(lambda: defaultdict(list))
    seen_post_ids: set[str] = set()
    for post in posts:
        pid = str(post.get("post_id") or "")
        if pid:
            if pid in seen_post_ids:
                continue
            seen_post_ids.add(pid)
        fp = normalize_text_fingerprint(str(post.get("text") or ""), min_length=DUPLICATE_MIN_TEXT_LEN)
        if not fp:
            continue
        plat = str(post.get("platform") or "").lower()
        aid = str(post.get("account_id") or "")
        ctx = str(post.get("target_context") or "")
        if plat and aid and ctx:
            by_plat_fp[plat][fp].append((aid, ctx))

    per_account: dict[str, dict[str, Any]] = {}
    edges_by_platform: dict[str, list[tuple[str, str, dict[str, Any]]]] = {}

    for plat, fp_map in by_plat_fp.items():
        plat_edges = _collect_platform_duplicate_signals(fp_map, per_account)
        if plat_edges:
            edges_by_platform[plat] = plat_edges

    return per_account, edges_by_platform


def _record_account_duplicate(
    per_account: dict[str, dict[str, Any]],
    aid: str,
    target_count: int,
    peer_count: int,
    fp: str,
) -> None:
    cur = per_account.setdefault(
        aid,
        {
            "in_cross_target_duplicate": False,
            "duplicate_target_count": 0,
            "duplicate_peer_count": 0,
            "duplicate_fingerprints": [],
        },
    )
    cur["in_cross_target_duplicate"] = True
    cur["duplicate_target_count"] = max(cur["duplicate_target_count"], target_count)
    cur["duplicate_peer_count"] = max(cur["duplicate_peer_count"], peer_count)
    if fp not in cur["duplicate_fingerprints"] and len(cur["duplicate_fingerprints"]) < 5:
        cur["duplicate_fingerprints"].append(fp)


def _collect_platform_duplicate_signals(
    fp_map: Mapping[str, Sequence[tuple[str, str]]],
    per_account: dict[str, dict[str, Any]],
) -> list[tuple[str, str, dict[str, Any]]]:
    edges: list[tuple[str, str, dict[str, Any]]] = []
    for fp, entries in fp_map.items():
        acc_to_targets: dict[str, set[str]] = defaultdict(set)
        all_targets: set[str] = set()
        for aid, ctx in entries:
            acc_to_targets[aid].add(ctx)
            all_targets.add(ctx)

        if len(all_targets) < 2:
            continue

        distinct_accounts = sorted(acc_to_targets.keys())
        if len(distinct_accounts) >= 2:
            sorted_targets = sorted(all_targets)
            capped = distinct_accounts[:DUPLICATE_MAX_ACCOUNTS_PER_FP]
            for aid in distinct_accounts:
                _record_account_duplicate(per_account, aid, len(all_targets), len(distinct_accounts) - 1, fp)
            for u, v in itertools.combinations(capped, 2):
                edges.append((u, v, {"shared_targets": sorted_targets, "fingerprint": fp}))
        else:
            solo = distinct_accounts[0]
            if len(acc_to_targets[solo]) >= 2:
                _record_account_duplicate(per_account, solo, len(acc_to_targets[solo]), 0, fp)
    return edges


def _extract_video_published_at(group: Sequence[Mapping[str, Any]]) -> datetime | None:
    for post in group:
        meta = post.get("raw_metadata") or {}
        if isinstance(meta, Mapping) and meta.get("video_published_at"):
            dt = parse_iso_datetime(meta["video_published_at"])
            if dt is not None:
                return dt
    return None


def flag_rapid_upload_swarms(
    platform: str,
    group: Sequence[Mapping[str, Any]],
    account_features: Mapping[str, Mapping[str, Any]],
    post_features: dict[str, dict[str, Any]],
) -> None:
    """Flag early-comment swarm accounts posting within <= 5 min of YouTube video upload.

    False-positive guard: requires ``>= 3`` distinct accounts inside the rapid
    opening window AND flags only accounts with an additional profile/behavior
    risk cue (young/burner/numeric handle or suspicious URL/CTA/obfuscation) so
    regular organic subscribers are never penalized.
    """
    if platform != "youtube":
        return
    video_dt = _extract_video_published_at(group)
    if video_dt is None:
        return

    early_posts: list[tuple[str, str, float]] = []
    for post in group:
        pub_dt = parse_iso_datetime(post.get("published_at"))
        if pub_dt is None:
            continue
        lag = (pub_dt - video_dt).total_seconds()
        if 0.0 <= lag <= RAPID_SWARM_WINDOW_SECONDS:
            early_posts.append((str(post["post_id"]), str(post["account_id"]), lag))

    early_accounts = {aid for _, aid, _ in early_posts}
    if len(early_accounts) < RAPID_SWARM_MIN_ACCOUNTS:
        return

    for pid, aid, lag in early_posts:
        acc_f = account_features.get(aid) or {}
        p_f = post_features.get(pid) or {}
        has_risk_cue = bool(
            acc_f.get("is_young_account")
            or acc_f.get("yt_young_zero_video_hidden")
            or acc_f.get("has_numeric_handle")
            or p_f.get("has_suspicious_url")
            or p_f.get("has_scam_cta")
            or p_f.get("has_unicode_obfuscation")
            or p_f.get("in_sync_burst")
        )
        if has_risk_cue and pid in post_features:
            post_features[pid]["in_rapid_upload_swarm"] = True
            post_features[pid]["upload_lag_seconds"] = round(lag, 1)
