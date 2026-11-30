"""Data collector modules for supported platforms (YouTube and X)."""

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
]
