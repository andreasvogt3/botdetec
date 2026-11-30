"""Inspect raw API data exports (YouTube & X) under data/raw/ using Rich."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table


def _format_value(value: Any) -> str:
    """Format optional metadata values cleanly for terminal display."""
    if value is None or value == "":
        return "-"
    return escape(str(value))


def _select_youtube_samples(
    comments: list[dict[str, Any]],
    channels: dict[str, dict[str, Any]],
    limit: int = 3,
) -> list[dict[str, Any]]:
    """Select up to `limit` sample YouTube comments, preferring entries with channel metadata."""
    with_channel = [
        c for c in comments if c.get("author_channel_id") in channels
    ]
    without_channel = [
        c for c in comments if c.get("author_channel_id") not in channels
    ]

    top_level = [c for c in with_channel if not c.get("is_reply")]
    replies = [c for c in with_channel if c.get("is_reply")]

    selected: list[dict[str, Any]] = []
    if top_level:
        selected.extend(top_level[: max(1, limit - (1 if replies else 0))])
    if replies and len(selected) < limit:
        selected.extend(replies[: limit - len(selected)])

    for candidate in with_channel + without_channel:
        if len(selected) >= limit:
            break
        if candidate not in selected:
            selected.append(candidate)

    return selected[:limit]


def _select_x_samples(
    tweets: list[dict[str, Any]],
    users: dict[str, dict[str, Any]],
    limit: int = 3,
) -> list[dict[str, Any]]:
    """Select up to `limit` diverse X tweets (organic, high-engagement/counter-speech, and bot-like)."""
    with_user = [t for t in tweets if t.get("author_id") in users]
    without_user = [t for t in tweets if t.get("author_id") not in users]

    bot_like = [
        t
        for t in with_user
        if users[t["author_id"]].get("is_default_avatar") or len(t.get("hashtags", [])) >= 5
    ]
    organic = [t for t in with_user if t not in bot_like]
    high_engagement = sorted(
        organic,
        key=lambda t: (t.get("public_metrics") or {}).get("like_count", 0),
        reverse=True,
    )

    selected: list[dict[str, Any]] = []
    # Pick 1 standard organic tweet, 1 high-engagement/counter-speech tweet, and 1 bot-like tweet
    if organic:
        selected.append(organic[0])
    for candidate in high_engagement:
        if candidate not in selected:
            selected.append(candidate)
            break
    if bot_like and len(selected) < limit:
        selected.append(bot_like[0])

    for candidate in with_user + without_user:
        if len(selected) >= limit:
            break
        if candidate not in selected:
            selected.append(candidate)

    return selected[:limit]


def _inspect_youtube(console: Console, file_path: Path, data: Mapping[str, Any]) -> None:
    """Render Rich inspection output for a YouTube raw JSON export."""
    comments: list[dict[str, Any]] = list(data.get("comments", []))
    channels: dict[str, dict[str, Any]] = dict(data.get("channels", {}))

    top_level_count = sum(1 for c in comments if not c.get("is_reply"))
    reply_count = sum(1 for c in comments if c.get("is_reply"))
    unique_author_channels = {
        c.get("author_channel_id") for c in comments if c.get("author_channel_id")
    }

    summary_table = Table(title="Datensatz-Übersicht (YouTube)", show_header=True, header_style="bold cyan")
    summary_table.add_column("Metrik", style="bold")
    summary_table.add_column("Wert", justify="right")
    summary_table.add_row("Datei", _format_value(file_path))
    summary_table.add_row("Video-ID", _format_value(data.get("video_id")))
    summary_table.add_row("Abgerufen am (UTC)", _format_value(data.get("fetched_at")))
    summary_table.add_row("Kommentare gesamt", str(len(comments)))
    summary_table.add_row("Top-Level-Kommentare", str(top_level_count))
    summary_table.add_row("Antworten (Replies)", str(reply_count))
    summary_table.add_row("Einzigartige Kanäle (in Kommentaren)", str(len(unique_author_channels)))
    summary_table.add_row("Abgerufene Kanal-Profile", str(len(channels)))
    console.print(summary_table)

    comment_keys = list(comments[0].keys()) if comments else []
    first_channel = next(iter(channels.values()), None)
    channel_keys = list(first_channel.keys()) if first_channel else []

    keys_table = Table(title="Vorhandene Felder (Keys)", show_header=True, header_style="bold magenta")
    keys_table.add_column("Objekttyp", style="bold")
    keys_table.add_column("Anzahl", justify="right")
    keys_table.add_column("Felder")
    keys_table.add_row(
        "Kommentar-Objekt",
        str(len(comment_keys)),
        ", ".join(comment_keys) if comment_keys else "-",
    )
    keys_table.add_row(
        "Kanal-Objekt",
        str(len(channel_keys)),
        ", ".join(channel_keys) if channel_keys else "-",
    )
    console.print(keys_table)

    samples = _select_youtube_samples(comments, channels, limit=3)
    console.print(f"\n[bold green]Beispiel-Kommentare ({len(samples)}) inkl. Kanal-Metadaten[/bold green]")

    for idx, comment in enumerate(samples, start=1):
        channel_id = comment.get("author_channel_id")
        channel = channels.get(channel_id, {}) if channel_id else {}
        kind = "Antwort (Reply)" if comment.get("is_reply") else "Top-Level-Kommentar"

        raw_text = (comment.get("text_original") or comment.get("text_display") or "").strip()
        preview_text = escape(raw_text if len(raw_text) <= 280 else f"{raw_text[:277]}...")

        body = (
            f"[bold]Typ:[/bold] {kind}\n"
            f"[bold]Comment-ID:[/bold] {_format_value(comment.get('comment_id'))}  |  "
            f"[bold]Parent-ID:[/bold] {_format_value(comment.get('parent_id'))}\n"
            f"[bold]Autor:[/bold] {_format_value(comment.get('author_display_name'))}  |  "
            f"[bold]Channel-ID:[/bold] {_format_value(channel_id)}\n"
            f"[bold]Veröffentlicht:[/bold] {_format_value(comment.get('published_at'))}  |  "
            f"[bold]Likes:[/bold] {_format_value(comment.get('like_count'))}\n"
            f"[bold]Text:[/bold] {preview_text}\n\n"
            f"[bold cyan]Verknüpfte Kanal-Metadaten:[/bold cyan]\n"
            f"  • Titel: {_format_value(channel.get('title'))}\n"
            f"  • Erstellungsdatum (publishedAt): {_format_value(channel.get('publishedAt'))}\n"
            f"  • Abonnenten (subscriberCount): {_format_value(channel.get('subscriberCount'))}\n"
            f"  • Versteckte Abos (hiddenSubscriberCount): {_format_value(channel.get('hiddenSubscriberCount'))}\n"
            f"  • Video-Anzahl (videoCount): {_format_value(channel.get('videoCount'))}\n"
            f"  • Aufrufe (viewCount): {_format_value(channel.get('viewCount'))}\n"
            f"  • Land (country): {_format_value(channel.get('country'))}"
        )
        console.print(Panel(body, title=f"Beispiel #{idx}", border_style="green"))


def _inspect_x(console: Console, file_path: Path, data: Mapping[str, Any]) -> None:
    """Render Rich inspection output for an X (Twitter) raw JSON export."""
    tweets: list[dict[str, Any]] = list(data.get("tweets", []))
    users: dict[str, dict[str, Any]] = dict(data.get("users", {}))

    referenced_count = sum(1 for t in tweets if t.get("referenced_tweets"))
    original_count = len(tweets) - referenced_count
    url_tweet_count = sum(1 for t in tweets if t.get("urls"))
    unique_authors = {t.get("author_id") for t in tweets if t.get("author_id")}
    default_avatar_users = sum(1 for u in users.values() if u.get("is_default_avatar"))

    summary_table = Table(title="Datensatz-Übersicht (X / Twitter)", show_header=True, header_style="bold cyan")
    summary_table.add_column("Metrik", style="bold")
    summary_table.add_column("Wert", justify="right")
    summary_table.add_row("Datei", _format_value(file_path))
    summary_table.add_row("Hashtag", f"#{_format_value(data.get('hashtag'))}")
    summary_table.add_row("Datenquelle", _format_value(data.get("source")))
    summary_table.add_row("Abgerufen am (UTC)", _format_value(data.get("fetched_at")))
    summary_table.add_row("Tweets gesamt", str(len(tweets)))
    summary_table.add_row("Original-Tweets", str(original_count))
    summary_table.add_row("Antworten / Zitate / Retweets", str(referenced_count))
    summary_table.add_row("Tweets mit URLs", str(url_tweet_count))
    summary_table.add_row("Einzigartige User (in Tweets)", str(len(unique_authors)))
    summary_table.add_row("Abgerufene User-Profile", str(len(users)))
    summary_table.add_row("User mit Default-Avatar", str(default_avatar_users))
    console.print(summary_table)

    tweet_keys = list(tweets[0].keys()) if tweets else []
    first_user = next(iter(users.values()), None)
    user_keys = list(first_user.keys()) if first_user else []

    keys_table = Table(title="Vorhandene Felder (Keys)", show_header=True, header_style="bold magenta")
    keys_table.add_column("Objekttyp", style="bold")
    keys_table.add_column("Anzahl", justify="right")
    keys_table.add_column("Felder")
    keys_table.add_row(
        "Tweet-Objekt",
        str(len(tweet_keys)),
        ", ".join(tweet_keys) if tweet_keys else "-",
    )
    keys_table.add_row(
        "User-Objekt",
        str(len(user_keys)),
        ", ".join(user_keys) if user_keys else "-",
    )
    console.print(keys_table)

    samples = _select_x_samples(tweets, users, limit=3)
    console.print(f"\n[bold green]Beispiel-Tweets ({len(samples)}) inkl. User-Metadaten[/bold green]")

    for idx, tweet in enumerate(samples, start=1):
        author_id = tweet.get("author_id")
        user = users.get(author_id, {}) if author_id else {}
        metrics = tweet.get("public_metrics") or {}
        hashtags = ", ".join(f"#{h}" for h in tweet.get("hashtags", [])) or "-"
        urls = ", ".join(tweet.get("urls", [])) or "-"
        refs = (
            ", ".join(f"{r.get('type')}:{r.get('id')}" for r in tweet.get("referenced_tweets", []))
            or "-"
        )

        raw_text = (tweet.get("text") or "").strip()
        preview_text = escape(raw_text if len(raw_text) <= 280 else f"{raw_text[:277]}...")

        body = (
            f"[bold]Tweet-ID:[/bold] {_format_value(tweet.get('tweet_id'))}  |  "
            f"[bold]Author-ID:[/bold] {_format_value(author_id)}  |  "
            f"[bold]Sprache:[/bold] {_format_value(tweet.get('lang'))}\n"
            f"[bold]Erstellt:[/bold] {_format_value(tweet.get('created_at'))}  |  "
            f"[bold]Referenzen:[/bold] {escape(refs)}\n"
            f"[bold]Metriken:[/bold] Likes={metrics.get('like_count', 0)}, "
            f"Retweets={metrics.get('retweet_count', 0)}, "
            f"Replies={metrics.get('reply_count', 0)}, "
            f"Quotes={metrics.get('quote_count', 0)}\n"
            f"[bold]Hashtags:[/bold] {escape(hashtags)}\n"
            f"[bold]URLs:[/bold] {escape(urls)}\n"
            f"[bold]Text:[/bold] {preview_text}\n\n"
            f"[bold cyan]Verknüpfte User-Metadaten:[/bold cyan]\n"
            f"  • Handle / Name: @{_format_value(user.get('username'))} ({_format_value(user.get('name'))})\n"
            f"  • Account erstellt (created_at): {_format_value(user.get('created_at'))}\n"
            f"  • Follower / Following / Tweets: "
            f"{_format_value(user.get('followers_count'))} / "
            f"{_format_value(user.get('following_count'))} / "
            f"{_format_value(user.get('tweet_count'))}\n"
            f"  • Default-Avatar (is_default_avatar): {_format_value(user.get('is_default_avatar'))}  |  "
            f"Verifiziert: {_format_value(user.get('verified'))}\n"
            f"  • Bio (description): {_format_value(user.get('description'))}"
        )
        console.print(Panel(body, title=f"Beispiel #{idx}", border_style="green"))


def _make_safe_console(width: int = 120) -> Console:
    """Create a UTF-8 safe Rich Console that will not crash on Windows cp1252 consoles."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
    return Console(width=width, legacy_windows=False)


def _inspect_reddit(console: Console, file_path: Path, data: Mapping[str, Any]) -> None:
    """Render Rich inspection output for a Reddit raw JSON export."""
    comments: list[dict[str, Any]] = list(data.get("comments", []))
    users: dict[str, dict[str, Any]] = dict(data.get("users", {}))

    reply_count = sum(1 for c in comments if c.get("is_reply"))
    url_count = sum(1 for c in comments if c.get("urls"))
    unique_authors = {c.get("author_id") for c in comments if c.get("author_id")}
    default_avatar_users = sum(1 for u in users.values() if u.get("is_default_avatar"))

    summary_table = Table(title="Datensatz-Übersicht (Reddit)", show_header=True, header_style="bold cyan")
    summary_table.add_column("Metrik", style="bold")
    summary_table.add_column("Wert", justify="right")
    summary_table.add_row("Datei", _format_value(file_path))
    summary_table.add_row("Subreddit", f"r/{_format_value(data.get('subreddit'))}")
    summary_table.add_row("Ziel", f"{_format_value(data.get('target_kind'))}:{_format_value(data.get('target_value'))}")
    summary_table.add_row("Datenquelle", _format_value(data.get("source")))
    summary_table.add_row("Abgerufen am (UTC)", _format_value(data.get("fetched_at")))
    summary_table.add_row("Kommentare gesamt", str(len(comments)))
    summary_table.add_row("Antworten (Replies)", str(reply_count))
    summary_table.add_row("Kommentare mit URLs", str(url_count))
    summary_table.add_row("Einzigartige User", str(len(unique_authors)))
    summary_table.add_row("User-Profile abgerufen", str(len(users)))
    summary_table.add_row("Default-Avatar", str(default_avatar_users))
    console.print(summary_table)

    for idx, c in enumerate(comments[:3], start=1):
        aid = c.get("author_id")
        u = users.get(str(aid), {}) if aid else {}
        text = (c.get("text") or "").strip()
        preview = escape(text if len(text) <= 260 else f"{text[:257]}...")
        body = (
            f"[bold]Comment-ID:[/bold] {_format_value(c.get('comment_id'))}  |  "
            f"[bold]Score:[/bold] {_format_value(c.get('score'))}  |  "
            f"[bold]Reply:[/bold] {_format_value(c.get('is_reply'))}\n"
            f"[bold]Erstellt:[/bold] {_format_value(c.get('created_at'))}\n"
            f"[bold]Text:[/bold] {preview}\n\n"
            f"[bold cyan]User:[/bold cyan] u/{_format_value(u.get('username'))} | "
            f"Karma (Link/Komm): {_format_value(u.get('link_karma'))}/{_format_value(u.get('comment_karma'))} | "
            f"Erstellt: {_format_value(u.get('created_at'))}"
        )
        console.print(Panel(body, title=f"Beispiel #{idx}", border_style="green"))


def inspect_raw_file(file_path: Path) -> None:
    """Auto-detect YouTube, X, or Reddit raw JSON export and display a Rich summary.

    Args:
        file_path: Path to a raw JSON export (``youtube_*.json``, ``x_*.json``, or ``reddit_*.json``)
            under ``data/raw/``.
    """
    console = _make_safe_console(width=120)

    if not file_path.exists():
        raise FileNotFoundError(f"Raw export file not found: {file_path}")

    data = json.loads(file_path.read_text(encoding="utf-8"))

    if data.get("platform") == "reddit" or file_path.name.startswith("reddit_"):
        _inspect_reddit(console, file_path, data)
    elif "tweets" in data or file_path.name.startswith("x_"):
        _inspect_x(console, file_path, data)
    elif "comments" in data or file_path.name.startswith("youtube_"):
        _inspect_youtube(console, file_path, data)
    else:
        raise ValueError(
            f"Unrecognized raw export schema in '{file_path}'. Expected YouTube, X, or Reddit data."
        )


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    """Parse CLI arguments for the data inspection script."""
    parser = argparse.ArgumentParser(
        description="Inspect locally exported raw API data from YouTube or X.",
    )
    parser.add_argument(
        "file_path",
        type=Path,
        help="Path to the raw export file under data/raw/.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> None:
    """Entry point for raw data inspection."""
    args = parse_args(argv)
    inspect_raw_file(args.file_path)


if __name__ == "__main__":
    main()
