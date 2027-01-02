"""End-to-end analysis, ML calibration, NetworkX campaign profiling, and Rich reporting."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Mapping, Sequence
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table

from core.console import make_safe_console
from core.constants import BOT_TYPE_BENIGN, RISK_CAMPAIGN_THRESHOLD, RISK_CRITICAL_THRESHOLD
from core.text import parse_iso_datetime
from core.text_signals import classify_conflict_topic, extract_topic_keywords
from database import DatabaseClient
from pipeline.normalizer import backfill_post_metadata, discover_json_files, load_and_normalize_exports

TOP_SUSPECTS_LIMIT = 12
FP_CANDIDATES_LIMIT = 8
REASON_PREVIEW_MAX_LEN = 110
FP_REASON_PREVIEW_MAX_LEN = 105

# Reference organic / irony / counter-speech handles highlighted in the false-positive check table.
FP_CHECK_PRIORITY_HANDLES = frozenset(
    {
        "@netzpolitik_kritik",
        "@zuerst_kaffee",
        "@meme_archiv_de",
        "@f_richter_law",
    }
)


def _score_style(score: float) -> str:
    """Return Rich color style based on bot_score severity."""
    if score >= RISK_CRITICAL_THRESHOLD:
        return "bold red"
    if score >= RISK_CAMPAIGN_THRESHOLD:
        return "bold yellow"
    return "bold green"


def _truncate_preview(text: str, max_len: int) -> str:
    """Truncate long reason previews with an ellipsis."""
    return text if len(text) <= max_len else f"{text[: max_len - 3]}..."


def _render_overview_table(
    console: Console,
    json_files: Sequence[Path],
    accounts: Mapping[str, Mapping[str, Any]],
    posts: Sequence[Mapping[str, Any]],
    campaigns: Sequence[Mapping[str, Any]],
    db_counts: Mapping[str, int],
    high_risk_count: int,
) -> None:
    """Print the high-level pipeline metrics and Neon row-count summary table."""
    clusters = {p["cluster_id"] for p in posts if p.get("cluster_id")}
    overview = Table(title="Analyse- & Neon-Persistenz-Übersicht", header_style="bold cyan")
    overview.add_column("Metrik", style="bold")
    overview.add_column("Wert", justify="right")
    overview.add_row("Verarbeitete Dateien", ", ".join(p.name for p in json_files))
    overview.add_row("Analysierte Accounts", str(len(accounts)))
    overview.add_row("Analysierte Posts", str(len(posts)))
    overview.add_row("Erkannte Text-Cluster (DBSCAN)", str(len(clusters)))
    overview.add_row("Hochverdächtige Accounts (Score >= 70)", str(high_risk_count))
    overview.add_row("Erkannte Kampagnen (NetworkX)", str(len(campaigns)))
    overview.add_row(
        "Neon-DB Tabellenstände (accounts / posts / campaigns / watchlist)",
        f"{db_counts.get('accounts', 0)} / {db_counts.get('posts', 0)} / "
        f"{db_counts.get('campaigns', 0)} / {db_counts.get('watchlist', 0)}",
    )
    console.print(overview)


def _render_top_suspects_table(
    console: Console,
    all_accounts: Sequence[Mapping[str, Any]],
) -> None:
    """Print the top highest-scoring accounts with their primary white-box indicators."""
    top_table = Table(title="Top-Verdächtige Accounts (nach Bot-Score)", header_style="bold red")
    top_table.add_column("#", justify="right", style="bold")
    top_table.add_column("Plattform")
    top_table.add_column("Handle", style="bold")
    top_table.add_column("Score", justify="right")
    top_table.add_column("Bot-Typ")
    top_table.add_column("Starke Signale", justify="right")
    top_table.add_column("Haupt-Indikatoren")

    for rank, acc in enumerate(all_accounts[:TOP_SUSPECTS_LIMIT], start=1):
        score = float(acc["bot_score"])
        ind = acc.get("indicators") or {}
        strong_cnt = ind.get("strong_signal_count", 0)
        reason_preview = _truncate_preview("; ".join((ind.get("reasons") or [])[:2]), REASON_PREVIEW_MAX_LEN)

        top_table.add_row(
            str(rank),
            str(acc["platform"]),
            escape(str(acc.get("handle") or acc["account_id"])),
            f"[{_score_style(score)}]{score:.1f}[/{_score_style(score)}]",
            escape(str(acc.get("bot_type") or BOT_TYPE_BENIGN)),
            str(strong_cnt),
            escape(reason_preview),
        )
    console.print(top_table)


def _render_false_positive_table(
    console: Console,
    all_accounts: Sequence[Mapping[str, Any]],
) -> None:
    """Print selected benign/dampened accounts to verify false-positive guardrails."""
    fp_candidates: list[Mapping[str, Any]] = []
    seen_ids: set[str] = set()

    for acc in all_accounts:
        handle = str(acc.get("handle") or "")
        if handle in FP_CHECK_PRIORITY_HANDLES and acc["account_id"] not in seen_ids:
            fp_candidates.append(acc)
            seen_ids.add(str(acc["account_id"]))

    for acc in all_accounts:
        if len(fp_candidates) >= FP_CANDIDATES_LIMIT:
            break
        aid = str(acc["account_id"])
        if aid in seen_ids or float(acc["bot_score"]) >= RISK_CAMPAIGN_THRESHOLD:
            continue
        ind = acc.get("indicators") or {}
        beh = ind.get("behavior_summary") or {}
        if (
            ind.get("false_positive_cap_applied")
            or ind.get("established_organic_dampening")
            or (acc["platform"] == "youtube" and beh.get("zero_videos"))
        ):
            fp_candidates.append(acc)
            seen_ids.add(aid)

    fp_table = Table(
        title="False-Positive-Checks (Ironie, Gegenrede, 0-Video-Zuschauer)",
        header_style="bold green",
    )
    fp_table.add_column("Plattform")
    fp_table.add_column("Handle", style="bold")
    fp_table.add_column("Alter (Tage)", justify="right")
    fp_table.add_column("Score", justify="right")
    fp_table.add_column("Bot-Typ")
    fp_table.add_column("FP-Bewertung / Begründung")

    for acc in fp_candidates:
        score = float(acc["bot_score"])
        age = acc.get("account_age_days")
        age_str = f"{age:.0f}" if age is not None else "-"
        ind = acc.get("indicators") or {}
        reasons = _truncate_preview("; ".join((ind.get("reasons") or [])[:2]), FP_REASON_PREVIEW_MAX_LEN)
        fp_table.add_row(
            str(acc["platform"]),
            escape(str(acc.get("handle") or acc["account_id"])),
            age_str,
            f"[{_score_style(score)}]{score:.1f}[/{_score_style(score)}]",
            escape(str(acc.get("bot_type") or BOT_TYPE_BENIGN)),
            escape(reasons),
        )
    console.print(fp_table)


def _render_campaigns_table(
    console: Console,
    accounts: Mapping[str, Mapping[str, Any]],
    campaigns: Sequence[Mapping[str, Any]],
) -> None:
    """Print detected coordinated campaigns or an empty-state panel."""
    if not campaigns:
        console.print(
            Panel(
                "Keine koordinierten Bot-Kampagnen in den analysierten Datensätzen erkannt.",
                title="Erkannte Kampagnen (NetworkX)",
                border_style="yellow",
            )
        )
        return

    camp_table = Table(title="Erkannte Koordinierte Kampagnen (NetworkX)", header_style="bold magenta")
    camp_table.add_column("Campaign-ID", style="bold", no_wrap=True)
    camp_table.add_column("Typ")
    camp_table.add_column("Acc / Posts", justify="right")
    camp_table.add_column("Ø Score", justify="right")
    camp_table.add_column("Frühester Account")
    camp_table.add_column("Koordinations-Signale")

    for camp in campaigns:
        pz_id = str(camp.get("patient_zero_account_id") or "")
        pz_acc = accounts.get(pz_id) or {}
        pz_label = f"{pz_acc.get('handle') or pz_id} ({pz_id})"
        signals = camp.get("coordination_signals") or {}
        edge_counts = signals.get("edge_counts") or {}
        edges_str = ", ".join(f"{k}={v}" for k, v in edge_counts.items()) or "-"
        burst_span = signals.get("burst_span_seconds")
        span_str = f"Burst={burst_span:.1f}s" if burst_span is not None else "Burst=-"
        density = signals.get("graph_density", 0.0)
        sig_summary = f"{edges_str} | Dichte={density:.2f} | {span_str}"

        camp_table.add_row(
            escape(str(camp["campaign_id"])),
            escape(str(camp["campaign_type"])),
            f"{camp['account_count']} / {camp['post_count']}",
            f"[bold red]{camp['avg_bot_score']:.1f}[/bold red]",
            escape(pz_label),
            escape(sig_summary),
        )
    console.print(camp_table)


def render_analysis_report(
    console: Console,
    json_files: Sequence[Path],
    accounts: Mapping[str, Mapping[str, Any]],
    posts: Sequence[Mapping[str, Any]],
    campaigns: Sequence[Mapping[str, Any]],
    db_counts: Mapping[str, int],
) -> None:
    """Render Rich summary tables for top suspects, false-positive checks, and campaigns."""
    all_accounts = sorted(
        accounts.values(),
        key=lambda a: (-float(a["bot_score"]), str(a["account_id"])),
    )
    high_risk_count = sum(1 for a in all_accounts if float(a["bot_score"]) >= RISK_CRITICAL_THRESHOLD)
    _render_overview_table(console, json_files, accounts, posts, campaigns, db_counts, high_risk_count)
    _render_top_suspects_table(console, all_accounts)
    _render_false_positive_table(console, all_accounts)
    _render_campaigns_table(console, accounts, campaigns)


def build_nlp_summary_by_account(
    posts_by_account: Mapping[str, Sequence[Mapping[str, Any]]],
) -> dict[str, dict[str, Any]]:
    """Build lightweight per-account NLP summaries for ML feature extraction."""
    out: dict[str, dict[str, Any]] = {}
    for aid, acc_posts in posts_by_account.items():
        nlp_list = [p.get("nlp_metrics") or {} for p in acc_posts]
        out[aid] = {
            "max_hashtag_hijacking_score": max(
                (float(m.get("hashtag_hijacking_score") or 0.0) for m in nlp_list),
                default=0.0,
            ),
            "max_cluster_account_count": max(
                (int(m.get("cluster_account_count") or 0) for m in nlp_list),
                default=0,
            ),
            "max_narrative_account_count": max(
                (int(m.get("narrative_account_count") or 0) for m in nlp_list),
                default=0,
            ),
        }
    return out


def _score_and_calibrate_accounts(
    accounts: dict[str, dict[str, Any]],
    posts_by_account: Mapping[str, Sequence[Mapping[str, Any]]],
    account_behavior: Mapping[str, Mapping[str, Any]],
    human_labels: Mapping[str, Mapping[str, Any]],
    *,
    calibration_accounts: Mapping[str, Mapping[str, Any]] | None = None,
    preserve_existing_age: bool = False,
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """Run IsolationForest anomaly scoring, Active-Learning calibration, and BotScorer in place."""
    from analyzers.ml_calibrator import MLBotCalibrator
    from analyzers.scorer import BotScorer

    nlp_summary_by_acc = build_nlp_summary_by_account(posts_by_account)
    calibrator = MLBotCalibrator()
    anomalies_by_acc = calibrator.compute_unsupervised_anomalies(
        accounts=accounts,
        behavior_by_account=account_behavior,
        nlp_summary_by_account=nlp_summary_by_acc,
    )

    al_result = calibrator.calibrate_with_human_labels(
        accounts=calibration_accounts if calibration_accounts is not None else accounts,
        human_labels=human_labels,
        behavior_by_account=account_behavior,
        nlp_summary_by_account=nlp_summary_by_acc,
    )
    al_preds = al_result.get("predictions") or {}

    scorer = BotScorer()
    for aid, acc in accounts.items():
        acc_beh = account_behavior.get(aid) or {}
        if not preserve_existing_age or acc_beh.get("account_age_days") is not None:
            acc["account_age_days"] = acc_beh.get("account_age_days")
        acc_posts_nlp = [p.get("nlp_metrics") or {} for p in posts_by_account.get(aid, [])]
        pred = al_preds.get(aid) or {}
        cal_payload = {
            "active": bool(al_result.get("active")),
            "blend_weight": al_result.get("blend_weight", 0.0),
            "bot_labels": al_result.get("bot_labels", 0),
            "human_labels": al_result.get("human_labels", 0),
            "ml_bot_probability": pred.get("ml_bot_probability"),
            "top_ml_factors": pred.get("top_ml_factors", []),
        }
        scored = scorer.score_account(
            platform=str(acc["platform"]),
            account_behavior=acc_beh,
            account_posts_nlp=acc_posts_nlp,
            ml_anomaly=anomalies_by_acc.get(aid),
            ml_calibration=cal_payload,
        )
        acc["bot_score"] = scored["bot_score"]
        acc["bot_type"] = scored["bot_type"]
        acc["indicators"] = scored["indicators"]

    return anomalies_by_acc, al_result


def _collect_cross_target_contexts(posts: Sequence[Mapping[str, Any]]) -> list[str]:
    """Compute scoped cross-target campaign context identifiers per platform."""
    from analyzers.network_profiler import cross_target_context

    targets_by_platform: dict[str, set[str]] = {}
    for post in posts:
        plat = str(post.get("platform") or "")
        ctx = str(post.get("target_context") or "")
        if plat and ctx:
            targets_by_platform.setdefault(plat, set()).add(ctx)
    return [
        cross_target_context(plat, target_ctxs)
        for plat, target_ctxs in sorted(targets_by_platform.items())
    ]


def _run_behavior_scoring_and_campaigns(
    *,
    accounts: dict[str, dict[str, Any]],
    posts: list[dict[str, Any]],
    nlp_by_post: Mapping[str, Mapping[str, Any]],
    ref_time: datetime,
    human_labels: Mapping[str, Mapping[str, Any]],
    historical_activity: Sequence[Mapping[str, Any]] | None = None,
    extra_accounts: Mapping[str, Mapping[str, Any]] | None = None,
    preserve_existing_age: bool = False,
    on_behavior_start: Any = None,
    on_scoring_start: Any = None,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], dict[str, Any]]:
    """Run behavior analysis, bot scoring/ML calibration, and campaign profiling."""
    from analyzers.behavior_features import BehaviorFeatureExtractor
    from analyzers.network_profiler import NetworkProfiler

    if on_behavior_start is not None:
        on_behavior_start()
    behavior_extractor = BehaviorFeatureExtractor()
    account_behavior, post_behavior = behavior_extractor.analyze_dataset(
        accounts=accounts,
        posts=posts,
        nlp_by_post=nlp_by_post,
        reference_time=ref_time,
        historical_activity=historical_activity,
    )
    posts_by_account: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for post in posts:
        post["behavior_metrics"] = post_behavior.get(str(post["post_id"])) or {}
        posts_by_account[str(post["account_id"])].append(post)

    if on_scoring_start is not None:
        on_scoring_start()
    combined_accounts: Mapping[str, Mapping[str, Any]] = (
        {**extra_accounts, **accounts} if extra_accounts else accounts
    )
    anomalies_by_acc, al_result = _score_and_calibrate_accounts(
        accounts=accounts,
        posts_by_account=posts_by_account,
        account_behavior=account_behavior,
        human_labels=human_labels,
        calibration_accounts=combined_accounts if extra_accounts else None,
        preserve_existing_age=preserve_existing_age,
    )

    campaigns = NetworkProfiler().detect_campaigns(
        accounts=combined_accounts,
        posts=posts,
        historical_activity=historical_activity,
    )
    return campaigns, anomalies_by_acc, al_result


def _post_to_activity_summary(post: Mapping[str, Any]) -> dict[str, Any]:
    """Build a lightweight activity summary row matching ``DatabaseClient.list_post_activity_summary``."""
    raw_meta_val = post.get("raw_metadata")
    raw_meta: Mapping[str, Any] = raw_meta_val if isinstance(raw_meta_val, Mapping) else {}
    return {
        "post_id": post.get("post_id"),
        "account_id": post.get("account_id"),
        "platform": post.get("platform"),
        "target_context": post.get("target_context"),
        "published_at": post.get("published_at"),
        "source_channel_id": raw_meta.get("source_channel_id"),
        "subreddit": raw_meta.get("subreddit"),
        "reddit_post_id": raw_meta.get("post_id"),
    }


def _account_recal_signature(acc: Mapping[str, Any]) -> str:
    """Canonical fingerprint of mutable account fields written by ``run_recalibrate``."""
    age = acc.get("account_age_days")
    payload = {
        "account_age_days": round(float(age), 4) if age is not None else None,
        "bot_score": round(float(acc.get("bot_score") or 0.0), 2),
        "bot_type": str(acc.get("bot_type") or BOT_TYPE_BENIGN),
        "indicators": acc.get("indicators") or {},
    }
    return json.dumps(payload, sort_keys=True, default=str)


def _post_recal_signature(post: Mapping[str, Any]) -> str:
    """Canonical fingerprint of mutable post fields written by ``run_recalibrate``."""
    payload = {
        "lang": post.get("lang"),
        "hashtags": list(post.get("hashtags") or []),
        "urls": list(post.get("urls") or []),
        "cluster_id": str(post["cluster_id"]) if post.get("cluster_id") else None,
        "nlp_metrics": post.get("nlp_metrics") or {},
        "behavior_metrics": post.get("behavior_metrics") or {},
    }
    return json.dumps(payload, sort_keys=True, default=str)


def run_analyze_files(
    json_files: Sequence[Path],
    platform_filter: str | None = None,
    *,
    db: DatabaseClient | None = None,
    historical_activity: list[dict[str, Any]] | None = None,
    human_labels: Mapping[str, Mapping[str, Any]] | None = None,
    existing_accounts_map: Mapping[str, Mapping[str, Any]] | None = None,
    allow_sample: bool = False,
) -> dict[str, Any]:
    """Run NLP (incl. narrative clusters), behavior/entropy/co-activity, ML calibration, NetworkX & DB upsert."""
    from analyzers import NLPFeatureExtractor

    console = make_safe_console(width=130)
    if not json_files:
        console.print("[yellow]Keine JSON-Dateien zum Analysieren übergeben.[/yellow]")
        return {"accounts": 0, "posts": 0, "campaigns": 0}

    console.print(f"[bold cyan]1/5[/bold cyan] Lade Rohdaten aus {len(json_files)} Datei(en)...")
    accounts, posts, target_contexts, ref_time = load_and_normalize_exports(
        json_files,
        platform_filter=platform_filter,
    )
    if not posts:
        console.print("[yellow]Keine Posts zum Analysieren gefunden.[/yellow]")
        return {"accounts": 0, "posts": 0, "campaigns": 0}

    if not allow_sample and any(
        str((p.get("raw_metadata") or {}).get("source") or "").lower() == "sample_fallback"
        for p in posts
    ):
        raise ValueError(
            "Synthetische Demo-Daten (source='sample_fallback') werden standardmäßig nicht in PostgreSQL importiert. "
            "Nutze `--allow-sample` für explizite Demo-Imports."
        )

    db_ctx = nullcontext(db) if db is not None else DatabaseClient()
    with db_ctx as active_db:
        activity = (
            historical_activity
            if historical_activity is not None
            else active_db.list_post_activity_summary(platform=platform_filter)
        )
        labels = human_labels if human_labels is not None else active_db.list_account_labels()
        if existing_accounts_map is not None:
            stored_accounts_map: Mapping[str, Mapping[str, Any]] = existing_accounts_map
        elif labels:
            stored_accounts_map = {
                str(a["account_id"]): a for a in active_db.list_accounts(platform=platform_filter)
            }
        else:
            stored_accounts_map = {}

        console.print(
            "[bold cyan]2/5[/bold cyan] Berechne lokale NLP-Embeddings (MiniLM), DBSCAN- & Narrativ-Cluster..."
        )
        nlp_by_post = NLPFeatureExtractor().analyze_posts(posts)
        for post in posts:
            metrics = nlp_by_post.get(str(post["post_id"])) or {}
            post["cluster_id"] = metrics.get("cluster_id")
            post["nlp_metrics"] = metrics

        campaigns, _anomalies, _al = _run_behavior_scoring_and_campaigns(
            accounts=accounts,
            posts=posts,
            nlp_by_post=nlp_by_post,
            ref_time=ref_time,
            human_labels=labels,
            historical_activity=activity,
            extra_accounts=stored_accounts_map,
            preserve_existing_age=False,
            on_behavior_start=lambda: console.print(
                "[bold cyan]3/5[/bold cyan] Berechne Verhalten, Entropie/Schlafphasen & Ko-Aktivität..."
            ),
            on_scoring_start=lambda: console.print(
                "[bold cyan]4/5[/bold cyan] Berechne Bot-Scores, IsolationForest-Anomalien, Active-Learning & Kampagnen..."
            ),
        )
        generated_ct_contexts = [
            str(c["target_context"])
            for c in campaigns
            if str(c.get("target_context") or "").startswith("cross_target:")
        ]
        contexts_to_replace = list(
            dict.fromkeys([*target_contexts, *_collect_cross_target_contexts(posts), *generated_ct_contexts])
        )

        console.print("[bold cyan]5/5[/bold cyan] Speichere Ergebnisse per Batch-Upsert in PostgreSQL...")
        active_db.upsert_accounts(list(accounts.values()))
        active_db.upsert_posts(posts)
        active_db.replace_campaigns(campaigns, target_contexts=contexts_to_replace)
        db_counts = active_db.get_table_counts()

    if isinstance(historical_activity, list):
        existing_ids = {str(row.get("post_id")) for row in historical_activity if row.get("post_id")}
        for post in posts:
            pid = str(post.get("post_id") or "")
            if pid and pid not in existing_ids:
                historical_activity.append(_post_to_activity_summary(post))
                existing_ids.add(pid)

    console.print()
    render_analysis_report(
        console=console,
        json_files=json_files,
        accounts=accounts,
        posts=posts,
        campaigns=campaigns,
        db_counts=db_counts,
    )
    return {
        "accounts": len(accounts),
        "posts": len(posts),
        "campaigns": len(campaigns),
    }


def _collect_group_context_hints(grp: Sequence[Mapping[str, Any]]) -> tuple[str, list[str]]:
    """Collect context title hints and hashtags from a post group for topic classification."""
    hints: list[str] = []
    tags: list[str] = []
    for post in grp[:12]:
        ctx = str(post.get("target_context") or "").strip()
        if ctx and ctx not in hints:
            hints.append(ctx)
        meta = post.get("raw_metadata")
        if isinstance(meta, Mapping):
            hints.extend(
                str(meta[k])
                for k in ("video_title", "post_title", "source_channel_title", "subreddit")
                if meta.get(k) and str(meta[k]) not in hints
            )
        tags.extend(str(tag) for tag in (post.get("hashtags") or ()) if tag)
    return " ".join(hints), tags[:24]


def _backfill_cluster_keywords(
    posts: Sequence[dict[str, Any]],
    nlp_by_post: dict[str, dict[str, Any]],
) -> None:
    """Populate PII-free keywords and refresh conflict_topic for existing clustered posts without PyTorch."""
    by_cluster: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_narrative: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for post in posts:
        pid = str(post["post_id"])
        metrics = nlp_by_post.get(pid) or {}
        if post.get("cluster_id"):
            by_cluster[str(post["cluster_id"])].append(post)
        if metrics.get("narrative_cluster_id"):
            by_narrative[str(metrics["narrative_cluster_id"])].append(post)

    for grp in by_cluster.values():
        texts = [str(p.get("text") or "") for p in grp if p.get("text")]
        if not texts:
            continue
        kws = extract_topic_keywords(texts, top_n=5)
        ctx_blob, tags = _collect_group_context_hints(grp)
        topic = classify_conflict_topic(ctx_blob, texts, tags)
        for p in grp:
            m = nlp_by_post.setdefault(str(p["post_id"]), {})
            m.setdefault("cluster_keywords", kws)
            m["conflict_topic"] = topic
            p["nlp_metrics"] = m

    for grp in by_narrative.values():
        texts = [str(p.get("text") or "") for p in grp if p.get("text")]
        if not texts:
            continue
        kws = extract_topic_keywords(texts, top_n=5)
        ctx_blob, tags = _collect_group_context_hints(grp)
        topic = classify_conflict_topic(ctx_blob, texts, tags)
        for p in grp:
            m = nlp_by_post.setdefault(str(p["post_id"]), {})
            m.setdefault("narrative_keywords", kws)
            m["conflict_topic"] = topic
            p["nlp_metrics"] = m


def _prepare_recalibrate_nlp(
    console: Console,
    posts: list[dict[str, Any]],
    *,
    with_nlp: bool,
) -> dict[str, dict[str, Any]]:
    if with_nlp:
        from analyzers import NLPFeatureExtractor

        console.print("[bold cyan]1b/4[/bold cyan] Berechne globale NLP-Cluster & Narrativ-Keywords (MiniLM)...")
        nlp_by_post = NLPFeatureExtractor().analyze_posts(posts)
        for post in posts:
            metrics = nlp_by_post.get(str(post["post_id"])) or {}
            post["cluster_id"] = metrics.get("cluster_id")
            post["nlp_metrics"] = metrics
        return nlp_by_post

    nlp_by_post = {str(p["post_id"]): dict(p.get("nlp_metrics") or {}) for p in posts}
    _backfill_cluster_keywords(posts, nlp_by_post)
    return nlp_by_post


def run_recalibrate(
    platform_filter: str | None = None,
    *,
    with_nlp: bool = False,
) -> dict[str, Any]:
    """Recalibrate all accounts & campaigns directly in PostgreSQL with automatic metadata backfill.

    By default does NOT load PyTorch/MiniLM — backfills missing ``lang``/``hashtags``/``urls``
    and cluster keywords, recomputes global cross-target duplicates, rapid upload swarms,
    entropy, co-activity, IsolationForest, and Active Learning in seconds.
    Only changed rows are written back (without bumping ``updated_at``) to keep storage/WAL
    low and preserve 30-day TTL expiration.
    """
    console = make_safe_console(width=120)
    console.print("[bold cyan]1/4[/bold cyan] Lade Bestand (Accounts, Posts & Analyst-Labels) aus PostgreSQL...")
    with DatabaseClient() as db:
        raw_accounts = db.list_accounts(platform=platform_filter)
        raw_posts = db.list_posts(platform=platform_filter)
        human_labels = db.list_account_labels()

    if not raw_accounts or not raw_posts:
        console.print("[yellow]Keine Accounts/Posts in der Datenbank zur Rekalibrierung vorhanden.[/yellow]")
        return {"accounts": 0, "campaigns": 0, "active_learning": False}

    accounts: dict[str, dict[str, Any]] = {str(a["account_id"]): dict(a) for a in raw_accounts}
    posts: list[dict[str, Any]] = [dict(p) for p in raw_posts]
    orig_account_sigs = {aid: _account_recal_signature(acc) for aid, acc in accounts.items()}
    orig_post_sigs = {str(p["post_id"]): _post_recal_signature(p) for p in posts}

    backfilled = backfill_post_metadata(posts)
    if any(backfilled.values()):
        console.print(
            f"[dim]Metadaten-Backfill: +{backfilled['lang']} Sprachen, "
            f"+{backfilled['hashtags']} Hashtag-Posts, +{backfilled['urls']} URL-Posts[/dim]"
        )

    nlp_by_post = _prepare_recalibrate_nlp(console, posts, with_nlp=with_nlp)
    ts_valid = [
        dt
        for p in posts
        if p.get("published_at") and (dt := parse_iso_datetime(str(p["published_at"]))) is not None
    ]
    ref_time = max(ts_valid) if ts_valid else datetime.now(timezone.utc)

    campaigns, anomalies_by_acc, al_result = _run_behavior_scoring_and_campaigns(
        accounts=accounts,
        posts=posts,
        nlp_by_post=nlp_by_post,
        ref_time=ref_time,
        human_labels=human_labels,
        preserve_existing_age=True,
        on_behavior_start=lambda: console.print(
            f"[bold cyan]2/4[/bold cyan] Berechne Entropie, 24h-Schlafphasen, Copy-Paste & Ko-Aktivität über "
            f"{len(accounts)} Accounts / {len(posts)} Posts..."
        ),
        on_scoring_start=lambda: console.print(
            "[bold cyan]3/4[/bold cyan] Starte IsolationForest-Anomalie-Scan & Active-Learning-Kalibrierung..."
        ),
    )
    all_contexts = sorted(
        {str(p["target_context"]) for p in posts if p.get("target_context")}
        | set(_collect_cross_target_contexts(posts))
        | {f"cross_target:{a['platform']}" for a in accounts.values()}
    )

    changed_accounts = [
        acc for aid, acc in accounts.items() if _account_recal_signature(acc) != orig_account_sigs[aid]
    ]
    changed_posts = [
        post for post in posts if _post_recal_signature(post) != orig_post_sigs[str(post["post_id"])]
    ]

    content_insights, _ = _build_content_insights_batch(
        accounts=list(accounts.values()),
        posts=posts,
        campaigns=campaigns,
    )

    console.print(
        f"[bold cyan]4/4[/bold cyan] Schreibe geänderte Datensätze, Kampagnen & Inhalts-Auswertungen nach PostgreSQL "
        f"({len(changed_accounts)}/{len(accounts)} Accounts, {len(changed_posts)}/{len(posts)} Posts, "
        f"{len(content_insights)} Content-Insights)..."
    )
    recal_platforms = (
        [platform_filter]
        if platform_filter
        else sorted({str(a["platform"]) for a in accounts.values() if a.get("platform")})
    )
    with DatabaseClient() as db:
        if changed_accounts:
            db.upsert_accounts(changed_accounts, touch_updated_at=False)
        if changed_posts:
            db.upsert_posts(changed_posts, touch_updated_at=False)
        db.replace_campaigns(
            campaigns,
            target_contexts=all_contexts,
            cross_target_platforms=recal_platforms,
        )
        if content_insights:
            db.upsert_content_insights(content_insights)

    anom_cnt = sum(1 for v in anomalies_by_acc.values() if v.get("is_ml_anomaly"))
    al_state = (
        f"AKTIV (Gewicht {al_result['blend_weight']:.0%}, {al_result['bot_labels']} Bot / {al_result['human_labels']} Mensch)"
        if al_result.get("active")
        else f"wartet auf Labels ({al_result['bot_labels']}/{al_result['min_per_class']} Bot, {al_result['human_labels']}/{al_result['min_per_class']} Mensch)"
    )
    llm_cnt = sum(1 for item in content_insights if item.get("mode") == "hybrid_llm")
    console.print(
        f"[bold green]Rekalibrierung abgeschlossen:[/bold green] {len(accounts)} Accounts "
        f"({len(changed_accounts)} aktualisiert), {len(changed_posts)}/{len(posts)} Posts aktualisiert, "
        f"{len(campaigns)} Kampagnen, {len(content_insights)} Inhalts-Briefings ({llm_cnt} KI-angereichert), "
        f"{anom_cnt} IsolationForest-Ausreißer, Active Learning: {al_state}."
    )
    return {
        "accounts": len(accounts),
        "updated_accounts": len(changed_accounts),
        "updated_posts": len(changed_posts),
        "campaigns": len(campaigns),
        "content_insights": len(content_insights),
        "llm_enriched": llm_cnt,
        "anomalies": anom_cnt,
        "backfilled": backfilled,
        "active_learning": bool(al_result.get("active")),
    }


def _build_content_insights_batch(
    *,
    accounts: Sequence[Mapping[str, Any]],
    posts: Sequence[Mapping[str, Any]],
    campaigns: Sequence[Mapping[str, Any]],
    use_llm: bool | None = None,
) -> tuple[list[dict[str, Any]], str]:
    """Compute hybrid content insights using Gemini when configured and allowed."""
    from core.intelligence.content import build_all_content_insights
    from core.intelligence.llm_synthesizer import resolve_gemini_config

    api_key, model_name = resolve_gemini_config()
    enable_llm = bool(api_key) if use_llm is None else (use_llm and bool(api_key))
    mode_desc = f"Hybrid ({model_name})" if enable_llm else "Deterministisch (ohne LLM-Key)"
    insights = build_all_content_insights(
        accounts=accounts,
        posts=posts,
        campaigns=campaigns,
        use_llm=enable_llm,
    )
    return insights, mode_desc


def run_content_insights(
    platform_filter: str | None = None,
    *,
    use_llm: bool | None = None,
) -> dict[str, Any]:
    """Generate and persist hybrid PII-free content & framing briefings in PostgreSQL."""
    console = make_safe_console(width=120)
    console.print("[bold cyan]1/2[/bold cyan] Lade Bestand für inhaltliche Auswertung...")

    with DatabaseClient() as db:
        accounts = db.list_accounts(platform=platform_filter)
        posts = db.list_posts(platform=platform_filter)
        campaigns = db.list_campaigns(platform=platform_filter)

    if not posts:
        console.print("[yellow]Keine Posts für die inhaltliche Auswertung vorhanden.[/yellow]")
        return {"insights": 0, "llm_enriched": 0}

    insights, mode_desc = _build_content_insights_batch(
        accounts=accounts,
        posts=posts,
        campaigns=campaigns,
        use_llm=use_llm,
    )
    console.print(
        f"[bold cyan]2/2[/bold cyan] Speichere {len(insights)} PII-freie Inhalts-Briefings ({mode_desc}) in PostgreSQL..."
    )
    with DatabaseClient() as db:
        written = db.upsert_content_insights(insights)

    llm_cnt = sum(1 for item in insights if item.get("mode") == "hybrid_llm")
    console.print(
        f"[bold green]Inhaltliche Auswertung fertig:[/bold green] {written} Briefings gespeichert "
        f"({llm_cnt} KI-Synthese, {written - llm_cnt} deterministisch)."
    )
    return {"insights": written, "llm_enriched": llm_cnt}


def run_analyze(
    input_path: Path,
    platform_filter: str | None = None,
    *,
    allow_sample: bool = False,
) -> None:
    """Discover JSON files under input_path and execute the full analysis pipeline."""
    json_files = discover_json_files(input_path)
    if not json_files:
        raise FileNotFoundError(f"No JSON files found under: {input_path}")
    run_analyze_files(json_files, platform_filter=platform_filter, allow_sample=allow_sample)
