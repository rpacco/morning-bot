"""
Handles the approval buttons ("✅ Postei" / "🗑 Descartar") pressed in Telegram.

Telegram calls the `telegram_webhook` Cloud Function (main.py) for each button
press. Requests are accepted only when they carry the secret token configured
with setWebhook (header X-Telegram-Bot-Api-Secret-Token) and come from the
configured chat.

Environment variables:
    TELEGRAM_WEBHOOK_SECRET  Same value passed as secret_token to setWebhook.
"""
import hmac
import logging
import os
from datetime import datetime
from typing import Callable, Optional
from zoneinfo import ZoneInfo

from utils.firestore_logs import set_draft_status
from utils.telegram_client import TelegramClient, get_telegram_client

logger = logging.getLogger(__name__)

SECRET_HEADER = "X-Telegram-Bot-Api-Secret-Token"

_ACTIONS = {"posted": "posted", "discard": "discarded"}
_LABELS = {"posted": "✅ Postado", "discarded": "🗑 Descartado"}


def verify_secret(received: Optional[str]) -> bool:
    """True only if the request carries the configured secret (fails closed)."""
    expected = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "")
    if not expected or not received:
        return False
    return hmac.compare_digest(received.encode(), expected.encode())


def handle_update(
    update: dict,
    tg: Optional[TelegramClient] = None,
    set_status: Callable[[str, str], Optional[dict]] = set_draft_status,
    now: Optional[datetime] = None,
) -> str:
    """
    Apply one Telegram update. Returns what happened, for logging and tests:
    "posted" | "discarded" | "not_found" | "unauthorized" | "ignored".
    """
    callback = update.get("callback_query")
    if not callback:
        return "ignored"

    tg = tg or get_telegram_client()
    message = callback.get("message") or {}
    chat_id = str((message.get("chat") or {}).get("id", ""))

    if chat_id != tg.chat_id:
        logger.warning("Ignoring button press from unexpected chat %s.", chat_id)
        tg.answer_callback_query(callback["id"], "Não autorizado.")
        return "unauthorized"

    action, _, draft_id = (callback.get("data") or "").partition(":")
    status = _ACTIONS.get(action)
    if status is None or not draft_id:
        tg.answer_callback_query(callback["id"])
        return "ignored"

    if set_status(draft_id, status) is None:
        tg.answer_callback_query(callback["id"], "Rascunho não encontrado.")
        return "not_found"

    now = now or datetime.now(ZoneInfo("America/Sao_Paulo"))
    label = f"{_LABELS[status]} · {now:%d/%m %H:%M}"
    tg.edit_reply_markup(
        chat_id,
        message["message_id"],
        {"inline_keyboard": [[{"text": label, "callback_data": "noop"}]]},
    )
    tg.answer_callback_query(callback["id"], _LABELS[status])
    return status
