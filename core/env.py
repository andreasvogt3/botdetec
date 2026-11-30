"""Project paths, environment loading, and UTF-8 JSON export helpers."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_DATA_DIR = PROJECT_ROOT / "data" / "raw"


def load_project_env(dotenv_path: str | Path | None = None) -> None:
    """Load environment variables from the project .env file (or an explicit path)."""
    if dotenv_path is not None:
        load_dotenv(dotenv_path=dotenv_path)
        return
    load_dotenv(dotenv_path=PROJECT_ROOT / ".env")
    load_dotenv()


def write_json_export(payload: Mapping[str, Any], output_path: Path) -> Path:
    """Persist a raw collector payload as formatted UTF-8 JSON."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return output_path
