"""Central CLI entry point for the botdetec pipeline (YouTube, X, Reddit & Watchlist)."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from rich.markup import escape
from rich.table import Table

from collectors.youtube_source import parse_youtube_target
from core.console import make_safe_console as _make_safe_console
from core.env import RAW_DATA_DIR
from core.text import (
    clean_hashtag as _clean_hashtag,
)
from core.text import (
    redact_api_key as _redact_secrets,
)
from core.text import (
    safe_filename_tag as _safe_filename_tag,
)
from database import DatabaseClient
from pipeline.normalizer import (
    discover_json_files as _discover_json_files,
)
from pipeline.normalizer import (
    load_and_normalize_exports as _load_and_normalize_exports,
)
from pipeline.runner import (
    build_nlp_summary_by_account as _build_nlp_summary_by_account,
)
from pipeline.runner import (
    render_analysis_report as _render_analysis_report,
)
from pipeline.runner import (
    run_analyze,
    run_analyze_files,
    run_content_insights,
    run_recalibrate,
)
from scripts.inspect_data import inspect_raw_file

__all__ = [
    "_build_nlp_summary_by_account",
    "_discover_json_files",
    "_load_and_normalize_exports",
    "_render_analysis_report",
    "build_parser",
    "main",
    "run_analyze",
    "run_analyze_files",
    "run_clear_db",
    "run_collect",
    "run_content_insights",
    "run_fetch_reddit",
    "run_fetch_x",
    "run_fetch_youtube",
    "run_fetch_youtube_channel",
    "run_recalibrate",
    "run_scan_watchlist",
    "run_x_login",
]

_PLATFORMS = ("youtube", "x", "reddit")


def run_fetch_youtube(video_id: str, max_comments: int = 100) -> None:
    """Fetch YouTube comments and channel metadata for a video, save to JSON, and inspect."""
    from collectors.youtube_collector import fetch_youtube_data

    kind, resolved_id = parse_youtube_target(video_id)
    if kind != "video_id":
        raise ValueError(
            f"Expected a YouTube video ID or video URL for --video-id, got '{video_id}' ({kind}). "
            "Use --channel for channel handles, URLs, or UC... IDs."
        )
    fetch_youtube_data(video_id=resolved_id, max_comments=max_comments)
    output_path = RAW_DATA_DIR / f"youtube_{resolved_id}.json"
    inspect_raw_file(output_path)


def run_fetch_youtube_channel(
    channel_target: str,
    max_videos: int = 5,
    max_comments_per_video: int = 100,
    exclude_shorts: bool = False,
) -> dict[str, Any]:
    """Resolve latest videos for a YouTube channel, fetch comments, and analyze into Neon."""
    from collectors.youtube_collector import fetch_youtube_channel_comments

    console = _make_safe_console(width=120)
    shorts_note = ", ohne Shorts (>3 Min.)" if exclude_shorts else ""
    console.print(
        f"[bold cyan]YouTube-Kanal-Scan:[/bold cyan] Ziel='{escape(channel_target)}' "
        f"(max. {max_videos} Videos, max. {max_comments_per_video} Kommentare/Video{shorts_note})..."
    )
    summary = fetch_youtube_channel_comments(
        channel_target=channel_target,
        max_videos=max_videos,
        max_comments_per_video=max_comments_per_video,
        run_analysis=True,
        exclude_shorts=exclude_shorts,
    )
    console.print(
        f"[bold green]Fertig:[/bold green] {len(summary['fetched_files'])} Video(s) abgerufen & "
        f"analysiert ({summary['total_comments']} Kommentare gesamt, "
        f"{len(summary['skipped_videos'])} übersprungen)."
    )
    return summary


def run_fetch_x(
    hashtag: str,
    max_tweets: int = 100,
    source: str | None = None,
    headless: bool = True,
) -> None:
    """Fetch X hashtag tweets and user metadata, save to JSON, and inspect the output."""
    from collectors.x_collector import fetch_x_hashtag_data

    clean_tag = _clean_hashtag(hashtag)
    fetch_x_hashtag_data(
        hashtag=clean_tag,
        max_tweets=max_tweets,
        source=source,
        headless=headless,
    )
    output_path = RAW_DATA_DIR / f"x_{_safe_filename_tag(clean_tag)}.json"
    inspect_raw_file(output_path)


def run_x_login(session_file: str | None = None) -> None:
    """Open a visible browser for a one-time manual X login and store the session file."""
    from collectors.x_scraper import create_x_session

    console = _make_safe_console(width=120)
    path = create_x_session(session_file)
    console.print(
        f"[bold green]X-Session gespeichert:[/bold green] {escape(str(path))}\n"
        "Die Datei enthält Login-Cookies – niemals teilen oder committen (ist in .gitignore)."
    )


def run_fetch_reddit(
    target: str,
    max_comments: int = 100,
    max_posts: int = 3,
    sort: str = "hot",
    source: str | None = None,
    force_sample: bool = False,
) -> Path:
    """Fetch Reddit subreddit or thread comments & user metadata, save to JSON, and inspect."""
    from collectors.reddit_collector import fetch_reddit_data

    _payload, output_path = fetch_reddit_data(
        target=target,
        max_comments=max_comments,
        max_posts=max_posts,
        sort=sort,
        source=source,
        force_sample=force_sample,
    )
    inspect_raw_file(output_path)
    return output_path


def _count_and_track_new_ids(
    items: Sequence[Mapping[str, Any]],
    id_key: str,
    known_post_ids: set[str] | None,
) -> int:
    """Count unseen item IDs and register them into ``known_post_ids`` when provided."""
    known = known_post_ids if known_post_ids is not None else set()
    new_ids = [str(row.get(id_key) or "") for row in items if row.get(id_key)]
    new_count = sum(1 for item_id in new_ids if item_id not in known)
    if known_post_ids is not None:
        known_post_ids.update(new_ids)
    return new_count


def _analyze_with_scan_context(
    raw_files: list[Path],
    scan_context: Mapping[str, Any] | None,
) -> None:
    """Invoke ``run_analyze_files`` reusing preloaded DB state when available."""
    if not raw_files:
        return
    if not scan_context:
        run_analyze_files(raw_files)
        return
    run_analyze_files(
        raw_files,
        db=scan_context.get("db"),
        historical_activity=scan_context.get("historical_activity"),
        human_labels=scan_context.get("human_labels"),
        existing_accounts_map=scan_context.get("existing_accounts_map"),
    )


def _scan_youtube_watchlist_item(
    target: str,
    config: Mapping[str, Any],
    max_items: int,
    min_new_posts: int,
    known_post_ids: set[str] | None,
    scan_context: Mapping[str, Any] | None = None,
) -> str:
    from collectors.youtube_collector import fetch_youtube_channel_comments

    summary = fetch_youtube_channel_comments(
        channel_target=target,
        max_videos=int(config.get("max_videos", 3)),
        max_comments_per_video=max_items,
        run_analysis=scan_context is None,
        exclude_shorts=bool(config.get("exclude_shorts", False)),
        min_new_comments=min_new_posts,
        known_comment_ids=known_post_ids,
    )
    if scan_context is not None and summary.get("fetched_files"):
        _analyze_with_scan_context([Path(p) for p in summary["fetched_files"]], scan_context)
    if known_post_ids is not None:
        known_post_ids.update(summary.get("new_comment_ids") or ())
    return (
        f"{len(summary['fetched_files'])} Video(s), "
        f"{summary['total_comments']} Kommentare ({summary.get('new_comments', 0)} neu)"
    )


def _scan_x_watchlist_item(
    target: str,
    _config: Mapping[str, Any],
    max_items: int,
    _min_new_posts: int,
    known_post_ids: set[str] | None,
    scan_context: Mapping[str, Any] | None = None,
) -> str:
    from collectors.x_collector import fetch_x_hashtag_data

    clean_tag = _clean_hashtag(target)
    payload = fetch_x_hashtag_data(hashtag=clean_tag, max_tweets=max_items)
    raw_file = RAW_DATA_DIR / f"x_{_safe_filename_tag(clean_tag)}.json"
    _analyze_with_scan_context([raw_file], scan_context)
    tweets = payload.get("tweets", [])
    new_count = _count_and_track_new_ids(tweets, "tweet_id", known_post_ids)
    return f"{len(tweets)} Tweets ({new_count} neu, {payload.get('source')})"


def _scan_reddit_watchlist_item(
    target: str,
    config: Mapping[str, Any],
    max_items: int,
    min_new_posts: int,
    known_post_ids: set[str] | None,
    scan_context: Mapping[str, Any] | None = None,
) -> str:
    from collectors.reddit_collector import fetch_reddit_data

    payload, raw_file = fetch_reddit_data(
        target=target,
        max_comments=max_items,
        max_posts=int(config.get("max_posts", 3)),
        known_comment_ids=known_post_ids,
        min_new_comments=min_new_posts,
    )
    _analyze_with_scan_context([raw_file], scan_context)
    comments = payload.get("comments", [])
    new_count = _count_and_track_new_ids(comments, "comment_id", known_post_ids)
    return f"{len(comments)} Kommentare ({new_count} neu, {payload.get('source')})"


_WATCHLIST_SCANNERS: dict[
    str,
    Callable[[str, Mapping[str, Any], int, int, set[str] | None, Mapping[str, Any] | None], str],
] = {
    "youtube": _scan_youtube_watchlist_item,
    "x": _scan_x_watchlist_item,
    "reddit": _scan_reddit_watchlist_item,
}


def _scan_single_watchlist_item(
    item: Mapping[str, Any],
    known_post_ids: set[str] | None = None,
    scan_context: Mapping[str, Any] | None = None,
) -> str:
    """Fetch and analyze one watchlist target; return a compact Rich status detail string."""
    platform = str(item["platform"])
    scanner = _WATCHLIST_SCANNERS.get(platform)
    if scanner is None:
        raise ValueError(f"Unsupported platform: {platform}")
    target = str(item["target_value"])
    config = item.get("config") or {}
    max_items = int(config.get("max_items", 100))
    min_new_posts = int(config.get("min_new_posts", max(50, max_items // 2)))
    return scanner(target, config, max_items, min_new_posts, known_post_ids, scan_context)


def _is_watchlist_item_due(item: Mapping[str, Any], slack_minutes: int = 45) -> bool:
    """Return True if ``last_scanned_at + config.interval_hours`` has passed (with slack for cron jitter)."""
    from datetime import datetime, timedelta, timezone

    last = item.get("last_scanned_at")
    if last is None:
        return True
    config = item.get("config") or {}
    interval = float(config.get("interval_hours", 24))
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    due_at = last + timedelta(hours=interval) - timedelta(minutes=slack_minutes)
    return datetime.now(timezone.utc) >= due_at


def _deduplicate_watchlist_batch(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalize target_values and drop canonical duplicates within a scan batch."""
    seen: set[tuple[str, str]] = set()
    deduped: list[dict[str, Any]] = []
    for item in items:
        platform = str(item["platform"])
        raw_target = str(item["target_value"])
        canonical = DatabaseClient._canonicalize_watchlist_target(platform, raw_target)
        key = (platform, canonical.lower())
        if key in seen:
            continue
        seen.add(key)
        normalized_item = dict(item)
        normalized_item["target_value"] = canonical
        deduped.append(normalized_item)
    return deduped


def _build_watchlist_scan_context(db: DatabaseClient) -> dict[str, Any]:
    """Preload historical activity & labels once per scan run to avoid repeated full-table reads."""
    historical_activity = (
        db.list_post_activity_summary() if hasattr(db, "list_post_activity_summary") else None
    )
    human_labels = db.list_account_labels() if hasattr(db, "list_account_labels") else {}
    existing_accounts_map = (
        {str(a["account_id"]): a for a in db.list_accounts()}
        if human_labels and hasattr(db, "list_accounts")
        else {}
    )
    return {
        "db": db,
        "historical_activity": historical_activity,
        "human_labels": human_labels,
        "existing_accounts_map": existing_accounts_map,
    }


def run_scan_watchlist(
    platform_filter: str | None = None,
    exclude_platforms: list[str] | None = None,
    due_only: bool = False,
) -> dict[str, int]:
    """Scan active targets in the watchlist table and update last_scanned_at.

    Re-scanning is incremental by design: posts are upserted by ``post_id``, and each
    target pulls from a candidate buffer until ``config.min_new_posts`` unseen comments
    are collected (when available). With ``due_only`` only targets whose
    ``config.interval_hours`` has elapsed are scanned.
    """
    console = _make_safe_console(width=120)
    excluded = set(exclude_platforms or [])
    with DatabaseClient() as db:
        if hasattr(db, "deduplicate_watchlist_items"):
            dedup_stats = db.deduplicate_watchlist_items()
            if dedup_stats.get("deleted") or dedup_stats.get("normalized"):
                console.print(
                    f"[dim]Watchlist bereinigt: {dedup_stats['normalized']} normalisiert, "
                    f"{dedup_stats['deleted']} Duplikat(e) entfernt.[/dim]"
                )
        items = db.list_watchlist_items(platform=platform_filter, active_only=True)
        items = [it for it in items if str(it["platform"]) not in excluded]
        items = _deduplicate_watchlist_batch(items)
        if due_only:
            items = [it for it in items if _is_watchlist_item_due(it)]
            items.sort(key=lambda it: int((it.get("config") or {}).get("tier", 2)))
        if not items:
            console.print("[yellow]Keine (fälligen) aktiven Watchlist-Einträge gefunden.[/yellow]")
            return {"total": 0, "succeeded": 0, "failed": 0}

        # Preload known platform_post_ids and historical activity once per run (saves DB egress)
        known_ids_by_platform: dict[str, set[str]] = {}
        if hasattr(db, "get_existing_platform_post_ids"):
            for plat in {str(it["platform"]) for it in items}:
                known_ids_by_platform[plat] = db.get_existing_platform_post_ids(plat)
        scan_context = _build_watchlist_scan_context(db)

        console.print(f"[bold cyan]Starte Watchlist-Scan für {len(items)} aktive(s) Ziel(e)...[/bold cyan]")
        results_table = Table(title="Watchlist-Scan-Ergebnis", header_style="bold cyan")
        results_table.add_column("ID", justify="right")
        results_table.add_column("Plattform")
        results_table.add_column("Ziel")
        results_table.add_column("Status")
        results_table.add_column("Details")

        succeeded = 0
        failed = 0
        for item in items:
            item_id = int(item["id"])
            platform = str(item["platform"])
            target = str(item["target_value"])
            try:
                detail = _scan_single_watchlist_item(
                    item,
                    known_post_ids=known_ids_by_platform.get(platform),
                    scan_context=scan_context,
                )
                db.update_watchlist_last_scanned(item_id)
                succeeded += 1
                results_table.add_row(
                    str(item_id),
                    platform,
                    escape(target),
                    "[bold green]OK[/bold green]",
                    escape(detail),
                )
            except Exception as exc:
                failed += 1
                results_table.add_row(
                    str(item_id),
                    platform,
                    escape(target),
                    "[bold red]FEHLER[/bold red]",
                    escape(_redact_secrets(str(exc))),
                )

    console.print(results_table)
    return {"total": len(items), "succeeded": succeeded, "failed": failed}


def run_clear_db(
    confirmed: bool,
    include_watchlist: bool = False,
    keep_raw_files: bool = False,
    target_context: str | None = None,
) -> None:
    """Clear analysis data (or a single target context) from Neon and data/raw/."""
    console = _make_safe_console(width=120)
    if not confirmed:
        console.print(
            "[bold red]Abbruch:[/bold red] Bitte bestätige das Löschen explizit mit `--yes`.\n"
            "Beispiele:\n"
            "  python3 main.py clear-db --yes\n"
            "  python3 main.py clear-db --yes --include-watchlist\n"
            "  python3 main.py clear-db --yes --target video:dQw4w9WgXcQ"
        )
        raise SystemExit(1)

    with DatabaseClient() as db:
        if target_context:
            deleted = db.delete_target_data(
                target_context=target_context,
                clear_raw_file=not keep_raw_files,
            )
            console.print(
                f"[bold green]Ziel '{escape(target_context)}' gelöscht:[/bold green] "
                f"posts={deleted['posts']}, campaigns={deleted['campaigns']}, "
                f"verwaiste accounts={deleted['accounts']}, raw_files={deleted['raw_files']}."
            )
        else:
            deleted = db.clear_analysis_data(
                keep_watchlist=not include_watchlist,
                clear_raw_files=not keep_raw_files,
            )
            console.print(
                f"[bold green]Neon-Datenbank bereinigt:[/bold green] "
                f"posts={deleted['posts']}, campaigns={deleted['campaigns']}, "
                f"accounts={deleted['accounts']}, watchlist={deleted['watchlist']}, "
                f"raw_files={deleted['raw_files']}."
            )


def run_purge(days: int = 30, dry_run: bool = False) -> None:
    """Purge posts, stale campaigns, and orphaned accounts older than ``days`` from Neon."""
    console = _make_safe_console(width=120)
    with DatabaseClient() as db:
        stats = db.purge_expired_data(retention_days=days, dry_run=dry_run)

    mode_label = "[bold yellow]DRY-RUN (nichts gelöscht)[/bold yellow]" if dry_run else "[bold green]TTL-Bereinigung abgeschlossen[/bold green]"
    console.print(
        f"{mode_label} (Frist: > {stats['retention_days']} Tage): "
        f"posts={stats['posts']}, campaigns={stats['campaigns']}, "
        f"verwaiste accounts={stats['accounts']}."
    )


def run_collect(platform: str, target: str) -> None:
    """Trigger raw data collection for the specified platform and target."""
    if platform == "youtube":
        kind, _ = parse_youtube_target(target)
        if kind == "video_id":
            run_fetch_youtube(video_id=target)
        else:
            run_fetch_youtube_channel(channel_target=target)
    elif platform == "x":
        run_fetch_x(hashtag=target)
    elif platform == "reddit":
        run_fetch_reddit(target=target)
    else:
        raise ValueError(f"Unsupported platform: {platform}")


def _add_fetch_youtube_parser(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    fetch_yt_parser = subparsers.add_parser(
        "fetch-youtube",
        help="Fetch YouTube comments by --video-id or resolve & analyze latest videos by --channel.",
    )
    yt_target_group = fetch_yt_parser.add_mutually_exclusive_group(required=True)
    yt_target_group.add_argument(
        "--video-id",
        help="Single YouTube video ID or video URL (e.g. dQw4w9WgXcQ).",
    )
    yt_target_group.add_argument(
        "--channel",
        help="YouTube channel handle (@name), channel URL, or UC... channel ID.",
    )
    fetch_yt_parser.add_argument(
        "--videos",
        dest="max_videos",
        type=int,
        default=5,
        help="Number of latest channel videos to scan when using --channel (default: 5).",
    )
    fetch_yt_parser.add_argument(
        "--max",
        dest="max_comments",
        type=int,
        default=100,
        help="Maximum number of comments per video to fetch (default: 100).",
    )
    fetch_yt_parser.add_argument(
        "--exclude-shorts",
        action="store_true",
        help="Filter out YouTube Shorts (videos <= 3 minutes) when scanning a --channel.",
    )


def _add_fetch_x_parser(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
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
    fetch_x_parser.add_argument(
        "--source",
        choices=("auto", "api", "playwright", "sample"),
        default=None,
        help=(
            "X data source (default: X_DATA_SOURCE from .env or 'auto'). "
            "auto = X_BEARER_TOKEN -> Playwright session -> sample fallback."
        ),
    )
    fetch_x_parser.add_argument(
        "--headed",
        action="store_true",
        help="Show the Chromium window while collecting (Playwright source only).",
    )

    x_login_parser = subparsers.add_parser(
        "x-login",
        help="One-time manual X login in a visible browser; stores the session for the Playwright source.",
        description=(
            "Opens Chromium at x.com/i/flow/login. Log in manually with your own account, "
            "then press Enter in the terminal to save the session (storage_state)."
        ),
    )
    x_login_parser.add_argument(
        "--session-file",
        default=None,
        help="Target session file (default: X_SESSION_FILE from .env or data/x_session.json).",
    )


def _add_fetch_reddit_parser(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    fetch_reddit_parser = subparsers.add_parser(
        "fetch-reddit",
        help="Fetch Reddit subreddit or thread comments & user metadata (or sample fallback).",
    )
    reddit_target_group = fetch_reddit_parser.add_mutually_exclusive_group(required=True)
    reddit_target_group.add_argument(
        "--subreddit",
        help="Target subreddit name (e.g. r/de or de).",
    )
    reddit_target_group.add_argument(
        "--post",
        dest="post_target",
        help="Single Reddit thread URL or post ID.",
    )
    fetch_reddit_parser.add_argument(
        "--posts",
        dest="max_posts",
        type=int,
        default=3,
        help="Number of hot/new threads to scan in a subreddit (default: 3).",
    )
    fetch_reddit_parser.add_argument(
        "--max",
        dest="max_comments",
        type=int,
        default=100,
        help="Maximum number of comments to fetch (default: 100).",
    )
    fetch_reddit_parser.add_argument(
        "--sort",
        choices=("hot", "new"),
        default="hot",
        help="Subreddit listing sort order (default: hot).",
    )
    fetch_reddit_parser.add_argument(
        "--source",
        choices=("auto", "api", "arctic_shift", "sample"),
        default=None,
        help=(
            "Reddit data source (default: REDDIT_DATA_SOURCE or 'auto'). "
            "auto = Reddit OAuth2 API -> Arctic Shift Live-API (no API key needed)."
        ),
    )
    fetch_reddit_parser.add_argument(
        "--sample",
        action="store_true",
        help="Force realistic sample fallback data without calling live APIs.",
    )


def _add_pipeline_parsers(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    collect_parser = subparsers.add_parser(
        "collect",
        help="Collect raw data from YouTube, X, or Reddit.",
    )
    collect_parser.add_argument(
        "--platform",
        choices=_PLATFORMS,
        required=True,
        help="Target platform to collect data from.",
    )
    collect_parser.add_argument(
        "--target",
        required=True,
        help="YouTube video/channel target, X hashtag, or Reddit subreddit/thread to collect.",
    )

    analyze_parser = subparsers.add_parser(
        "analyze",
        help="Analyze raw YouTube/X/Reddit JSON exports, persist to Neon, and print a Rich report.",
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
        choices=_PLATFORMS,
        default=None,
        help="Optional filter to analyze only one platform.",
    )
    analyze_parser.add_argument(
        "--allow-sample",
        action="store_true",
        help="Explicitly allow importing synthetic sample_fallback exports into PostgreSQL.",
    )

    watchlist_parser = subparsers.add_parser(
        "scan-watchlist",
        help="Automatically scan and analyze all active watchlist targets stored in Neon.",
    )
    watchlist_parser.add_argument(
        "--platform",
        choices=_PLATFORMS,
        default=None,
        help="Optional platform filter (youtube, x, or reddit).",
    )
    watchlist_parser.add_argument(
        "--exclude-platform",
        "--skip-platform",
        dest="exclude_platform",
        choices=_PLATFORMS,
        action="append",
        default=None,
        help="Skip this platform (repeatable), e.g. --skip-platform x for scheduled runs.",
    )
    watchlist_parser.add_argument(
        "--due-only",
        action="store_true",
        help="Only scan targets whose config.interval_hours has elapsed since last_scanned_at.",
    )

    clear_parser = subparsers.add_parser(
        "clear-db",
        help="Clear analysis data (posts, campaigns, accounts) from Neon and data/raw/.",
    )
    clear_parser.add_argument(
        "--yes",
        action="store_true",
        help="Required confirmation flag to execute deletion.",
    )
    clear_parser.add_argument(
        "--include-watchlist",
        action="store_true",
        help="Also delete all entries in the persistent watchlist table.",
    )
    clear_parser.add_argument(
        "--keep-raw-files",
        action="store_true",
        help="Keep local data/raw/*.json files while clearing Neon tables.",
    )
    clear_parser.add_argument(
        "--target",
        dest="target_context",
        default=None,
        help=(
            "Optional single target context to delete "
            "(e.g. video:dQw4w9WgXcQ, hashtag:KI, subreddit:de, reddit_post:abc123, channel:UC...)."
        ),
    )

    recal_parser = subparsers.add_parser(
        "recalibrate",
        help="Recalibrate Neon accounts & campaigns (metadata backfill, entropy, duplicates, co-activity, ML).",
    )
    recal_parser.add_argument(
        "--platform",
        choices=_PLATFORMS,
        default=None,
        help="Optional platform filter for recalibration.",
    )
    recal_parser.add_argument(
        "--with-nlp",
        action="store_true",
        help="Also re-run global MiniLM semantic narrative clustering & keyword extraction across Neon.",
    )

    purge_parser = subparsers.add_parser(
        "purge",
        help="Purge posts, stale campaigns, and orphaned accounts older than --days (TTL data minimization).",
    )
    purge_parser.add_argument(
        "--days",
        type=int,
        default=30,
        help="Retention period in days (default: 30).",
    )
    purge_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report how many rows would be purged without deleting anything.",
    )

    insights_parser = subparsers.add_parser(
        "insights",
        help="Generate hybrid PII-free content, framing & rhetoric briefings (deterministic + optional Gemini Flash).",
    )
    insights_parser.add_argument(
        "--platform",
        choices=_PLATFORMS,
        default=None,
        help="Optional platform filter.",
    )
    insights_parser.add_argument(
        "--no-llm",
        action="store_true",
        help="Force pure deterministic mode even if GEMINI_API_KEY is set.",
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="botdetec",
        description="Bot detection pipeline for YouTube, X, and Reddit.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    _add_fetch_youtube_parser(subparsers)
    _add_fetch_x_parser(subparsers)
    _add_fetch_reddit_parser(subparsers)
    _add_pipeline_parsers(subparsers)
    return parser


def _handle_fetch_youtube(args: argparse.Namespace) -> None:
    if args.channel:
        run_fetch_youtube_channel(
            channel_target=args.channel,
            max_videos=args.max_videos,
            max_comments_per_video=args.max_comments,
            exclude_shorts=args.exclude_shorts,
        )
    else:
        run_fetch_youtube(video_id=args.video_id, max_comments=args.max_comments)


def _handle_fetch_x_or_login(args: argparse.Namespace) -> None:
    from collectors.x_scraper import XScraperError

    try:
        if args.command == "fetch-x":
            run_fetch_x(
                hashtag=args.hashtag,
                max_tweets=args.max_tweets,
                source=args.source,
                headless=not args.headed,
            )
        else:
            run_x_login(session_file=args.session_file)
    except (XScraperError, ValueError) as exc:
        _make_safe_console(width=120).print(f"[bold red]X-Collector-Fehler:[/bold red] {escape(str(exc))}")
        raise SystemExit(1) from exc


def _handle_fetch_reddit(args: argparse.Namespace) -> None:
    from collectors.reddit_collector import ArcticShiftError

    target = args.subreddit or args.post_target
    try:
        run_fetch_reddit(
            target=target,
            max_comments=args.max_comments,
            max_posts=args.max_posts,
            sort=args.sort,
            source=args.source,
            force_sample=args.sample,
        )
    except (ArcticShiftError, ValueError) as exc:
        _make_safe_console(width=120).print(f"[bold red]Reddit-Collector-Fehler:[/bold red] {escape(str(exc))}")
        raise SystemExit(1) from exc


def _handle_scan_watchlist(args: argparse.Namespace) -> None:
    summary = run_scan_watchlist(
        platform_filter=args.platform,
        exclude_platforms=args.exclude_platform,
        due_only=args.due_only,
    )
    if summary["total"] > 0 and summary["succeeded"] == 0 and summary["failed"] > 0:
        print(
            f"Watchlist-Scan fehlgeschlagen: alle {summary['failed']} Ziel(e) sind fehlgeschlagen.",
            file=sys.stderr,
            flush=True,
        )
        raise SystemExit(1)


_COMMAND_HANDLERS: dict[str, Callable[[argparse.Namespace], Any]] = {
    "fetch-youtube": _handle_fetch_youtube,
    "fetch-x": _handle_fetch_x_or_login,
    "x-login": _handle_fetch_x_or_login,
    "fetch-reddit": _handle_fetch_reddit,
    "collect": lambda a: run_collect(platform=a.platform, target=a.target),
    "analyze": lambda a: run_analyze(
        input_path=a.input_path,
        platform_filter=a.platform,
        allow_sample=a.allow_sample,
    ),
    "scan-watchlist": _handle_scan_watchlist,
    "recalibrate": lambda a: run_recalibrate(platform_filter=a.platform, with_nlp=a.with_nlp),
    "insights": lambda a: run_content_insights(
        platform_filter=a.platform,
        use_llm=False if a.no_llm else None,
    ),
    "purge": lambda a: run_purge(days=a.days, dry_run=a.dry_run),
    "clear-db": lambda a: run_clear_db(
        confirmed=a.yes,
        include_watchlist=a.include_watchlist,
        keep_raw_files=a.keep_raw_files,
        target_context=a.target_context,
    ),
}


def main(argv: Sequence[str] | None = None) -> None:
    """Parse CLI arguments and dispatch to the selected pipeline stage."""
    parser = build_parser()
    args = parser.parse_args(argv)
    handler = _COMMAND_HANDLERS.get(args.command)
    if handler is not None:
        handler(args)


if __name__ == "__main__":
    main()
