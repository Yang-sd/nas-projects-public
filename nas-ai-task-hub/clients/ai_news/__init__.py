"""Lightweight AI News client for NAS AI Task Hub."""

from .core import FeedArticle, clean_article, parse_feed
from .service import NewsService, NewsSettings
from .store import NewsStore

__all__ = [
    "FeedArticle",
    "NewsService",
    "NewsSettings",
    "NewsStore",
    "clean_article",
    "parse_feed",
]
