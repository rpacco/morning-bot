from datetime import datetime
from unittest.mock import MagicMock

import pytest

from utils.telegram_webhook import handle_update, verify_secret

NOW = datetime(2026, 12, 5, 9, 30)


@pytest.fixture
def tg():
    client = MagicMock()
    client.chat_id = "42"
    return client


def _press(data, chat_id=42):
    return {
        "update_id": 1,
        "callback_query": {
            "id": "cb-1",
            "data": data,
            "message": {"message_id": 11, "chat": {"id": chat_id}},
        },
    }


def test_verify_secret(monkeypatch):
    monkeypatch.delenv("TELEGRAM_WEBHOOK_SECRET", raising=False)
    assert not verify_secret("anything")  # fails closed without configuration

    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "s3cret")
    assert verify_secret("s3cret")
    assert not verify_secret("wrong")
    assert not verify_secret(None)


def test_posted_button_records_status_and_updates_message(tg):
    set_status = MagicMock(return_value={"source": "bcb"})

    outcome = handle_update(_press("posted:abc123"), tg=tg, set_status=set_status, now=NOW)

    assert outcome == "posted"
    set_status.assert_called_once_with("abc123", "posted")
    chat_id, message_id, markup = tg.edit_reply_markup.call_args.args
    assert (chat_id, message_id) == ("42", 11)
    assert markup["inline_keyboard"][0][0]["text"] == "✅ Postado · 05/12 09:30"
    tg.answer_callback_query.assert_called_once_with("cb-1", "✅ Postado")


def test_discard_button(tg):
    set_status = MagicMock(return_value={"source": "bcb"})
    assert handle_update(_press("discard:abc123"), tg=tg, set_status=set_status, now=NOW) == "discarded"
    set_status.assert_called_once_with("abc123", "discarded")


def test_press_from_other_chat_is_rejected(tg):
    set_status = MagicMock()
    assert handle_update(_press("posted:abc123", chat_id=999), tg=tg, set_status=set_status) == "unauthorized"
    set_status.assert_not_called()


def test_unknown_draft(tg):
    set_status = MagicMock(return_value=None)
    assert handle_update(_press("posted:missing"), tg=tg, set_status=set_status) == "not_found"
    tg.edit_reply_markup.assert_not_called()


@pytest.mark.parametrize("data", ["noop", "posted:", "other:abc"])
def test_noop_and_malformed_presses_are_ignored(tg, data):
    set_status = MagicMock()
    assert handle_update(_press(data), tg=tg, set_status=set_status) == "ignored"
    set_status.assert_not_called()
    tg.answer_callback_query.assert_called_once()


def test_non_callback_updates_are_ignored(tg):
    assert handle_update({"update_id": 2, "message": {"text": "oi"}}, tg=tg) == "ignored"


def test_cloud_function_rejects_missing_secret(monkeypatch):
    import main

    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "s3cret")
    request = MagicMock()
    request.headers = {}
    assert main.telegram_webhook(request) == ("forbidden", 403)

    request.headers = {"X-Telegram-Bot-Api-Secret-Token": "s3cret"}
    request.get_json.return_value = {"update_id": 3}
    assert main.telegram_webhook(request) == ("ok", 200)
