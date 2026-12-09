"""
Draft delivery (the "Entregador").

Replaces automatic posting on X: each chart + text is reviewed by
utils.post_review, sent to Telegram for manual approval and recorded in
Firestore. A human then posts it by hand on X and presses "✅ Postei" (or
"🗑 Descartar"); utils.telegram_webhook records that choice.
"""
import html
import io
import logging
import re
from typing import Optional, Sequence
from urllib.parse import quote

from utils.engagement import engagement_rows
from utils.firestore_logs import draft_id_for, record_draft, today_utc
from utils.post_review import ReviewResult, review_post_text
from utils.telegram_client import get_telegram_client

logger = logging.getLogger(__name__)

X_COMPOSE_URL = "https://x.com/intent/post?text="


def _slug(value: str) -> str:
    return re.sub(r"[^\w-]+", "_", value, flags=re.ASCII).strip("_") or "grafico"


def render_draft_message(text: str, review: ReviewResult) -> str:
    """HTML body of the Telegram message that carries the approval buttons."""
    parts: list[str] = []
    if review.errors:
        parts.append("⚠️ <b>Revisor: corrija antes de postar</b>")
        parts.extend(f"• {html.escape(e)}" for e in review.errors)
        parts.append("")
    if review.warnings:
        parts.append("ℹ️ <b>Avisos</b>")
        parts.extend(f"• {html.escape(w)}" for w in review.warnings)
        parts.append("")
    parts.append("<b>Texto para o X</b> (toque para copiar):")
    parts.append(f"<pre>{html.escape(text)}</pre>")
    parts.append("")
    parts.append("✍️ Acrescente a sua leitura do dado (1–2 linhas) antes de postar.")
    parts.append(
        "🔗 Poste com o gráfico e depois mande aqui o link do seu post: ele é citado nas respostas "
        "sugeridas para posts de outras contas sobre o mesmo dado."
    )
    return "\n".join(parts)


def draft_keyboard(draft_id: str, text: str, extra_rows: Sequence[list[dict]] = ()) -> dict:
    """
    Inline keyboard: open X's composer with the text, then confirm or discard.
    `extra_rows` (the X search links from utils.engagement) go last.
    """
    return {
        "inline_keyboard": [
            [{"text": "Abrir no X", "url": X_COMPOSE_URL + quote(text, safe="")}],
            [
                {"text": "✅ Postei", "callback_data": f"posted:{draft_id}"},
                {"text": "🗑 Descartar", "callback_data": f"discard:{draft_id}"},
            ],
            *extra_rows,
        ]
    }


def deliver_draft(
    source: str,
    indicator: str,
    text: str,
    image_buffer: io.BytesIO,
    *,
    date: Optional[str] = None,
    notes: Sequence[str] = (),
) -> ReviewResult:
    """
    Send a chart + text to Telegram for manual approval and record it as pending.

    Raises on Telegram failures, so callers count the indicator as an error and
    the next scheduled run tries again (nothing is recorded in that case).

    `notes` are caveats the caller knows about (for example, figures derived
    from rounded data); they are shown with the reviewer's warnings.

    Returns:
        The review result, so callers can log or count problems.
    """
    date = date or today_utc()
    review = review_post_text(text)
    review.warnings.extend(notes)
    draft_id = draft_id_for(source, indicator, date)

    tg = get_telegram_client()
    caption = f"📊 <b>{html.escape(source.upper())}</b> · {html.escape(indicator)}"
    photo = tg.send_photo(image_buffer.getvalue(), filename=f"{_slug(indicator)}.jpg", caption=caption)
    message = tg.send_message(
        render_draft_message(text, review),
        reply_markup=draft_keyboard(draft_id, text, engagement_rows(indicator, date)),
        reply_to_message_id=photo.get("message_id"),
    )

    record_draft(
        source,
        indicator,
        date=date,
        draft_id=draft_id,
        text=text,
        review_errors=review.errors,
        review_warnings=review.warnings,
        telegram_message_id=message.get("message_id"),
    )

    if review.errors:
        logger.warning("Draft %s/%s delivered with review errors: %s", source, indicator, review.errors)
    else:
        logger.info("Draft %s/%s delivered for approval.", source, indicator)
    return review


def deliver_chart_option(
    source: str,
    indicator: str,
    image_buffer: io.BytesIO,
    title: str,
    detail: str = "",
) -> None:
    """
    Send another chart for a draft that was already delivered, so the user can
    post it instead of the main one. It has no buttons and no Firestore record:
    the draft's own message keeps tracking the post.
    """
    line = f"{title}. {detail}".strip()
    caption = (
        f"🔁 <b>Outra opção de gráfico</b> para este post. Frase pronta (toque para copiar):\n"
        f"<code>{html.escape(line)}</code>\n\n"
        # The webhook finds the draft by the end of the caption when this photo is replied to.
        f"📊 <b>{html.escape(source.upper())}</b> · {html.escape(indicator)}"
    )
    get_telegram_client().send_photo(image_buffer.getvalue(), filename=f"{_slug(title)[:60]}.jpg", caption=caption)
    logger.info("Chart option for %s/%s delivered: %s", source, indicator, title)
