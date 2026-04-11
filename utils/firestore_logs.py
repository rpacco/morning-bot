"""
Firestore-backed post log.

Replaces the GCS CSV pattern (bucket_conn.py) with atomic, queryable Firestore
documents that don't require reading and rewriting an entire CSV file on every
tweet posted.

Collection structure:
    posts/{date}_{source}_{indicator}
        source:     str   e.g. "bcb"
        indicator:  str   e.g. "IPCA"
        date:       str   ISO date "2025-01-15"
        posted_at:  timestamp (server-side)

Free-tier limits (well within daily bot usage):
    50,000 reads/day
    20,000 writes/day
    20,000 deletes/day
"""
import logging
from datetime import datetime, timezone
from typing import Optional

from google.cloud import firestore

logger = logging.getLogger(__name__)

_COLLECTION = "posts"

# Module-level singleton client.
_db: Optional[firestore.Client] = None


def _get_db() -> firestore.Client:
    """Return the shared Firestore client (lazy singleton)."""
    global _db
    if _db is None:
        # The Firestore database was created with the name "tt-bot" (not the default).
        # Named databases require the `database` parameter explicitly.
        _db = firestore.Client(database="tt-bot")
    return _db


def _doc_id(source: str, indicator: str, date: str) -> str:
    return f"{date}_{source}_{indicator}"


def get_today_posts(date: Optional[str] = None) -> set[str]:
    """
    Return a set of indicator names already posted today.

    Performs a **single** Firestore query (one read unit per document) instead of
    reading an entire CSV from GCS.

    Args:
        date: ISO date string "YYYY-MM-DD". Defaults to today (UTC).

    Returns:
        Set of indicator names that have already been posted on the given date.
    """
    if date is None:
        date = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    db = _get_db()
    # Query only documents for today's date prefix.
    docs = (
        db.collection(_COLLECTION)
        .where("date", "==", date)
        .stream()
    )
    posted = {doc.to_dict().get("indicator", "") for doc in docs}
    logger.info("Fetched %d already-posted indicators for %s.", len(posted), date)
    return posted


def is_already_posted(source: str, indicator: str, date: Optional[str] = None) -> bool:
    """
    Check whether a specific indicator has already been posted today.

    Args:
        source:    Data source name (e.g. "bcb", "ibge").
        indicator: Indicator/chart name (e.g. "IPCA", "diesel_pct").
        date:      ISO date string. Defaults to today (UTC).

    Returns:
        True if the indicator was already posted.
    """
    if date is None:
        date = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    db = _get_db()
    doc = db.collection(_COLLECTION).document(_doc_id(source, indicator, date)).get()
    return doc.exists


def mark_as_posted(source: str, indicator: str, date: Optional[str] = None) -> None:
    """
    Record that an indicator was successfully posted.

    Args:
        source:    Data source name.
        indicator: Indicator/chart name.
        date:      ISO date string. Defaults to today (UTC).
    """
    if date is None:
        date = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    db = _get_db()
    db.collection(_COLLECTION).document(_doc_id(source, indicator, date)).set(
        {
            "source": source,
            "indicator": indicator,
            "date": date,
            "posted_at": firestore.SERVER_TIMESTAMP,
        }
    )
    logger.info("Marked '%s/%s' as posted for %s.", source, indicator, date)
