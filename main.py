"""Central CLI entry point for the botdetec pipeline (YouTube & X)."""

from __future__ import annotations

import argparse
from typing import Optional, Sequence

from collectors.x_collector import (
    RAW_DATA_DIR as X_RAW_DATA_DIR,
    _clean_hashtag,
    _safe_filename_tag,
    fetch_x_hashtag_data,
)
from collectors.youtube_collector import RAW_DATA_DIR as YT_RAW_DATA_DIR, fetch_youtube_data
from scripts.inspect_data import inspect_raw_file


def run_fetch_youtube(video_id: str, max_comments: int = 100) -> None:
    """Fetch YouTube comments and channel metadata, save to JSON, and inspect the output.

    Args:
        video_id: Target YouTube video identifier.
        max_comments: Maximum total number of comments (top-level + replies) to fetch.
    """
    fetch_youtube_data(video_id=video_id, max_comments=max_comments)
    output_path = YT_RAW_DATA_DIR / f"youtube_{video_id}.json"
    inspect_raw_file(output_path)


def run_fetch_x(hashtag: str, max_tweets: int = 100) -> None:
    """Fetch X hashtag tweets and user metadata, save to JSON, and inspect the output.

    Args:
        hashtag: Target X hashtag (with or without leading ``#``).
        max_tweets: Maximum number of tweets to fetch or generate.
    """
    clean_tag = _clean_hashtag(hashtag)
    fetch_x_hashtag_data(hashtag=clean_tag, max_tweets=max_tweets)
    output_path = X_RAW_DATA_DIR / f"x_{_safe_filename_tag(clean_tag)}.json"
    inspect_raw_file(output_path)


def run_collect(platform: str, target: str) -> None:
    """Trigger raw data collection for the specified platform and target.

    Args:
        platform: Data source platform (``youtube`` or ``x``).
        target: Video ID (YouTube) or hashtag (X).
    """
    raise NotImplementedError(
        f"Collection pipeline for platform '{platform}' is not implemented yet."
    )


def run_analyze(platform: str) -> None:
    """Run NLP, behavioral analysis, and bot scoring for collected records.

    Args:
        platform: Data source platform (``youtube`` or ``x``).
    """
    raise NotImplementedError(
        f"Analysis pipeline for platform '{platform}' is not implemented yet."
    )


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
        help="Extract features and score collected accounts.",
    )
    analyze_parser.add_argument(
        "--platform",
        choices=("youtube", "x"),
        required=True,
        help="Target platform dataset to analyze.",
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
        run_analyze(platform=args.platform)


if __name__ == "__main__":
    main()
