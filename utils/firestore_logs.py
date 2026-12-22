"""
Firestore-backed post log.

Replaces the GCS CSV pattern (bucket_conn.py) with atomic, queryable Firestore
documents that don't require reading and rewriting an entire CSV file on every
tweet posted.

Collection structure:
    posts/{date}_{source}_{indicator}
        source:        str   e.g. "bcb"
        indicator:     str   e.g. "IPCA"
        date:          str   ISO date "2025-01-15"
        draft_id:      str   short id used in Telegram button callbacks
        status:        str   "pending" (sent for approval) | "posted" | "discarded"
        text:          str   the draft text sent for approval
        review_errors / review_warnings: list[str] from utils.post_review
        telegram_message_id: int  message that carries the approval buttons
        post_url:      str   link of the post on X, once it is sent to the chat
        delivered_at:  timestamp (server-side)
        posted_at / discarded_at: timestamp set when the button is pressed

Any document for today, whatever its status, means the indicator was already
handled today, so the scrapers do not send it again.

Free-tier limits (well within daily bot usage):
    50,000 reads/day
    20,000 writes/day
    20,000 deletes/day
"""
import hashlib
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from google.cloud import firestore

logger = logging.getLogger(__name__)

_COLLECTION = "posts"
_STATE_COLLECTION = "state"  # what a collector remembers between runs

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
    # "/" separates path segments in Firestore, so it cannot appear in an ID.
    return f"{date}_{source}_{indicator}".replace("/", "-")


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


def get_recent_drafts(days: int = 7, today: Optional[str] = None) -> list[dict]:
    """
    Drafts of the last `days` days (today included), any status, most recent
    first: the context for the reply suggestions and the candidates when a
    link to one of our own posts is registered (utils.reply_suggestions).
    """
    today = today or today_utc()
    first = date.fromisoformat(today)
    dates = [(first - timedelta(days=i)).isoformat() for i in range(days)]
    docs = [doc.to_dict() for doc in _get_db().collection(_COLLECTION).where("date", "in", dates).stream()]
    docs.sort(key=lambda d: (d.get("date", ""), str(d.get("delivered_at") or "")), reverse=True)
    fields = ("draft_id", "source", "indicator", "date", "status", "text", "post_url", "telegram_message_id")
    return [{f: d.get(f) for f in fields} for d in docs if d.get("text")]


def save_post_link(draft_id: str, url: str) -> Optional[dict]:
    """
    Store the link of the post published from a draft, and mark the draft as
    posted (sending the link does what "✅ Postei" does).

    Returns:
        The draft document as it was before the update, or None if no draft has this id.
    """
    db = _get_db()
    docs = list(db.collection(_COLLECTION).where("draft_id", "==", draft_id).limit(1).stream())
    if not docs:
        logger.warning("No draft found for id %s.", draft_id)
        return None

    doc = docs[0]
    before = doc.to_dict()
    update = {"post_url": url, "status": "posted"}
    if before.get("status") != "posted":
        update["posted_at"] = firestore.SERVER_TIMESTAMP
    doc.reference.update(update)
    logger.info("Draft %s linked to %s.", draft_id, url)
    return before


def get_state(name: str) -> Optional[dict]:
    """What a collector saved with save_state, or None."""
    doc = _get_db().collection(_STATE_COLLECTION).document(name).get()
    return doc.to_dict() if doc.exists else None


def save_state(name: str, data: dict) -> None:
    """Remember `data` (up to 1 MB) between runs, replacing what was there."""
    _get_db().collection(_STATE_COLLECTION).document(name).set(data)


def today_utc() -> str:
    """Today's date (UTC) as used in document ids."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def draft_id_for(source: str, indicator: str, date: str) -> str:
    """
    Short, stable id for a draft.

    Telegram limits button callback data to 64 bytes, and indicator names can
    be long, so the document id itself cannot be used there.
    """
    return hashlib.sha1(_doc_id(source, indicator, date).encode("utf-8")).hexdigest()[:16]


def record_draft(
    source: str,
    indicator: str,
    *,
    date: str,
    draft_id: str,
    text: str,
    review_errors: list[str],
    review_warnings: list[str],
    telegram_message_id: Optional[int],
) -> None:
    """Record that a draft was sent for approval (status "pending")."""
    db = _get_db()
    db.collection(_COLLECTION).document(_doc_id(source, indicator, date)).set(
        {
            "source": source,
            "indicator": indicator,
            "date": date,
            "draft_id": draft_id,
            "status": "pending",
            "text": text,
            "review_errors": review_errors,
            "review_warnings": review_warnings,
            "telegram_message_id": telegram_message_id,
            "delivered_at": firestore.SERVER_TIMESTAMP,
        }
    )
    logger.info("Recorded draft '%s/%s' (%s) for %s.", source, indicator, draft_id, date)


def set_draft_status(draft_id: str, status: str) -> Optional[dict]:
    """
    Set a draft's status ("posted" or "discarded") from a Telegram button.

    Returns:
        The draft document as a dict, or None if no draft has this id.
    """
    if status not in ("posted", "discarded"):
        raise ValueError(f"Unknown draft status: {status!r}")

    db = _get_db()
    docs = list(
        db.collection(_COLLECTION).where("draft_id", "==", draft_id).limit(1).stream()
    )
    if not docs:
        logger.warning("No draft found for id %s.", draft_id)
        return None

    doc = docs[0]
    doc.reference.update({"status": status, f"{status}_at": firestore.SERVER_TIMESTAMP})
    logger.info("Draft %s marked as %s.", draft_id, status)
    return doc.to_dict()
