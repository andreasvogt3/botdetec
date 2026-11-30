"""Central CLI entry point for the botdetec pipeline (YouTube & X)."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table

from analyzers import (
    BehaviorFeatureExtractor,
    BotScorer,
    NLPFeatureExtractor,
    NetworkProfiler,
)
from analyzers.behavior_features import parse_iso_datetime
from collectors.x_collector import (
    RAW_DATA_DIR as X_RAW_DATA_DIR,
    _clean_hashtag,
    _safe_filename_tag,
    fetch_x_hashtag_data,
)
from collectors.youtube_collector import RAW_DATA_DIR as YT_RAW_DATA_DIR, fetch_youtube_data
from database import DatabaseClient
from scripts.inspect_data import inspect_raw_file


def run_fetch_youtube(video_id: str, max_comments: int = 100) -> None:
    """Fetch YouTube comments and channel metadata, save to JSON, and inspect the output."""
    fetch_youtube_data(video_id=video_id, max_comments=max_comments)
    output_path = YT_RAW_DATA_DIR / f"youtube_{video_id}.json"
    inspect_raw_file(output_path)


def run_fetch_x(hashtag: str, max_tweets: int = 100) -> None:
    """Fetch X hashtag tweets and user metadata, save to JSON, and inspect the output."""
    clean_tag = _clean_hashtag(hashtag)
    fetch_x_hashtag_data(hashtag=clean_tag, max_tweets=max_tweets)
    output_path = X_RAW_DATA_DIR / f"x_{_safe_filename_tag(clean_tag)}.json"
    inspect_raw_file(output_path)


def _discover_json_files(input_path: Path) -> list[Path]:
    """Resolve one or more raw JSON export files from a directory or file path."""
    if not input_path.exists():
        raise FileNotFoundError(f"Input path does not exist: {input_path}")
    if input_path.is_file():
        return [input_path]
    return sorted(p for p in input_path.glob("*.json") if p.is_file())


def _load_and_normalize_exports(
    json_files: Sequence[Path],
    platform_filter: Optional[str] = None,
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]], list[str], datetime]:
    """Load YouTube and X raw JSON files into unified accounts and posts structures."""
    accounts: dict[str, dict[str, Any]] = {}
    posts: list[dict[str, Any]] = []
    target_contexts: list[str] = []
    reference_times: list[datetime] = []

    for file_path in json_files:
        data = json.loads(file_path.read_text(encoding="utf-8"))
        fetched_dt = parse_iso_datetime(data.get("fetched_at"))
        if fetched_dt is not None:
            reference_times.append(fetched_dt)

        if "comments" in data or file_path.name.startswith("youtube_"):
            if platform_filter and platform_filter != "youtube":
                continue
            video_id = str(data.get("video_id") or file_path.stem.removeprefix("youtube_"))
            target_context = f"video:{video_id}"
            target_contexts.append(target_context)

            channels: Mapping[str, Mapping[str, Any]] = data.get("channels") or {}
            for raw_comment in data.get("comments") or []:
                cid = raw_comment.get("author_channel_id")
                comment_id = raw_comment.get("comment_id")
                if not cid or not comment_id:
                    continue

                account_id = f"youtube:{cid}"
                ch = channels.get(cid) or {}
                handle = raw_comment.get("author_display_name") or ch.get("customUrl") or ch.get("title")
                if account_id not in accounts:
                    accounts[account_id] = {
                        "account_id": account_id,
                        "platform": "youtube",
                        "platform_account_id": str(cid),
                        "handle": handle,
                        "display_name": ch.get("title") or handle,
                        "account_created_at": ch.get("publishedAt"),
                        "account_age_days": None,
                        "followers_count": ch.get("subscriberCount"),
                        "following_count": None,
                        "media_count": ch.get("videoCount"),
                        "hidden_subscribers": bool(ch.get("hiddenSubscriberCount", False)),
                        "is_default_avatar": False,
                        "bot_score": 0.0,
                        "bot_type": "Unauffällig",
                        "indicators": {},
                        "profile_metadata": {
                            "country": ch.get("country"),
                            "customUrl": ch.get("customUrl"),
                            "viewCount": ch.get("viewCount"),
                            "description": ch.get("description"),
                        },
                    }

                parent_raw = raw_comment.get("parent_id")
                posts.append(
                    {
                        "post_id": f"youtube:{comment_id}",
                        "platform": "youtube",
                        "platform_post_id": str(comment_id),
                        "account_id": account_id,
                        "target_context": target_context,
                        "parent_post_id": f"youtube:{parent_raw}" if parent_raw else None,
                        "is_reply": bool(raw_comment.get("is_reply", False)),
                        "text": raw_comment.get("text_original") or raw_comment.get("text_display") or "",
                        "lang": None,
                        "hashtags": [],
                        "urls": [],
                        "published_at": raw_comment.get("published_at"),
                        "like_count": int(raw_comment.get("like_count") or 0),
                        "cluster_id": None,
                        "nlp_metrics": {},
                        "behavior_metrics": {},
                    }
                )

        elif "tweets" in data or file_path.name.startswith("x_"):
            if platform_filter and platform_filter != "x":
                continue
            hashtag = str(data.get("hashtag") or file_path.stem.removeprefix("x_"))
            target_context = f"hashtag:{hashtag}"
            target_contexts.append(target_context)

            users: Mapping[str, Mapping[str, Any]] = data.get("users") or {}
            for raw_tweet in data.get("tweets") or []:
                uid = raw_tweet.get("author_id")
                tweet_id = raw_tweet.get("tweet_id")
                if not uid or not tweet_id:
                    continue

                account_id = f"x:{uid}"
                user = users.get(str(uid)) or {}
                username = user.get("username") or str(uid)
                handle = username if str(username).startswith("@") else f"@{username}"

                if account_id not in accounts:
                    accounts[account_id] = {
                        "account_id": account_id,
                        "platform": "x",
                        "platform_account_id": str(uid),
                        "handle": handle,
                        "display_name": user.get("name") or handle,
                        "account_created_at": user.get("created_at"),
                        "account_age_days": None,
                        "followers_count": user.get("followers_count"),
                        "following_count": user.get("following_count"),
                        "media_count": user.get("tweet_count"),
                        "hidden_subscribers": False,
                        "is_default_avatar": bool(user.get("is_default_avatar", False)),
                        "bot_score": 0.0,
                        "bot_type": "Unauffällig",
                        "indicators": {},
                        "profile_metadata": {
                            "description": user.get("description"),
                            "profile_image_url": user.get("profile_image_url"),
                            "verified": bool(user.get("verified", False)),
                            "source": data.get("source"),
                        },
                    }

                refs = raw_tweet.get("referenced_tweets") or []
                is_reply = any(r.get("type") == "replied_to" for r in refs)
                parent_ref = next((r.get("id") for r in refs if r.get("id")), None)
                metrics = raw_tweet.get("public_metrics") or {}

                posts.append(
                    {
                        "post_id": f"x:{tweet_id}",
                        "platform": "x",
                        "platform_post_id": str(tweet_id),
                        "account_id": account_id,
                        "target_context": target_context,
                        "parent_post_id": f"x:{parent_ref}" if parent_ref else None,
                        "is_reply": is_reply,
                        "text": raw_tweet.get("text") or "",
                        "lang": raw_tweet.get("lang"),
                        "hashtags": list(raw_tweet.get("hashtags") or []),
                        "urls": list(raw_tweet.get("urls") or []),
                        "published_at": raw_tweet.get("created_at"),
                        "like_count": int(metrics.get("like_count") or 0),
                        "cluster_id": None,
                        "nlp_metrics": {},
                        "behavior_metrics": {},
                    }
                )

    ref_time = max(reference_times) if reference_times else datetime.now(timezone.utc)
    return accounts, posts, list(dict.fromkeys(target_contexts)), ref_time


def _score_style(score: float) -> str:
    """Return Rich color style based on bot_score severity."""
    if score >= 70.0:
        return "bold red"
    if score >= 45.0:
        return "bold yellow"
    return "bold green"


def _render_analysis_report(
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
    high_risk = [a for a in all_accounts if float(a["bot_score"]) >= 70.0]
    clusters = {p["cluster_id"] for p in posts if p.get("cluster_id")}

    # 1. Pipeline & Neon Persistence Overview
    overview = Table(title="Analyse- & Neon-Persistenz-Übersicht", header_style="bold cyan")
    overview.add_column("Metrik", style="bold")
    overview.add_column("Wert", justify="right")
    overview.add_row("Verarbeitete Dateien", ", ".join(p.name for p in json_files))
    overview.add_row("Analysierte Accounts", str(len(accounts)))
    overview.add_row("Analysierte Posts", str(len(posts)))
    overview.add_row("Erkannte Text-Cluster (DBSCAN)", str(len(clusters)))
    overview.add_row("Hochverdächtige Accounts (Score >= 70)", str(len(high_risk)))
    overview.add_row("Erkannte Kampagnen (NetworkX)", str(len(campaigns)))
    overview.add_row(
        "Neon-DB Tabellenstände (accounts / posts / campaigns)",
        f"{db_counts.get('accounts', 0)} / {db_counts.get('posts', 0)} / {db_counts.get('campaigns', 0)}",
    )
    console.print(overview)

    # 2. Top Suspects Table
    top_table = Table(title="Top-Verdächtige Accounts (nach Bot-Score)", header_style="bold red")
    top_table.add_column("#", justify="right", style="bold")
    top_table.add_column("Plattform")
    top_table.add_column("Handle", style="bold")
    top_table.add_column("Score", justify="right")
    top_table.add_column("Bot-Typ")
    top_table.add_column("Starke Signale", justify="right")
    top_table.add_column("Haupt-Indikatoren")

    for rank, acc in enumerate(all_accounts[:12], start=1):
        score = float(acc["bot_score"])
        ind = acc.get("indicators") or {}
        strong_cnt = ind.get("strong_signal_count", 0)
        reasons = ind.get("reasons") or []
        reason_preview = "; ".join(reasons[:2])
        if len(reason_preview) > 110:
            reason_preview = reason_preview[:107] + "..."

        top_table.add_row(
            str(rank),
            str(acc["platform"]),
            escape(str(acc.get("handle") or acc["account_id"])),
            f"[{_score_style(score)}]{score:.1f}[/{_score_style(score)}]",
            escape(str(acc.get("bot_type") or "Unauffällig")),
            str(strong_cnt),
            escape(reason_preview),
        )
    console.print(top_table)

    # 3. False-Positive Checks Table
    priority_handles = {"@netzpolitik_kritik", "@zuerst_kaffee", "@meme_archiv_de", "@f_richter_law"}
    fp_candidates: list[Mapping[str, Any]] = []
    seen_ids: set[str] = set()

    for acc in all_accounts:
        handle = str(acc.get("handle") or "")
        if handle in priority_handles and acc["account_id"] not in seen_ids:
            fp_candidates.append(acc)
            seen_ids.add(str(acc["account_id"]))

    # Also include older YouTube 0-video channels or accounts where FP cap / organic dampening fired
    for acc in all_accounts:
        if len(fp_candidates) >= 8:
            break
        aid = str(acc["account_id"])
        if aid in seen_ids or float(acc["bot_score"]) >= 45.0:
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

    fp_table = Table(title="False-Positive-Checks (Ironie, Gegenrede, 0-Video-Zuschauer)", header_style="bold green")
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
        reasons = "; ".join((ind.get("reasons") or [])[:2])
        if len(reasons) > 105:
            reasons = reasons[:102] + "..."
        fp_table.add_row(
            str(acc["platform"]),
            escape(str(acc.get("handle") or acc["account_id"])),
            age_str,
            f"[{_score_style(score)}]{score:.1f}[/{_score_style(score)}]",
            escape(str(acc.get("bot_type") or "Unauffällig")),
            escape(reasons),
        )
    console.print(fp_table)

    # 4. Detected Campaigns (NetworkX)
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
    camp_table.add_column("Patient Zero")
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


def run_analyze(
    input_path: Path,
    platform_filter: Optional[str] = None,
) -> None:
    """Run NLP, behavioral analysis, bot scoring, NetworkX profiling, and Neon persistence."""
    console = Console(width=130)
    json_files = _discover_json_files(input_path)
    if not json_files:
        raise FileNotFoundError(f"No JSON files found under: {input_path}")

    console.print(f"[bold cyan]1/5[/bold cyan] Lade Rohdaten aus {len(json_files)} Datei(en)...")
    accounts, posts, target_contexts, ref_time = _load_and_normalize_exports(
        json_files,
        platform_filter=platform_filter,
    )
    if not posts:
        console.print("[yellow]Keine Posts zum Analysieren gefunden.[/yellow]")
        return

    console.print(
        "[bold cyan]2/5[/bold cyan] Berechne lokale NLP-Embeddings (paraphrase-multilingual-MiniLM-L12-v2) & DBSCAN-Cluster..."
    )
    nlp_extractor = NLPFeatureExtractor()
    nlp_by_post = nlp_extractor.analyze_posts(posts)
    for post in posts:
        pid = str(post["post_id"])
        metrics = nlp_by_post.get(pid) or {}
        post["cluster_id"] = metrics.get("cluster_id")
        post["nlp_metrics"] = metrics

    console.print("[bold cyan]3/5[/bold cyan] Berechne Verhaltens- & Zeit-Burst-Features...")
    behavior_extractor = BehaviorFeatureExtractor()
    account_behavior, post_behavior = behavior_extractor.analyze_dataset(
        accounts=accounts,
        posts=posts,
        nlp_by_post=nlp_by_post,
        reference_time=ref_time,
    )
    for post in posts:
        pid = str(post["post_id"])
        post["behavior_metrics"] = post_behavior.get(pid) or {}

    console.print("[bold cyan]4/5[/bold cyan] Berechne Bot-Scores (inkl. False-Positive-Schutz) & NetworkX-Kampagnen...")
    posts_by_account: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for post in posts:
        posts_by_account[str(post["account_id"])].append(post)

    scorer = BotScorer()
    for aid, acc in accounts.items():
        acc_beh = account_behavior.get(aid) or {}
        acc["account_age_days"] = acc_beh.get("account_age_days")
        acc_posts_nlp = [p["nlp_metrics"] for p in posts_by_account.get(aid, [])]
        scored = scorer.score_account(
            platform=str(acc["platform"]),
            account_behavior=acc_beh,
            account_posts_nlp=acc_posts_nlp,
        )
        acc["bot_score"] = scored["bot_score"]
        acc["bot_type"] = scored["bot_type"]
        acc["indicators"] = scored["indicators"]

    profiler = NetworkProfiler()
    campaigns = profiler.detect_campaigns(accounts=accounts, posts=posts)

    console.print("[bold cyan]5/5[/bold cyan] Speichere Ergebnisse per Batch-Upsert in Neon PostgreSQL...")
    with DatabaseClient() as db:
        db.upsert_accounts(list(accounts.values()))
        db.upsert_posts(posts)
        db.replace_campaigns(campaigns, target_contexts=target_contexts)
        db_counts = db.get_table_counts()

    console.print()
    _render_analysis_report(
        console=console,
        json_files=json_files,
        accounts=accounts,
        posts=posts,
        campaigns=campaigns,
        db_counts=db_counts,
    )


def run_collect(platform: str, target: str) -> None:
    """Trigger raw data collection for the specified platform and target."""
    if platform == "youtube":
        run_fetch_youtube(video_id=target)
    elif platform == "x":
        run_fetch_x(hashtag=target)
    else:
        raise ValueError(f"Unsupported platform: {platform}")


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="botdetec",
        description="Bot detection pipeline for YouTube and X.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    fetch_yt_parser = subparsers.add_parser(
        "fetch-youtube",
        help="Fetch YouTube comments & channel metadata and inspect the exported JSON.",
    )
    fetch_yt_parser.add_argument(
        "--video-id",
        required=True,
        help="Target YouTube video ID (e.g. dQw4w9WgXcQ).",
    )
    fetch_yt_parser.add_argument(
        "--max",
        dest="max_comments",
        type=int,
        default=100,
        help="Maximum number of comments (top-level + replies) to fetch (default: 100).",
    )

    fetch_x_parser = subparsers.add_parser(
        "fetch-x",
        help="Fetch X hashtag tweets & user metadata (or sample fallback) and inspect the JSON.",
    )
    fetch_x_parser.add_argument(
        "--hashtag",
        required=True,
        help="Target X hashtag (with or without leading '#').",
    )
    fetch_x_parser.add_argument(
        "--max",
        dest="max_tweets",
        type=int,
        default=100,
        help="Maximum number of tweets to fetch (default: 100).",
    )

    collect_parser = subparsers.add_parser(
        "collect",
        help="Collect raw data from YouTube or X.",
    )
    collect_parser.add_argument(
        "--platform",
        choices=("youtube", "x"),
        required=True,
        help="Target platform to collect data from.",
    )
    collect_parser.add_argument(
        "--target",
        required=True,
        help="YouTube video ID or X hashtag to collect.",
    )

    analyze_parser = subparsers.add_parser(
        "analyze",
        help="Analyze raw YouTube/X JSON exports, persist to Neon, and print a Rich report.",
    )
    analyze_parser.add_argument(
        "--input",
        dest="input_path",
        type=Path,
        default=Path("data/raw"),
        help="Path to raw JSON file or directory (default: data/raw).",
    )
    analyze_parser.add_argument(
        "--platform",
        choices=("youtube", "x"),
        default=None,
        help="Optional filter to analyze only one platform.",
    )

    return parser


def main(argv: Optional[Sequence[str]] = None) -> None:
    """Parse CLI arguments and dispatch to the selected pipeline stage."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "fetch-youtube":
        run_fetch_youtube(video_id=args.video_id, max_comments=args.max_comments)
    elif args.command == "fetch-x":
        run_fetch_x(hashtag=args.hashtag, max_tweets=args.max_tweets)
    elif args.command == "collect":
        run_collect(platform=args.platform, target=args.target)
    elif args.command == "analyze":
        run_analyze(input_path=args.input_path, platform_filter=args.platform)


if __name__ == "__main__":
    main()
