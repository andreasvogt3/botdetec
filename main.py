"""Central CLI entry point for the botdetec pipeline (YouTube & X)."""

from __future__ import annotations

import argparse
from typing import Optional, Sequence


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

    if args.command == "collect":
        run_collect(platform=args.platform, target=args.target)
    elif args.command == "analyze":
        run_analyze(platform=args.platform)


if __name__ == "__main__":
    main()
