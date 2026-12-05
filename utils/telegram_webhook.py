"""
Handles what arrives from the Telegram chat:

* the approval buttons ("✅ Postei" / "🗑 Descartar");
* links to posts on X, answered with reply suggestions (utils.reply_suggestions).

Telegram calls the `telegram_webhook` Cloud Function (main.py) for each update.
Requests are accepted only when they carry the secret token configured with
setWebhook (header X-Telegram-Bot-Api-Secret-Token) and come from the
configured chat.

Environment variables:
    TELEGRAM_WEBHOOK_SECRET  Same value passed as secret_token to setWebhook.
"""
import hmac
import html
import logging
import os
from datetime import datetime
from typing import Callable, Optional
from zoneinfo import ZoneInfo

from utils.engagement import search_rows
from utils.firestore_logs import get_drafts, set_draft_status
from utils.reply_suggestions import (
    PostLink,
    fetch_post_text,
    find_post_link,
    note_without_link,
    render_suggestions,
    suggest_replies,
)
from utils.telegram_client import TelegramClient, TelegramError, get_telegram_client

logger = logging.getLogger(__name__)

SECRET_HEADER = "X-Telegram-Bot-Api-Secret-Token"

_ACTIONS = {"posted": "posted", "discard": "discarded"}
_LABELS = {"posted": "✅ Postado", "discarded": "🗑 Descartado"}

HELP_TEXT = (
    "Mande o link de um post do X (ou compartilhe o post com este chat) e eu sugiro 3 respostas "
    "com os dados dos rascunhos de hoje. Para usar um rascunho específico, mande o link como "
    "resposta à mensagem dele. Pode escrever uma nota junto com o link, como o ângulo que você quer."
)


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
    load_drafts: Callable[[], list[dict]] = get_drafts,
    fetch_post: Callable[[PostLink], Optional[str]] = fetch_post_text,
    suggest: Callable[..., list] = suggest_replies,
) -> str:
    """
    Apply one Telegram update. Returns what happened, for logging and tests:
    "posted" | "discarded" | "not_found" | "unauthorized" | "ignored"
    | "help" | "suggested" | "post_unreadable" | "suggestion_failed".
    """
    if update.get("message"):
        return handle_message(
            update["message"], tg or get_telegram_client(), load_drafts, fetch_post, suggest
        )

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
    keyboard = [[{"text": label, "callback_data": "noop"}]]
    if status == "posted":
        # Finding the conversation on X comes after posting, so the search
        # links stay; a discarded draft keeps only its label.
        keyboard += search_rows(message.get("reply_markup"))
    tg.edit_reply_markup(chat_id, message["message_id"], {"inline_keyboard": keyboard})
    tg.answer_callback_query(callback["id"], _LABELS[status])
    return status


def handle_message(
    message: dict,
    tg: TelegramClient,
    load_drafts: Callable[[], list[dict]] = get_drafts,
    fetch_post: Callable[[PostLink], Optional[str]] = fetch_post_text,
    suggest: Callable[..., list] = suggest_replies,
) -> str:
    """Answer a link to a post on X with reply suggestions."""
    chat_id = str((message.get("chat") or {}).get("id", ""))
    if chat_id != tg.chat_id:
        logger.warning("Ignoring message from unexpected chat %s.", chat_id)
        return "unauthorized"

    message_id = message.get("message_id")
    text = message.get("text") or message.get("caption") or ""
    link = find_post_link(text)
    if link is None:
        tg.send_message(HELP_TEXT, reply_to_message_id=message_id)
        return "help"

    try:
        tg.send_chat_action("typing")
    except TelegramError as exc:
        logger.warning("Could not show the typing indicator: %s", exc)
    note = note_without_link(text)
    post_text = fetch_post(link)
    if not post_text and note:
        # oEmbed could not read the post (private, deleted, X unavailable):
        # the text pasted with the link stands in for it.
        post_text, note = note, ""
    if not post_text:
        tg.send_message(
            "Não consegui ler esse post (pode ser privado ou ter sido apagado). "
            "Mande o link de novo com o texto do post colado junto.",
            reply_to_message_id=message_id,
        )
        return "post_unreadable"

    replied = message.get("reply_to_message") or {}
    chosen_draft = replied.get("text") or replied.get("caption") or ""
    try:
        drafts = load_drafts()
        suggestions = suggest(link.handle, post_text, drafts, note=note, chosen_draft=chosen_draft)
    except Exception as exc:
        logger.error("Reply suggestions failed for %s: %s", link.url, exc)
        tg.send_message(
            f"Não consegui gerar as sugestões agora ({html.escape((str(exc) or type(exc).__name__)[:200])}). "
            "Mande o link de novo em instantes.",
            reply_to_message_id=message_id,
        )
        return "suggestion_failed"

    sources = "\n".join([post_text, chosen_draft, note, *(d.get("text", "") for d in drafts)])
    body, keyboard = render_suggestions(link, post_text, suggestions, sources)
    tg.send_message(body, reply_markup=keyboard, reply_to_message_id=message_id)
    return "suggested"
