from datetime import date, datetime, timedelta
from unittest.mock import MagicMock

import pytest

from utils.firestore_logs import today_utc
from utils.reply_suggestions import EmbeddedPost, PostLink, ReplySuggestion, Suggestions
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
OWN = "https://x.com/EconDataViz/status/2129000000000000009?s=20"
TODAY = today_utc()
OLD = (date.fromisoformat(TODAY) - timedelta(days=3)).isoformat()

PIB = {"draft_id": "d-pib", "indicator": "Produto Interno Bruto- PIB", "date": OLD, "status": "posted",
       "text": "PIB do 3º tri: -0,4% frente ao 2º tri", "post_url": None, "telegram_message_id": 30}
IPCA = {"draft_id": "d-ipca", "indicator": "Inflação: IPCA-15", "date": TODAY, "status": "pending",
        "text": "IPCA-15 de novembro: +0,20% no mês", "post_url": None, "telegram_message_id": 40}
LINKED = {"draft_id": "d-ibc", "indicator": "IBC-Br", "date": OLD, "status": "posted",
          "text": "IBC-Br de setembro: +0,1%", "post_url": "https://x.com/EconDataViz/status/1", "telegram_message_id": 20}
DISCARDED = dict(IPCA, draft_id="d-x", status="discarded", telegram_message_id=50)
OLD_PENDING = dict(IPCA, draft_id="d-y", date=OLD, telegram_message_id=60)
RECENT = [IPCA, PIB, LINKED, DISCARDED, OLD_PENDING]


def _message(text, chat_id=42, reply_to=None):
    message = {"message_id": 7, "chat": {"id": chat_id}, "text": text}
    if reply_to is not None:
        message["reply_to_message"] = reply_to
    return {"update_id": 5, "message": message}


def _deps(post_text="Economia encolhe 0,4%", suggestions=None, error=None, own=None):
    suggest = MagicMock(
        return_value=suggestions
        or Suggestions([ReplySuggestion(angle=f"ângulo {i}", text=f"resposta {i}") for i in (1, 2, 3)], "m:free"),
        side_effect=error,
    )
    return {
        "load_recent": MagicMock(return_value=RECENT),
        "fetch_post": MagicMock(return_value=post_text),
        "suggest": suggest,
        "save_link": MagicMock(return_value={"status": "pending"}),
        "set_status": MagicMock(return_value={"status": "pending"}),
        "read_own_post": MagicMock(return_value=own),
    }


def test_post_link_gets_suggestions_built_on_our_recent_posts(tg):
    deps = _deps()

    assert handle_update(_message(POST), tg=tg, **deps) == "suggested"

    deps["fetch_post"].assert_called_once_with(PostLink("g1", "1865000000000000001"))
    # Posted ones and today's pending draft, linked posts first; no discarded or stale drafts.
    deps["suggest"].assert_called_once_with("g1", "Economia encolhe 0,4%", [LINKED, IPCA, PIB], note="", chosen=False)
    deps["save_link"].assert_not_called()
    tg.send_chat_action.assert_called_once_with("typing")
    body = tg.send_message.call_args.args[0]
    kwargs = tg.send_message.call_args.kwargs
    assert "Respostas para @g1" in body
    assert "Modelo: m:free" in body
    assert kwargs["reply_to_message_id"] == 7
    assert len(kwargs["reply_markup"]["inline_keyboard"][0]) == 3


@pytest.mark.parametrize(
    "reply_to",
    [
        {"message_id": 30, "text": "Texto para o X: PIB do 3º tri ..."},  # the draft's text message
        {"message_id": 29, "caption": "📊 IBGE · Produto Interno Bruto- PIB"},  # its chart
    ],
)
def test_link_sent_as_a_reply_to_a_draft_uses_that_draft_and_the_note(tg, reply_to):
    deps = _deps()

    handle_update(_message(f"foco no consumo {POST}", reply_to=reply_to), tg=tg, **deps)

    deps["suggest"].assert_called_once_with("g1", "Economia encolhe 0,4%", [PIB], note="foco no consumo", chosen=True)


def test_reply_to_an_unknown_message_uses_its_text(tg):
    deps = _deps()

    handle_update(_message(POST, reply_to={"message_id": 99, "text": "PIB +0,4%"}), tg=tg, **deps)

    our_posts = deps["suggest"].call_args.args[2]
    assert our_posts == [{"indicator": "rascunho respondido", "status": "pending", "text": "PIB +0,4%"}]
    assert deps["suggest"].call_args.kwargs["chosen"] is True


def test_unreadable_post_falls_back_to_the_pasted_text(tg):
    deps = _deps(post_text=None)

    assert handle_update(_message(f"{POST} IPCA-15 desacelera para 0,20%"), tg=tg, **deps) == "suggested"
    assert deps["suggest"].call_args.args[:2] == ("g1", "IPCA-15 desacelera para 0,20%")
    assert deps["suggest"].call_args.kwargs["note"] == ""


def test_unreadable_post_without_pasted_text(tg):
    deps = _deps(post_text=None)

    assert handle_update(_message(POST), tg=tg, **deps) == "post_unreadable"
    deps["suggest"].assert_not_called()
    assert "Não consegui ler esse post" in tg.send_message.call_args.args[0]


def test_suggestion_failure_is_reported_in_the_chat(tg):
    deps = _deps(error=RuntimeError("falta configurar OPENROUTER_API_KEY"))

    assert handle_update(_message(POST), tg=tg, **deps) == "suggestion_failed"
    assert "falta configurar OPENROUTER_API_KEY" in tg.send_message.call_args.args[0]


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


def test_figures_missing_from_our_posts_are_flagged(tg):
    made_up = Suggestions([ReplySuggestion(angle="a", text="IPCA-15 de 0,20%, em 12 meses 9,9%")], "m:free")

    handle_update(_message(POST), tg=tg, **_deps(suggestions=made_up))

    body = tg.send_message.call_args.args[0]
    assert "⚠️ Não achei nos nossos posts nem no post original: 9,9%" in body
    assert "0,20" not in body.split("Não achei")[1]


# ------------------------------------------------------------ our own posts

IPCA_POST = EmbeddedPost("IPCA-15 de novembro: +0,20% no mês\n\nAlimentos aliviaram.", has_media=True)
OWN_URL = "https://x.com/EconDataViz/status/2129000000000000009"


def test_link_to_our_post_with_the_chart_is_stored_on_the_matching_draft(tg):
    deps = _deps(own=IPCA_POST)

    assert handle_update(_message(OWN), tg=tg, **deps, now=NOW) == "own_post_registered"

    deps["read_own_post"].assert_called_once_with(PostLink("EconDataViz", "2129000000000000009"))
    deps["save_link"].assert_called_once_with("d-ipca", OWN_URL)
    deps["set_status"].assert_not_called()
    deps["suggest"].assert_not_called()
    chat_id, message_id, markup = tg.edit_reply_markup.call_args.args
    assert (chat_id, message_id) == ("42", 40)
    rows = markup["inline_keyboard"]
    assert rows[0][0]["text"] == "✅ Postado · 05/12 09:30"
    assert rows[1][0]["text"] == "🔥 Repercussão hoje"
    assert "Post registrado no rascunho <b>Inflação: IPCA-15</b>" in tg.send_message.call_args.args[0]


def test_our_post_without_an_image_is_marked_posted_but_not_kept_for_quoting(tg):
    deps = _deps(own=EmbeddedPost(IPCA_POST.text, has_media=False))

    assert handle_update(_message(OWN), tg=tg, **deps, now=NOW) == "own_post_without_chart"

    deps["save_link"].assert_not_called()
    deps["set_status"].assert_called_once_with("d-ipca", "posted")
    assert tg.edit_reply_markup.call_args.args[2]["inline_keyboard"][0][0]["text"] == "✅ Postado · 05/12 09:30"
    assert "Esse post não tem imagem" in tg.send_message.call_args.args[0]


def test_link_to_our_post_sent_as_a_reply_to_its_draft(tg):
    deps = _deps(own=EmbeddedPost("texto editado à mão", has_media=True))

    update = _message(OWN, reply_to={"message_id": 30, "text": "Texto para o X: ..."})
    assert handle_update(update, tg=tg, **deps, now=NOW) == "own_post_registered"

    deps["save_link"].assert_called_once_with("d-pib", OWN_URL)


def test_link_to_our_post_without_a_matching_draft(tg):
    deps = _deps(own=EmbeddedPost("Bom dia! Hoje tem Copom.", has_media=True))

    assert handle_update(_message(OWN), tg=tg, **deps) == "own_post_unmatched"
    deps["save_link"].assert_not_called()
    tg.edit_reply_markup.assert_not_called()
    assert "Não achei o rascunho desse post" in tg.send_message.call_args.args[0]


def test_our_post_that_cannot_be_read(tg):
    deps = _deps(own=None)

    assert handle_update(_message(OWN), tg=tg, **deps) == "own_post_unreadable"
    deps["load_recent"].assert_not_called()
    deps["save_link"].assert_not_called()
    assert "Não consegui abrir o seu post" in tg.send_message.call_args.args[0]
