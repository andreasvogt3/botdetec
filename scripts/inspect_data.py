"""Placeholder script for inspecting raw API data exports under data/raw/."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Optional, Sequence


def inspect_raw_file(file_path: Path) -> None:
    """Inspect structure, fields, and record counts of a raw data export.

    Args:
        file_path: Path to a raw JSON/JSONL/CSV export in ``data/raw/``.
    """
    raise NotImplementedError("Raw data inspection is not implemented yet.")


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
