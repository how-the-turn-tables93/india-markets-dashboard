"""Live market news via RSS, deduplicated and scored with local sentiment.
Refreshed on its own short cadence (see ui/news_tab.py autorefresh), not
tied to the main manual "Refresh Data" button.
"""
from datetime import datetime, timezone
from time import mktime

import feedparser

import config
from src import db, sentiment


def fetch_and_store_news():
    """Pull every configured feed, score new items, upsert into cache.
    Returns count of new items stored. Each feed is independent -- one
    failing/blocked feed doesn't stop the others.
    """
    new_count = 0
    for source, url in config.NEWS_FEEDS.items():
        try:
            parsed = feedparser.parse(url)
        except Exception:
            continue
        items = []
        for entry in parsed.entries:
            title = getattr(entry, "title", None)
            link = getattr(entry, "link", None)
            if not title or not link:
                continue
            published_struct = getattr(entry, "published_parsed", None)
            if published_struct:
                published = datetime.fromtimestamp(
                    mktime(published_struct), tz=timezone.utc
                ).isoformat()
            else:
                published = datetime.now(timezone.utc).isoformat()
            label, score = sentiment.score(title)
            items.append({
                "link": link,
                "source": source,
                "title": title,
                "published": published,
                "sentiment_label": label,
                "sentiment_score": score,
                "fetched_at": datetime.now(timezone.utc).isoformat(),
            })
        db.upsert_news(items)
        new_count += len(items)
    return new_count


def get_recent_news(limit: int = 60):
    return db.read_recent_news(limit=limit)
