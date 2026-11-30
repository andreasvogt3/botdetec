"""Data collector modules for supported platforms (YouTube, X, and Reddit).

Uses PEP 562 lazy attribute loading so importing lightweight submodules such as
``collectors.x_source``, ``collectors.reddit_source``, or ``collectors.youtube_source``
never eagerly pulls in ``tweepy``, ``googleapiclient``, or ``praw``.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .reddit_collector import RedditCollector, fetch_reddit_data, generate_sample_reddit_data
    from .reddit_source import parse_reddit_target, resolve_reddit_source
    from .x_collector import XCollector, fetch_x_hashtag_data, generate_sample_x_data
    from .youtube_collector import (
        YouTubeCollector,
        fetch_youtube_channel_comments,
        fetch_youtube_data,
        resolve_youtube_target,
    )
    from .youtube_source import parse_youtube_target

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "RedditCollector": (".reddit_collector", "RedditCollector"),
    "XCollector": (".x_collector", "XCollector"),
    "YouTubeCollector": (".youtube_collector", "YouTubeCollector"),
    "fetch_reddit_data": (".reddit_collector", "fetch_reddit_data"),
    "fetch_x_hashtag_data": (".x_collector", "fetch_x_hashtag_data"),
    "fetch_youtube_channel_comments": (".youtube_collector", "fetch_youtube_channel_comments"),
    "fetch_youtube_data": (".youtube_collector", "fetch_youtube_data"),
    "generate_sample_reddit_data": (".reddit_collector", "generate_sample_reddit_data"),
    "generate_sample_x_data": (".x_collector", "generate_sample_x_data"),
    "parse_reddit_target": (".reddit_source", "parse_reddit_target"),
    "parse_youtube_target": (".youtube_source", "parse_youtube_target"),
    "resolve_reddit_source": (".reddit_source", "resolve_reddit_source"),
    "resolve_youtube_target": (".youtube_collector", "resolve_youtube_target"),
}

__all__ = [
    "RedditCollector",
    "XCollector",
    "YouTubeCollector",
    "fetch_reddit_data",
    "fetch_x_hashtag_data",
    "fetch_youtube_channel_comments",
    "fetch_youtube_data",
    "generate_sample_reddit_data",
    "generate_sample_x_data",
    "parse_reddit_target",
    "parse_youtube_target",
    "resolve_reddit_source",
    "resolve_youtube_target",
]


def __getattr__(name: str) -> Any:
    if name in _LAZY_EXPORTS:
        module_name, attr_name = _LAZY_EXPORTS[name]
        module = import_module(module_name, __name__)
        value = getattr(module, attr_name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
