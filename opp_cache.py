"""
opp_cache.py
Persistent JSON cache for scraped opportunity detail pages.

- Keyed by URL (no duplicates)
- Thread-safe (used by parallel Quick Search threads)
- Stores: deadline, description, eligibility, title, source, first_seen, last_updated
"""

import json
import os
import threading
from datetime import datetime

CACHE_FILE = os.path.join(os.path.dirname(__file__), "opportunity_cache.json")

_lock = threading.Lock()
_cache: dict | None = None


def _load() -> dict:
    global _cache
    if _cache is None:
        if os.path.exists(CACHE_FILE):
            with open(CACHE_FILE, encoding="utf-8") as f:
                _cache = json.load(f)
        else:
            _cache = {}
    return _cache


def _save():
    with open(CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(_cache, f, ensure_ascii=False, indent=2)


def get_detail(url: str):
    """
    Returns (deadline, description, eligibility) if URL is cached, else None.
    """
    with _lock:
        entry = _load().get(url)
        if entry:
            return entry.get("deadline", "Not specified"), entry.get("description", ""), entry.get("eligibility", "")
        return None


def put(url: str, deadline: str, description: str, eligibility: str,
        title: str = "", source: str = ""):
    """
    Store or update an opportunity entry. Preserves first_seen date on updates.
    """
    with _lock:
        cache = _load()
        today = datetime.now().isoformat()[:10]
        if url not in cache:
            cache[url] = {"first_seen": today}
        cache[url].update({
            "deadline":    deadline,
            "description": description,
            "eligibility": eligibility,
            "last_updated": today,
        })
        if title:
            cache[url]["title"] = title
        if source:
            cache[url]["source"] = source
        _save()


def total() -> int:
    """Total number of unique URLs in cache."""
    with _lock:
        return len(_load())


def all_opportunities() -> list:
    """Returns all cached opportunities as a list of dicts (with 'url' key added)."""
    with _lock:
        cache = _load()
        return [{"url": url, **data} for url, data in cache.items()]
