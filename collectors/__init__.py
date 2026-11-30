"""Data collector modules for supported platforms (YouTube and X)."""

from .x_collector import XCollector
from .youtube_collector import YouTubeCollector

__all__ = ["YouTubeCollector", "XCollector"]
