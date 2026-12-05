"""
Telegram Bot API client used to deliver post drafts for manual approval.

Nothing is published on X automatically anymore: every chart + text is sent to
one private Telegram chat, a human posts it by hand on X, and taps a button so
the draft's status is recorded in Firestore (see utils/delivery.py and
utils/telegram_webhook.py).

Environment variables:
    TELEGRAM_BOT_TOKEN  Token issued by @BotFather.
    TELEGRAM_CHAT_ID    The only chat that receives drafts and may press buttons.
"""
import json
import logging
import os
from typing import Any, Optional

import httpx

logger = logging.getLogger(__name__)

_API_BASE = "https://api.telegram.org"


class TelegramError(RuntimeError):
    """Raised when a Telegram Bot API call fails.

    The message never contains the request URL, because the URL embeds the bot
    token and error messages end up in Cloud Logging.
    """


class TelegramClient:
    """Minimal synchronous wrapper around the few Bot API methods the bot uses."""

    def __init__(
        self,
        token: Optional[str] = None,
        chat_id: Optional[str] = None,
        http: Optional[httpx.Client] = None,
    ) -> None:
        self._token = token or os.environ["TELEGRAM_BOT_TOKEN"]
        self.chat_id = str(chat_id or os.environ["TELEGRAM_CHAT_ID"])
        self._http = http or httpx.Client(timeout=30.0)

    # ------------------------------------------------------------------ core
    def _call(
        self,
        method: str,
        payload: Optional[dict[str, Any]] = None,
        files: Optional[dict[str, Any]] = None,
    ) -> Any:
        url = f"{_API_BASE}/bot{self._token}/{method}"
        payload = payload or {}
        try:
            if files:
                # Multipart requests need nested objects serialized as JSON strings.
                data = {
                    k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v
                    for k, v in payload.items()
                }
                response = self._http.post(url, data=data, files=files)
            else:
                response = self._http.post(url, json=payload)
        except httpx.HTTPError as exc:
            raise TelegramError(f"{method} failed: {type(exc).__name__}") from None

        try:
            body = response.json()
        except ValueError:
            raise TelegramError(f"{method} failed: HTTP {response.status_code}") from None

        if not body.get("ok"):
            raise TelegramError(
                f"{method} failed: HTTP {response.status_code} - {body.get('description', 'unknown error')}"
            )
        return body["result"]

    # --------------------------------------------------------------- sending
    def send_photo(
        self,
        image: bytes,
        filename: str,
        caption: Optional[str] = None,
        parse_mode: str = "HTML",
    ) -> dict:
        payload: dict[str, Any] = {"chat_id": self.chat_id}
        if caption:
            payload["caption"] = caption
            payload["parse_mode"] = parse_mode
        return self._call("sendPhoto", payload, files={"photo": (filename, image)})

    def send_message(
        self,
        text: str,
        parse_mode: str = "HTML",
        reply_markup: Optional[dict] = None,
        reply_to_message_id: Optional[int] = None,
    ) -> dict:
        payload: dict[str, Any] = {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": parse_mode,
            "link_preview_options": {"is_disabled": True},
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        if reply_to_message_id:
            payload["reply_parameters"] = {"message_id": reply_to_message_id}
        return self._call("sendMessage", payload)

    def send_chat_action(self, action: str = "typing") -> None:
        """Shows "typing…" in the chat while a slow answer is prepared."""
        self._call("sendChatAction", {"chat_id": self.chat_id, "action": action})

    # ----------------------------------------------------------- callbacks
    def answer_callback_query(self, callback_query_id: str, text: Optional[str] = None) -> None:
        payload: dict[str, Any] = {"callback_query_id": callback_query_id}
        if text:
            payload["text"] = text
        self._call("answerCallbackQuery", payload)

    def edit_reply_markup(self, chat_id: str, message_id: int, reply_markup: dict) -> None:
        self._call(
            "editMessageReplyMarkup",
            {"chat_id": chat_id, "message_id": message_id, "reply_markup": reply_markup},
        )

    # ----------------------------------------------------------------- setup
    def get_updates(self) -> list[dict]:
        return self._call("getUpdates", {"allowed_updates": ["message"]})

    def set_webhook(self, url: str, secret_token: str) -> None:
        self._call(
            "setWebhook",
            {
                "url": url,
                "secret_token": secret_token,
                # Buttons, and the post links sent for reply suggestions.
                "allowed_updates": ["callback_query", "message"],
                "drop_pending_updates": True,
            },
        )

    def delete_webhook(self) -> None:
        self._call("deleteWebhook", {"drop_pending_updates": False})

    def get_webhook_info(self) -> dict:
        return self._call("getWebhookInfo")


_client: Optional[TelegramClient] = None


def get_telegram_client() -> TelegramClient:
    """Return the shared TelegramClient instance (lazy singleton)."""
    global _client
    if _client is None:
        _client = TelegramClient()
    return _client
