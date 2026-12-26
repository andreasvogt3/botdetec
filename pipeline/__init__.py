"""Analysis pipeline modules: raw export normalization and end-to-end scoring/persistence."""

from __future__ import annotations

import importlib
from typing import Any

_EXPORTS: dict[str, tuple[str, str]] = {
    "backfill_post_metadata": (".normalizer", "backfill_post_metadata"),
    "discover_json_files": (".normalizer", "discover_json_files"),
    "load_and_normalize_exports": (".normalizer", "load_and_normalize_exports"),
    "run_analyze": (".runner", "run_analyze"),
    "run_analyze_files": (".runner", "run_analyze_files"),
    "run_recalibrate": (".runner", "run_recalibrate"),
}

__all__ = list(_EXPORTS.keys())


def __getattr__(name: str) -> Any:
    if name in _EXPORTS:
        module_name, attr_name = _EXPORTS[name]
        module = importlib.import_module(module_name, __name__)
        return getattr(module, attr_name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
