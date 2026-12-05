from datetime import datetime
from unittest.mock import MagicMock

import pytest

from utils.reply_suggestions import PostLink, ReplySuggestion, Suggestions
from utils.telegram_webhook import HELP_TEXT, handle_update, verify_secret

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


def test_updates_without_a_message_or_button_are_ignored(tg):
    assert handle_update({"update_id": 2, "edited_message": {"text": "oi"}}, tg=tg) == "ignored"


def test_cloud_function_rejects_missing_secret(monkeypatch):
    import main

    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "s3cret")
    request = MagicMock()
    request.headers = {}
    assert main.telegram_webhook(request) == ("forbidden", 403)

    request.headers = {"X-Telegram-Bot-Api-Secret-Token": "s3cret"}
    request.get_json.return_value = {"update_id": 3}
    assert main.telegram_webhook(request) == ("ok", 200)


def _press_with_keyboard(data):
    update = _press(data)
    update["callback_query"]["message"]["reply_markup"] = {
        "inline_keyboard": [
            [{"text": "Abrir no X", "url": "https://x.com/intent/post?text=oi"}],
            [{"text": "✅ Postei", "callback_data": "posted:abc123"}],
            [{"text": "🔥 Repercussão hoje", "url": "https://x.com/search?q=IPCA&f=top"}],
        ]
    }
    return update


def test_posted_keeps_the_x_search_buttons(tg):
    set_status = MagicMock(return_value={"source": "bcb"})

    handle_update(_press_with_keyboard("posted:abc123"), tg=tg, set_status=set_status, now=NOW)

    rows = tg.edit_reply_markup.call_args.args[2]["inline_keyboard"]
    assert [row[0]["text"] for row in rows] == ["✅ Postado · 05/12 09:30", "🔥 Repercussão hoje"]


def test_discarded_drops_the_x_search_buttons(tg):
    set_status = MagicMock(return_value={"source": "bcb"})

    handle_update(_press_with_keyboard("discard:abc123"), tg=tg, set_status=set_status, now=NOW)

    rows = tg.edit_reply_markup.call_args.args[2]["inline_keyboard"]
    assert [row[0]["text"] for row in rows] == ["🗑 Descartado · 05/12 09:30"]


# ---------------------------------------------------------- reply suggestions

POST = "https://x.com/g1/status/1865000000000000001?s=46"
DRAFTS = [{"indicator": "Inflação: IPCA-15", "text": "IPCA-15: +0,20%", "status": "posted"}]


def _message(text, chat_id=42, reply_to=None):
    message = {"message_id": 7, "chat": {"id": chat_id}, "text": text}
    if reply_to is not None:
        message["reply_to_message"] = reply_to
    return {"update_id": 5, "message": message}


def _deps(post_text="IPCA-15 sobe 0,20%", suggestions=None, error=None):
    suggest = MagicMock(
        return_value=suggestions
        or Suggestions([ReplySuggestion(angle=f"ângulo {i}", text=f"resposta {i}") for i in (1, 2, 3)], "m:free"),
        side_effect=error,
    )
    return {
        "load_drafts": MagicMock(return_value=DRAFTS),
        "fetch_post": MagicMock(return_value=post_text),
        "suggest": suggest,
    }


def test_post_link_gets_three_reply_suggestions(tg):
    deps = _deps()

    assert handle_update(_message(POST), tg=tg, **deps) == "suggested"

    deps["fetch_post"].assert_called_once_with(PostLink("g1", "1865000000000000001"))
    deps["suggest"].assert_called_once_with("g1", "IPCA-15 sobe 0,20%", DRAFTS, note="", chosen_draft="")
    tg.send_chat_action.assert_called_once_with("typing")
    body = tg.send_message.call_args.args[0]
    kwargs = tg.send_message.call_args.kwargs
    assert "Respostas para @g1" in body
    assert "Modelo: m:free" in body
    assert kwargs["reply_to_message_id"] == 7
    assert len(kwargs["reply_markup"]["inline_keyboard"][0]) == 3


def test_link_sent_as_a_reply_to_a_draft_uses_that_draft_and_the_note(tg):
    deps = _deps()
    update = _message(f"foco em alimentos {POST}", reply_to={"message_id": 3, "text": "Texto para o X: PIB +0,4%"})

    handle_update(update, tg=tg, **deps)

    deps["suggest"].assert_called_once_with(
        "g1", "IPCA-15 sobe 0,20%", DRAFTS, note="foco em alimentos", chosen_draft="Texto para o X: PIB +0,4%"
    )


def test_unreadable_post_falls_back_to_the_pasted_text(tg):
    deps = _deps(post_text=None)

    assert handle_update(_message(f"{POST} IPCA-15 desacelera para 0,20%"), tg=tg, **deps) == "suggested"
    deps["suggest"].assert_called_once_with("g1", "IPCA-15 desacelera para 0,20%", DRAFTS, note="", chosen_draft="")


def test_unreadable_post_without_pasted_text(tg):
    deps = _deps(post_text=None)

    assert handle_update(_message(POST), tg=tg, **deps) == "post_unreadable"
    deps["suggest"].assert_not_called()
    assert "Não consegui ler esse post" in tg.send_message.call_args.args[0]


def test_suggestion_failure_is_reported_in_the_chat(tg):
    deps = _deps(error=RuntimeError("falta configurar ANTHROPIC_API_KEY"))

    assert handle_update(_message(POST), tg=tg, **deps) == "suggestion_failed"
    assert "falta configurar ANTHROPIC_API_KEY" in tg.send_message.call_args.args[0]


def test_message_without_link_gets_the_help_text(tg):
    deps = _deps()

    assert handle_update(_message("oi"), tg=tg, **deps) == "help"
    tg.send_message.assert_called_once_with(HELP_TEXT, reply_to_message_id=7)
    deps["fetch_post"].assert_not_called()


def test_message_from_other_chat_is_ignored(tg):
    deps = _deps()

    assert handle_update(_message(POST, chat_id=999), tg=tg, **deps) == "unauthorized"
    tg.send_message.assert_not_called()
    deps["fetch_post"].assert_not_called()


def test_figures_missing_from_the_drafts_are_flagged(tg):
    made_up = Suggestions([ReplySuggestion(angle="a", text="IPCA-15 de 0,20%, em 12 meses 9,9%")], "m:free")

    handle_update(_message(POST), tg=tg, **_deps(suggestions=made_up))

    body = tg.send_message.call_args.args[0]
    assert "⚠️ Não achei nos rascunhos nem no post: 9,9%" in body
    assert "0,20" not in body.split("Não achei")[1]
