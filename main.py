"""Central CLI entry point for the botdetec pipeline (YouTube, X & Watchlist)."""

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

from collectors.x_collector import (
    RAW_DATA_DIR as X_RAW_DATA_DIR,
    _clean_hashtag,
    _safe_filename_tag,
    fetch_x_hashtag_data,
)
from collectors.youtube_collector import (
    RAW_DATA_DIR as YT_RAW_DATA_DIR,
    fetch_youtube_channel_comments,
    fetch_youtube_data,
    parse_youtube_target,
)
from database import DatabaseClient
from scripts.inspect_data import _make_safe_console, inspect_raw_file


def run_fetch_youtube(video_id: str, max_comments: int = 100) -> None:
    """Fetch YouTube comments and channel metadata for a video, save to JSON, and inspect."""
    kind, resolved_id = parse_youtube_target(video_id)
    if kind != "video_id":
        raise ValueError(
            f"Expected a YouTube video ID or video URL for --video-id, got '{video_id}' ({kind}). "
            "Use --channel for channel handles, URLs, or UC... IDs."
        )
    fetch_youtube_data(video_id=resolved_id, max_comments=max_comments)
    output_path = YT_RAW_DATA_DIR / f"youtube_{resolved_id}.json"
    inspect_raw_file(output_path)


def run_fetch_youtube_channel(
    channel_target: str,
    max_videos: int = 5,
    max_comments_per_video: int = 100,
    exclude_shorts: bool = False,
) -> dict[str, Any]:
    """Resolve latest videos for a YouTube channel, fetch comments, and analyze into Neon."""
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
    source: Optional[str] = None,
    headless: bool = True,
) -> None:
    """Fetch X hashtag tweets and user metadata, save to JSON, and inspect the output."""
    clean_tag = _clean_hashtag(hashtag)
    fetch_x_hashtag_data(
        hashtag=clean_tag,
        max_tweets=max_tweets,
        source=source,
        headless=headless,
    )
    output_path = X_RAW_DATA_DIR / f"x_{_safe_filename_tag(clean_tag)}.json"
    inspect_raw_file(output_path)


def run_x_login(session_file: Optional[str] = None) -> None:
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
    source: Optional[str] = None,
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


def _discover_json_files(input_path: Path) -> list[Path]:
    """Resolve one or more raw JSON export files from a directory or file path."""
    if not input_path.exists():
        raise FileNotFoundError(f"Input path does not exist: {input_path}")
    if input_path.is_file():
        return [input_path]
    return sorted(p for p in input_path.glob("*.json") if p.is_file())


def _parse_iso_dt(value: Any) -> Optional[datetime]:
    """Parse ISO-8601 string or datetime into UTC datetime."""
    if not value:
        return None
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        text = str(value).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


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
        fetched_dt = _parse_iso_dt(data.get("fetched_at"))
        if fetched_dt is not None:
            reference_times.append(fetched_dt)

        if data.get("platform") == "reddit" or file_path.name.startswith("reddit_"):
            if platform_filter and platform_filter != "reddit":
                continue
            target_kind = str(data.get("target_kind") or "subreddit")
            subreddit_name = str(data.get("subreddit") or data.get("target_value") or "unknown")
            target_val = str(data.get("target_value") or subreddit_name)
            target_context = (
                f"subreddit:{subreddit_name}"
                if target_kind == "subreddit"
                else f"reddit_post:{target_val}"
            )
            target_contexts.append(target_context)

            users: Mapping[str, Mapping[str, Any]] = data.get("users") or {}
            for raw_comment in data.get("comments") or []:
                uid = raw_comment.get("author_id")
                comment_id = raw_comment.get("comment_id")
                if not uid or not comment_id:
                    continue

                account_id = f"reddit:{uid}"
                user = users.get(str(uid)) or {}
                username = str(
                    user.get("username") or raw_comment.get("author_username") or uid
                ).strip().removeprefix("u/").removeprefix("U/")
                handle = f"u/{username}"

                if account_id not in accounts:
                    link_k = user.get("link_karma")
                    comm_k = user.get("comment_karma")
                    total_k = (
                        int(link_k or 0) + int(comm_k or 0)
                        if (link_k is not None or comm_k is not None)
                        else None
                    )
                    accounts[account_id] = {
                        "account_id": account_id,
                        "platform": "reddit",
                        "platform_account_id": str(uid),
                        "handle": handle,
                        "display_name": handle,
                        "account_created_at": user.get("created_at"),
                        "account_age_days": None,
                        "followers_count": total_k,
                        "following_count": None,
                        "media_count": None,
                        "hidden_subscribers": False,
                        "is_default_avatar": bool(user.get("is_default_avatar", False)),
                        "bot_score": 0.0,
                        "bot_type": "Unauffällig",
                        "indicators": {},
                        "profile_metadata": {
                            "link_karma": link_k,
                            "comment_karma": comm_k,
                            "total_karma": total_k,
                            "is_mod": bool(user.get("is_mod", False)),
                            "has_verified_email": bool(user.get("has_verified_email", False)),
                            "description": user.get("description"),
                            "profile_image_url": user.get("profile_image_url"),
                            "source": data.get("source"),
                        },
                    }

                parent_id = raw_comment.get("parent_id")
                permalink = str(raw_comment.get("permalink") or "")
                comment_url = (
                    f"https://www.reddit.com{permalink}"
                    if permalink.startswith("/")
                    else permalink or f"https://www.reddit.com/r/{subreddit_name}"
                )
                posts.append(
                    {
                        "post_id": f"reddit:{comment_id}",
                        "platform": "reddit",
                        "platform_post_id": str(comment_id),
                        "account_id": account_id,
                        "target_context": target_context,
                        "parent_post_id": f"reddit:{parent_id}" if parent_id else None,
                        "is_reply": bool(raw_comment.get("is_reply", False)),
                        "text": raw_comment.get("text") or "",
                        "lang": None,
                        "hashtags": [],
                        "urls": list(raw_comment.get("urls") or []),
                        "published_at": raw_comment.get("created_at"),
                        "like_count": int(raw_comment.get("score") or 0),
                        "cluster_id": None,
                        "nlp_metrics": {},
                        "behavior_metrics": {},
                        "raw_metadata": {
                            "subreddit": f"r/{raw_comment.get('subreddit') or subreddit_name}",
                            "post_id": raw_comment.get("post_id"),
                            "post_title": raw_comment.get("post_title"),
                            "permalink": permalink,
                            "comment_url": comment_url,
                            "source": data.get("source"),
                        },
                    }
                )

        elif "comments" in data or file_path.name.startswith("youtube_"):
            if platform_filter and platform_filter != "youtube":
                continue
            video_id = str(data.get("video_id") or file_path.stem.removeprefix("youtube_"))
            video_meta = data.get("video_metadata") or {}
            target_context = f"video:{video_id}"
            target_contexts.append(target_context)

            channels: Mapping[str, Mapping[str, Any]] = data.get("channels") or {}
            source_ch_id = video_meta.get("channel_id")
            source_ch = channels.get(source_ch_id) or {} if source_ch_id else {}
            source_ch_title = video_meta.get("channel_title") or source_ch.get("title")
            source_ch_handle = video_meta.get("channel_handle") or source_ch.get("customUrl")
            video_title = video_meta.get("video_title") or video_id
            video_url = video_meta.get("video_url") or f"https://www.youtube.com/watch?v={video_id}"

            for raw_comment in data.get("comments") or []:
                cid = raw_comment.get("author_channel_id")
                comment_id = raw_comment.get("comment_id")
                if not cid or not comment_id:
                    continue

                account_id = f"youtube:{cid}"
                ch = channels.get(cid) or {}
                handle = raw_comment.get("author_display_name") or ch.get("customUrl") or ch.get("title")
                if account_id not in accounts:
                    from ui.geo import normalize_country_code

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
                            "country": normalize_country_code(ch.get("country")),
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
                        "raw_metadata": {
                            "video_id": video_id,
                            "video_title": video_title,
                            "video_url": video_url,
                            "comment_url": f"https://www.youtube.com/watch?v={video_id}&lc={comment_id}",
                            "source_channel_id": source_ch_id,
                            "source_channel_title": source_ch_title,
                            "source_channel_handle": source_ch_handle,
                        },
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
                clean_username = str(username).lstrip("@")
                handle = f"@{clean_username}"

                if account_id not in accounts:
                    from ui.geo import normalize_country_code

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
                            "country": normalize_country_code(user.get("country"), user.get("location")),
                            "location": user.get("location"),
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
                        "raw_metadata": {
                            "hashtag": f"#{hashtag}",
                            "source": data.get("source"),
                            "tweet_url": f"https://x.com/{clean_username}/status/{tweet_id}",
                        },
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
        "Neon-DB Tabellenstände (accounts / posts / campaigns / watchlist)",
        f"{db_counts.get('accounts', 0)} / {db_counts.get('posts', 0)} / "
        f"{db_counts.get('campaigns', 0)} / {db_counts.get('watchlist', 0)}",
    )
    console.print(overview)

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

    priority_handles = {
        "@netzpolitik_kritik",
        "@zuerst_kaffee",
        "@meme_archiv_de",
        "@f_richter_law",
    }
    fp_candidates: list[Mapping[str, Any]] = []
    seen_ids: set[str] = set()

    for acc in all_accounts:
        handle = str(acc.get("handle") or "")
        if handle in priority_handles and acc["account_id"] not in seen_ids:
            fp_candidates.append(acc)
            seen_ids.add(str(acc["account_id"]))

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


def _build_nlp_summary_by_account(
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


def run_analyze_files(
    json_files: Sequence[Path],
    platform_filter: Optional[str] = None,
) -> dict[str, Any]:
    """Run NLP (incl. narrative clusters), behavior/entropy/co-activity, ML calibration, NetworkX & Neon upsert."""
    # Lazy import heavy ML modules only when analysis actually runs
    from analyzers import (
        BehaviorFeatureExtractor,
        BotScorer,
        MLBotCalibrator,
        NLPFeatureExtractor,
        NetworkProfiler,
    )

    console = _make_safe_console(width=130)
    if not json_files:
        console.print("[yellow]Keine JSON-Dateien zum Analysieren übergeben.[/yellow]")
        return {"accounts": 0, "posts": 0, "campaigns": 0}

    console.print(f"[bold cyan]1/5[/bold cyan] Lade Rohdaten aus {len(json_files)} Datei(en)...")
    accounts, posts, target_contexts, ref_time = _load_and_normalize_exports(
        json_files,
        platform_filter=platform_filter,
    )
    if not posts:
        console.print("[yellow]Keine Posts zum Analysieren gefunden.[/yellow]")
        return {"accounts": 0, "posts": 0, "campaigns": 0}

    # Fetch longitudinal history & human analyst labels from Neon for cross-target & Active-Learning calibration
    historical_activity: list[dict[str, Any]] = []
    human_labels: dict[str, dict[str, Any]] = {}
    neon_accounts_map: dict[str, dict[str, Any]] = {}
    with DatabaseClient() as db:
        historical_activity = db.list_post_activity_summary(platform=platform_filter)
        human_labels = db.list_account_labels()
        if human_labels:
            neon_accounts_map = {str(a["account_id"]): a for a in db.list_accounts(platform=platform_filter)}

    console.print(
        "[bold cyan]2/5[/bold cyan] Berechne lokale NLP-Embeddings (MiniLM), DBSCAN- & Narrativ-Cluster..."
    )
    nlp_extractor = NLPFeatureExtractor()
    nlp_by_post = nlp_extractor.analyze_posts(posts)
    for post in posts:
        pid = str(post["post_id"])
        metrics = nlp_by_post.get(pid) or {}
        post["cluster_id"] = metrics.get("cluster_id")
        post["nlp_metrics"] = metrics

    console.print("[bold cyan]3/5[/bold cyan] Berechne Verhalten, Entropie/Schlafphasen & Ko-Aktivität...")
    behavior_extractor = BehaviorFeatureExtractor()
    account_behavior, post_behavior = behavior_extractor.analyze_dataset(
        accounts=accounts,
        posts=posts,
        nlp_by_post=nlp_by_post,
        reference_time=ref_time,
        historical_activity=historical_activity,
    )
    for post in posts:
        pid = str(post["post_id"])
        post["behavior_metrics"] = post_behavior.get(pid) or {}

    console.print(
        "[bold cyan]4/5[/bold cyan] Berechne Bot-Scores, IsolationForest-Anomalien, Active-Learning & Kampagnen..."
    )
    posts_by_account: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for post in posts:
        posts_by_account[str(post["account_id"])].append(post)

    nlp_summary_by_acc = _build_nlp_summary_by_account(posts_by_account)
    calibrator = MLBotCalibrator()
    anomalies_by_acc = calibrator.compute_unsupervised_anomalies(
        accounts=accounts,
        behavior_by_account=account_behavior,
        nlp_summary_by_account=nlp_summary_by_acc,
    )

    # Combine current batch with stored Neon accounts so human labels across all scans train the calibrator
    combined_for_al: dict[str, Mapping[str, Any]] = {**neon_accounts_map, **accounts}
    al_result = calibrator.calibrate_with_human_labels(
        accounts=combined_for_al,
        human_labels=human_labels,
        behavior_by_account=account_behavior,
        nlp_summary_by_account=nlp_summary_by_acc,
    )
    al_preds = al_result.get("predictions") or {}

    scorer = BotScorer()
    for aid, acc in accounts.items():
        acc_beh = account_behavior.get(aid) or {}
        acc["account_age_days"] = acc_beh.get("account_age_days")
        acc_posts_nlp = [p["nlp_metrics"] for p in posts_by_account.get(aid, [])]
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

    # Include Neon accounts in cross-target campaign profiling when historical activity links them
    campaign_accounts: dict[str, Mapping[str, Any]] = {**neon_accounts_map, **accounts}
    profiler = NetworkProfiler()
    campaigns = profiler.detect_campaigns(
        accounts=campaign_accounts,
        posts=posts,
        historical_activity=historical_activity,
    )
    affected_platforms = sorted({str(a["platform"]) for a in accounts.values()})
    contexts_to_replace = list(
        dict.fromkeys([*target_contexts, *(f"cross_target:{p}" for p in affected_platforms)])
    )

    console.print("[bold cyan]5/5[/bold cyan] Speichere Ergebnisse per Batch-Upsert in Neon PostgreSQL...")
    with DatabaseClient() as db:
        db.upsert_accounts(list(accounts.values()))
        db.upsert_posts(posts)
        db.replace_campaigns(campaigns, target_contexts=contexts_to_replace)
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
    return {
        "accounts": len(accounts),
        "posts": len(posts),
        "campaigns": len(campaigns),
    }


def run_recalibrate(platform_filter: Optional[str] = None) -> dict[str, Any]:
    """Recalibrate all accounts & campaigns directly in Neon (entropy, co-activity, IsolationForest, Active Learning).

    Does NOT load PyTorch/MiniLM — reuses persisted ``posts.nlp_metrics`` so recalibration finishes in seconds.
    """
    from analyzers.behavior_features import BehaviorFeatureExtractor
    from analyzers.ml_calibrator import MLBotCalibrator
    from analyzers.network_profiler import NetworkProfiler
    from analyzers.scorer import BotScorer

    console = _make_safe_console(width=120)
    console.print("[bold cyan]1/4[/bold cyan] Lade Bestand (Accounts, Posts & Analyst-Labels) aus Neon...")
    with DatabaseClient() as db:
        raw_accounts = db.list_accounts(platform=platform_filter)
        raw_posts = db.list_posts(platform=platform_filter)
        human_labels = db.list_account_labels()

    if not raw_accounts or not raw_posts:
        console.print("[yellow]Keine Accounts/Posts in Neon zur Rekalibrierung vorhanden.[/yellow]")
        return {"accounts": 0, "campaigns": 0, "active_learning": False}

    accounts: dict[str, dict[str, Any]] = {str(a["account_id"]): dict(a) for a in raw_accounts}
    posts: list[dict[str, Any]] = [dict(p) for p in raw_posts]
    nlp_by_post: dict[str, dict[str, Any]] = {
        str(p["post_id"]): dict(p.get("nlp_metrics") or {}) for p in posts
    }

    # Derive reference time from latest post timestamp
    ts_list = [_parse_iso_dt(str(p["published_at"])) for p in posts if p.get("published_at")]
    ts_valid = [t for t in ts_list if t is not None]
    ref_time = max(ts_valid) if ts_valid else datetime.now(timezone.utc)

    console.print(
        f"[bold cyan]2/4[/bold cyan] Berechne Entropie, 24h-Schlafphasen & Ko-Aktivität über {len(accounts)} Accounts / {len(posts)} Posts..."
    )
    behavior_extractor = BehaviorFeatureExtractor()
    account_behavior, post_behavior = behavior_extractor.analyze_dataset(
        accounts=accounts,
        posts=posts,
        nlp_by_post=nlp_by_post,
        reference_time=ref_time,
    )
    for post in posts:
        post["behavior_metrics"] = post_behavior.get(str(post["post_id"])) or {}

    posts_by_account: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for post in posts:
        posts_by_account[str(post["account_id"])].append(post)

    console.print("[bold cyan]3/4[/bold cyan] Starte IsolationForest-Anomalie-Scan & Active-Learning-Kalibrierung...")
    nlp_summary_by_acc = _build_nlp_summary_by_account(posts_by_account)
    calibrator = MLBotCalibrator()
    anomalies_by_acc = calibrator.compute_unsupervised_anomalies(
        accounts=accounts,
        behavior_by_account=account_behavior,
        nlp_summary_by_account=nlp_summary_by_acc,
    )
    al_result = calibrator.calibrate_with_human_labels(
        accounts=accounts,
        human_labels=human_labels,
        behavior_by_account=account_behavior,
        nlp_summary_by_account=nlp_summary_by_acc,
    )
    al_preds = al_result.get("predictions") or {}

    scorer = BotScorer()
    for aid, acc in accounts.items():
        acc_beh = account_behavior.get(aid) or {}
        if acc_beh.get("account_age_days") is not None:
            acc["account_age_days"] = acc_beh["account_age_days"]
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

    profiler = NetworkProfiler()
    campaigns = profiler.detect_campaigns(accounts=accounts, posts=posts)
    all_contexts = sorted(
        {str(p["target_context"]) for p in posts if p.get("target_context")}
        | {f"cross_target:{a['platform']}" for a in accounts.values()}
    )

    console.print("[bold cyan]4/4[/bold cyan] Schreibe kalibrierte Scores & Kampagnen nach Neon...")
    with DatabaseClient() as db:
        db.upsert_accounts(list(accounts.values()))
        db.upsert_posts(posts)
        db.replace_campaigns(campaigns, target_contexts=all_contexts)

    anom_cnt = sum(1 for v in anomalies_by_acc.values() if v.get("is_ml_anomaly"))
    al_state = (
        f"AKTIV (Gewicht {al_result['blend_weight']:.0%}, {al_result['bot_labels']} Bot / {al_result['human_labels']} Mensch)"
        if al_result.get("active")
        else f"wartet auf Labels ({al_result['bot_labels']}/{al_result['min_per_class']} Bot, {al_result['human_labels']}/{al_result['min_per_class']} Mensch)"
    )
    console.print(
        f"[bold green]Rekalibrierung abgeschlossen:[/bold green] {len(accounts)} Accounts, "
        f"{len(campaigns)} Kampagnen, {anom_cnt} IsolationForest-Ausreißer, Active Learning: {al_state}."
    )
    return {
        "accounts": len(accounts),
        "campaigns": len(campaigns),
        "anomalies": anom_cnt,
        "active_learning": bool(al_result.get("active")),
    }


def run_analyze(
    input_path: Path,
    platform_filter: Optional[str] = None,
) -> None:
    """Discover JSON files under input_path and execute the full analysis pipeline."""
    json_files = _discover_json_files(input_path)
    if not json_files:
        raise FileNotFoundError(f"No JSON files found under: {input_path}")
    run_analyze_files(json_files, platform_filter=platform_filter)


def run_scan_watchlist(platform_filter: Optional[str] = None) -> None:
    """Scan all active targets in Neon's watchlist table and update last_scanned_at."""
    console = _make_safe_console(width=120)
    with DatabaseClient() as db:
        items = db.list_watchlist_items(platform=platform_filter, active_only=True)

    if not items:
        console.print("[yellow]Keine aktiven Watchlist-Einträge in Neon gefunden.[/yellow]")
        return

    console.print(f"[bold cyan]Starte Watchlist-Scan für {len(items)} aktive(s) Ziel(e)...[/bold cyan]")
    results_table = Table(title="Watchlist-Scan-Ergebnis", header_style="bold cyan")
    results_table.add_column("ID", justify="right")
    results_table.add_column("Plattform")
    results_table.add_column("Ziel")
    results_table.add_column("Status")
    results_table.add_column("Details")

    for item in items:
        item_id = int(item["id"])
        platform = str(item["platform"])
        target = str(item["target_value"])
        config = item.get("config") or {}
        max_items = int(config.get("max_items", 100))
        max_videos = int(config.get("max_videos", 3))
        exclude_shorts = bool(config.get("exclude_shorts", False))

        try:
            if platform == "youtube":
                summary = fetch_youtube_channel_comments(
                    channel_target=target,
                    max_videos=max_videos,
                    max_comments_per_video=max_items,
                    run_analysis=True,
                    exclude_shorts=exclude_shorts,
                )
                detail = (
                    f"{len(summary['fetched_files'])} Video(s), "
                    f"{summary['total_comments']} Kommentare"
                )
            elif platform == "x":
                clean_tag = _clean_hashtag(target)
                payload = fetch_x_hashtag_data(hashtag=clean_tag, max_tweets=max_items)
                raw_file = X_RAW_DATA_DIR / f"x_{_safe_filename_tag(clean_tag)}.json"
                run_analyze_files([raw_file])
                detail = f"{len(payload.get('tweets', []))} Tweets ({payload.get('source')})"
            elif platform == "reddit":
                from collectors.reddit_collector import fetch_reddit_data

                max_posts = int(config.get("max_posts", 3))
                payload, raw_file = fetch_reddit_data(
                    target=target,
                    max_comments=max_items,
                    max_posts=max_posts,
                )
                run_analyze_files([raw_file])
                detail = f"{len(payload.get('comments', []))} Kommentare ({payload.get('source')})"
            else:
                raise ValueError(f"Unsupported platform: {platform}")

            with DatabaseClient() as db:
                db.update_watchlist_last_scanned(item_id)

            results_table.add_row(
                str(item_id),
                platform,
                escape(target),
                "[bold green]OK[/bold green]",
                escape(detail),
            )
        except Exception as exc:
            results_table.add_row(
                str(item_id),
                platform,
                escape(target),
                "[bold red]FEHLER[/bold red]",
                escape(str(exc)),
            )

    console.print(results_table)


def run_clear_db(
    confirmed: bool,
    include_watchlist: bool = False,
    keep_raw_files: bool = False,
    target_context: Optional[str] = None,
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


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="botdetec",
        description="Bot detection pipeline for YouTube, X, and Reddit.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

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

    collect_parser = subparsers.add_parser(
        "collect",
        help="Collect raw data from YouTube or X.",
    )
    collect_parser.add_argument(
        "--platform",
        choices=("youtube", "x", "reddit"),
        required=True,
        help="Target platform to collect data from.",
    )
    collect_parser.add_argument(
        "--target",
        required=True,
        help="YouTube video/channel target or X hashtag to collect.",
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
        choices=("youtube", "x", "reddit"),
        default=None,
        help="Optional filter to analyze only one platform.",
    )

    watchlist_parser = subparsers.add_parser(
        "scan-watchlist",
        help="Automatically scan and analyze all active watchlist targets stored in Neon.",
    )
    watchlist_parser.add_argument(
        "--platform",
        choices=("youtube", "x", "reddit"),
        default=None,
        help="Optional platform filter (youtube or x).",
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
        help="Optional single target context to delete (e.g. video:dQw4w9WgXcQ, hashtag:KI, channel:UC...).",
    )

    recal_parser = subparsers.add_parser(
        "recalibrate",
        help="Recalibrate Neon accounts & campaigns (entropy, co-activity, IsolationForest, Active Learning).",
    )
    recal_parser.add_argument(
        "--platform",
        choices=("youtube", "x", "reddit"),
        default=None,
        help="Optional platform filter for recalibration.",
    )

    return parser


def main(argv: Optional[Sequence[str]] = None) -> None:
    """Parse CLI arguments and dispatch to the selected pipeline stage."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "fetch-youtube":
        if args.channel:
            run_fetch_youtube_channel(
                channel_target=args.channel,
                max_videos=args.max_videos,
                max_comments_per_video=args.max_comments,
                exclude_shorts=args.exclude_shorts,
            )
        else:
            run_fetch_youtube(video_id=args.video_id, max_comments=args.max_comments)
    elif args.command in ("fetch-x", "x-login"):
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
    elif args.command == "fetch-reddit":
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
    elif args.command == "collect":
        run_collect(platform=args.platform, target=args.target)
    elif args.command == "analyze":
        run_analyze(input_path=args.input_path, platform_filter=args.platform)
    elif args.command == "scan-watchlist":
        run_scan_watchlist(platform_filter=args.platform)
    elif args.command == "recalibrate":
        run_recalibrate(platform_filter=args.platform)
    elif args.command == "clear-db":
        run_clear_db(
            confirmed=args.yes,
            include_watchlist=args.include_watchlist,
            keep_raw_files=args.keep_raw_files,
            target_context=args.target_context,
        )


if __name__ == "__main__":
    main()
