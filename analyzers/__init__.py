"""Feature extraction, bot scoring, and coordination network profiling modules.

Uses PEP 562 lazy exports so lightweight submodules (``behavior_features``,
``coordination_signals``, ``scorer``) can be imported without loading ``numpy``,
``scikit-learn``, ``networkx``, or PyTorch on startup.
"""

from __future__ import annotations

import importlib
from typing import Any

_EXPORTS: dict[str, tuple[str, str]] = {
    "BehaviorFeatureExtractor": (".behavior_features", "BehaviorFeatureExtractor"),
    "BotScorer": (".scorer", "BotScorer"),
    "MLBotCalibrator": (".ml_calibrator", "MLBotCalibrator"),
    "NLPFeatureExtractor": (".nlp_features", "NLPFeatureExtractor"),
    "NetworkProfiler": (".network_profiler", "NetworkProfiler"),
}

__all__ = list(_EXPORTS.keys())


def __getattr__(name: str) -> Any:
    if name in _EXPORTS:
        module_name, attr_name = _EXPORTS[name]
        module = importlib.import_module(module_name, __name__)
        return getattr(module, attr_name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
