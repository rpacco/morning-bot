"""
Handles what arrives from the Telegram chat:

* the approval buttons ("✅ Postei" / "🗑 Descartar");
* links to our own posts on X, stored on the draft they were published from
  (only posts with the chart are kept for quoting);
* links to other accounts' posts, answered with reply suggestions that quote
  our related post (utils.reply_suggestions).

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

from utils.engagement import engagement_rows, search_rows
from utils.firestore_logs import get_recent_drafts, save_post_link, set_draft_status, today_utc
from utils.reply_suggestions import (
    EmbeddedPost,
    PostLink,
    fetch_post,
    fetch_post_text,
    find_post_link,
    is_own_post,
    match_draft,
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
    "Depois de postar um rascunho no X, mande aqui o link do seu post: ele fica registrado e é "
    "citado nas respostas sobre o mesmo assunto.\n\n"
    "Para responder a um post de outra conta, mande o link dele (ou compartilhe o post com este "
    "chat) e eu sugiro 3 respostas ligadas ao nosso post sobre o assunto. Para usar um rascunho "
    "específico, mande o link como resposta à mensagem dele. Pode escrever uma nota junto com o "
    "link, como o ângulo que você quer."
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
    load_recent: Callable[[], list[dict]] = get_recent_drafts,
    fetch_post: Callable[[PostLink], Optional[str]] = fetch_post_text,
    suggest: Callable[..., object] = suggest_replies,
    save_link: Callable[[str, str], Optional[dict]] = save_post_link,
    read_own_post: Callable[[PostLink], Optional[EmbeddedPost]] = fetch_post,
) -> str:
    """
    Apply one Telegram update. Returns what happened, for logging and tests:
    "posted" | "discarded" | "not_found" | "unauthorized" | "ignored"
    | "help" | "suggested" | "post_unreadable" | "suggestion_failed"
    | "own_post_registered" | "own_post_without_chart" | "own_post_unmatched"
    | "own_post_unreadable".
    """
    if update.get("message"):
        return handle_message(
            update["message"], tg or get_telegram_client(), load_recent, fetch_post, suggest, save_link,
            now, read_own_post, set_status,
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


def _replied_draft(replied: dict, recent: list[dict]) -> Optional[dict]:
    """The draft whose Telegram message (text or chart) the user replied to."""
    if not replied:
        return None
    for draft in recent:
        if draft.get("telegram_message_id") and draft["telegram_message_id"] == replied.get("message_id"):
            return draft
    caption = replied.get("caption") or ""  # the chart message: "📊 SOURCE · indicator"
    return next((d for d in recent if d.get("indicator") and caption.endswith(d["indicator"])), None)


def _our_posts(recent: list[dict], replied: dict) -> tuple[list[dict], bool]:
    """Our posts the suggestions may build on, and whether the user picked one."""
    draft = _replied_draft(replied, recent)
    if draft is not None:
        return [draft], True
    if replied.get("text"):
        return [{"indicator": "rascunho respondido", "status": "pending", "text": replied["text"]}], True
    today = today_utc()
    posts = [
        d for d in recent
        if d.get("status") == "posted" or (d.get("status") == "pending" and d.get("date") == today)
    ]
    # Linked posts first: they are the ones a reply can quote.
    return sorted(posts, key=lambda d: not d.get("post_url")), False


def handle_message(
    message: dict,
    tg: TelegramClient,
    load_recent: Callable[[], list[dict]] = get_recent_drafts,
    fetch_post: Callable[[PostLink], Optional[str]] = fetch_post_text,
    suggest: Callable[..., object] = suggest_replies,
    save_link: Callable[[str, str], Optional[dict]] = save_post_link,
    now: Optional[datetime] = None,
    read_own_post: Callable[[PostLink], Optional[EmbeddedPost]] = fetch_post,
    set_status: Callable[[str, str], Optional[dict]] = set_draft_status,
) -> str:
    """Store a link to our own post, or answer another account's post with reply suggestions."""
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

    replied = message.get("reply_to_message") or {}
    if is_own_post(link):
        return _register_own_post(link, replied, message_id, tg, load_recent, read_own_post, save_link, set_status, now)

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

    try:
        our_posts, chosen = _our_posts(load_recent(), replied)
        suggestions = suggest(link.handle, post_text, our_posts, note=note, chosen=chosen)
    except Exception as exc:
        logger.error("Reply suggestions failed for %s: %s", link.url, exc)
        tg.send_message(
            f"Não consegui gerar as sugestões agora ({html.escape((str(exc) or type(exc).__name__)[:200])}). "
            "Mande o link de novo em instantes.",
            reply_to_message_id=message_id,
        )
        return "suggestion_failed"

    sources = "\n".join([post_text, note, *(p.get("text", "") for p in our_posts)])
    body, keyboard = render_suggestions(link, post_text, suggestions, sources)
    tg.send_message(body, reply_markup=keyboard, reply_to_message_id=message_id)
    return "suggested"


def _register_own_post(
    link: PostLink,
    replied: dict,
    message_id: Optional[int],
    tg: TelegramClient,
    load_recent: Callable[[], list[dict]],
    read_own_post: Callable[[PostLink], Optional[EmbeddedPost]],
    save_link: Callable[[str, str], Optional[dict]],
    set_status: Callable[[str, str], Optional[dict]],
    now: Optional[datetime],
) -> str:
    """
    Mark the draft our post came from as posted, and store the post's link
    for quoting only if the post carries an image (the chart).
    """
    post = read_own_post(link)
    if post is None:
        tg.send_message(
            "Não consegui abrir o seu post pelo X (privado, apagado ou o X fora do ar). "
            "Mande o link de novo em instantes.",
            reply_to_message_id=message_id,
        )
        return "own_post_unreadable"

    recent = load_recent()
    draft = _replied_draft(replied, recent)
    if draft is None and post.text:
        draft = match_draft(post.text, recent)
    if draft is not None:
        saved = save_link(draft["draft_id"], link.url) if post.has_media else set_status(draft["draft_id"], "posted")
    if draft is None or saved is None:
        tg.send_message(
            "Não achei o rascunho desse post. Mande o link de novo como resposta à mensagem do rascunho.",
            reply_to_message_id=message_id,
        )
        return "own_post_unmatched"

    if draft.get("telegram_message_id"):
        # The same as pressing "✅ Postei" on the draft's message.
        now = now or datetime.now(ZoneInfo("America/Sao_Paulo"))
        keyboard = [[{"text": f"{_LABELS['posted']} · {now:%d/%m %H:%M}", "callback_data": "noop"}]]
        keyboard += engagement_rows(draft["indicator"], draft["date"])
        try:
            tg.edit_reply_markup(tg.chat_id, draft["telegram_message_id"], {"inline_keyboard": keyboard})
        except TelegramError as exc:
            logger.warning("Could not update the draft's buttons: %s", exc)

    what = f"<b>{html.escape(str(draft.get('indicator')))}</b>"
    when = "/".join(reversed((draft.get("date") or "").split("-")))[:5]
    if not post.has_media:
        tg.send_message(
            f"⚠️ Esse post não tem imagem. Marquei o rascunho {what} de {when} como postado, mas ele não "
            "vai ser citado nas respostas, que só citam posts com o gráfico. Para ser citado, poste de "
            "novo com o gráfico e mande o novo link.",
            reply_to_message_id=message_id,
        )
        return "own_post_without_chart"
    tg.send_message(
        f"✅ Post registrado no rascunho {what} de {when}. "
        "As respostas sobre esse assunto nos próximos dias vão citá-lo.",
        reply_to_message_id=message_id,
    )
    return "own_post_registered"
