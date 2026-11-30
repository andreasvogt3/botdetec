"""Data collector modules for supported platforms (YouTube, X, and Reddit)."""

from .reddit_collector import RedditCollector, fetch_reddit_data, generate_sample_reddit_data
from .reddit_source import parse_reddit_target, resolve_reddit_source
from .x_collector import XCollector, fetch_x_hashtag_data, generate_sample_x_data
from .youtube_collector import (
    YouTubeCollector,
    fetch_youtube_channel_comments,
    fetch_youtube_data,
    parse_youtube_target,
    resolve_youtube_target,
)

__all__ = [
    "YouTubeCollector",
    "fetch_youtube_data",
    "fetch_youtube_channel_comments",
    "parse_youtube_target",
    "resolve_youtube_target",
    "XCollector",
    "fetch_x_hashtag_data",
    "generate_sample_x_data",
    "RedditCollector",
    "fetch_reddit_data",
    "generate_sample_reddit_data",
    "parse_reddit_target",
    "resolve_reddit_source",
]
