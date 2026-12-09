import io
import re
from unittest.mock import MagicMock, patch
from urllib.parse import unquote

import pytest

from utils.delivery import X_COMPOSE_URL, deliver_chart_option, deliver_draft
from utils.firestore_logs import draft_id_for


@pytest.fixture
def tg():
    client = MagicMock()
    client.send_photo.return_value = {"message_id": 10}
    client.send_message.return_value = {"message_id": 11}
    with patch("utils.delivery.get_telegram_client", return_value=client):
        yield client


@patch("utils.delivery.record_draft")
def test_delivers_photo_text_and_buttons(mock_record, tg):
    text = "Taxas de Juros <SFN>: 32.96% & subindo\nFonte: @BancoCentralBR"
    review = deliver_draft("bcb", "Taxas de Juros - Créditos do SFN", text, io.BytesIO(b"jpg-bytes"), date="2026-12-05")

    assert review.ok

    photo_args = tg.send_photo.call_args
    assert photo_args.args[0] == b"jpg-bytes"
    assert photo_args.kwargs["filename"].endswith(".jpg")

    message_args = tg.send_message.call_args
    body = message_args.args[0]
    assert "&lt;SFN&gt;" in body and "&amp; subindo" in body  # HTML-escaped
    assert "Revisor" not in body
    assert message_args.kwargs["reply_to_message_id"] == 10

    draft_id = draft_id_for("bcb", "Taxas de Juros - Créditos do SFN", "2026-12-05")
    keyboard = message_args.kwargs["reply_markup"]["inline_keyboard"]
    compose_url = keyboard[0][0]["url"]
    assert compose_url.startswith(X_COMPOSE_URL)
    assert unquote(compose_url[len(X_COMPOSE_URL):]) == text
    callbacks = [b["callback_data"] for b in keyboard[1]]
    assert callbacks == [f"posted:{draft_id}", f"discard:{draft_id}"]
    assert all(len(c.encode()) <= 64 for c in callbacks)  # Telegram limit

    mock_record.assert_called_once()
    kwargs = mock_record.call_args.kwargs
    assert mock_record.call_args.args == ("bcb", "Taxas de Juros - Créditos do SFN")
    assert kwargs["draft_id"] == draft_id
    assert kwargs["telegram_message_id"] == 11
    assert kwargs["review_errors"] == []


@patch("utils.delivery.record_draft")
def test_review_errors_are_shown_and_recorded(mock_record, tg):
    review = deliver_draft("bcb", "Créditos do Sistema Financeiro", "Valor Total: nan Bi", io.BytesIO(b"x"), date="2026-12-05")

    assert not review.ok
    assert "Revisor" in tg.send_message.call_args.args[0]
    assert mock_record.call_args.kwargs["review_errors"] == review.errors


@patch("utils.delivery.record_draft")
def test_caller_notes_are_shown_as_warnings(mock_record, tg):
    review = deliver_draft("fgv", "IGP-M", "IGP-M: +1.24%", io.BytesIO(b"x"), date="2026-12-05", notes=["Confira o 12 meses"])

    assert review.ok
    assert "Confira o 12 meses" in tg.send_message.call_args.args[0]
    assert mock_record.call_args.kwargs["review_warnings"] == ["Confira o 12 meses"]


@patch("utils.delivery.record_draft")
def test_nothing_is_recorded_when_telegram_fails(mock_record, tg):
    tg.send_message.side_effect = RuntimeError("telegram down")

    with pytest.raises(RuntimeError):
        deliver_draft("ibge", "Inflação: IPCA", "texto", io.BytesIO(b"x"), date="2026-12-05")

    mock_record.assert_not_called()


def test_draft_id_is_short_and_stable():
    a = draft_id_for("fgv", "IGP-M e os componentes: IPA-M e IPC-M", "2026-12-05")
    assert a == draft_id_for("fgv", "IGP-M e os componentes: IPA-M e IPC-M", "2026-12-05")
    assert len(a) == 16
    assert a != draft_id_for("fgv", "IGP-M e os componentes: IPA-M e IPC-M", "2026-12-06")


def test_firestore_ids_never_contain_a_slash():
    from utils.firestore_logs import _doc_id

    assert "/" not in _doc_id("teste", "Teste 05/12 10:30", "2026-12-05")
    # names without a slash keep the same ID as before
    assert _doc_id("ibge", "Inflação: IPCA", "2026-12-05") == "2026-12-05_ibge_Inflação: IPCA"


@patch("utils.engagement.load_watchlist", return_value=["conta_um"])
@patch("utils.delivery.record_draft")
def test_draft_ends_with_the_x_search_buttons(mock_record, mock_watchlist, tg):
    deliver_draft("ibge", "Inflação: IPCA-15", "IPCA-15: +0.20%", io.BytesIO(b"x"), date="2026-12-05")

    keyboard = tg.send_message.call_args.kwargs["reply_markup"]["inline_keyboard"]
    assert keyboard[0][0]["text"] == "Abrir no X"
    assert [row[0]["text"] for row in keyboard[2:]] == [
        "🔥 Repercussão hoje",
        "🔎 Contas da lista",
        "📣 Perfis de notícia",
    ]
    assert all("since%3A2026-12-05" in row[0]["url"] for row in keyboard[2:])


def test_chart_option_carries_the_phrase_and_leads_back_to_the_draft(tg):
    from utils.telegram_webhook import _replied_draft

    deliver_chart_option(
        "ibge", "Inflação: IPCA", io.BytesIO(b"opcao"), "IPCA em 12 meses sobe a 4,95%", "Em setembro de 2025, estava em 5,17%."
    )

    assert tg.send_photo.call_args.args[0] == b"opcao"
    caption = tg.send_photo.call_args.kwargs["caption"]
    assert "<code>IPCA em 12 meses sobe a 4,95%. Em setembro de 2025, estava em 5,17%.</code>" in caption
    tg.send_message.assert_not_called()  # the draft's message keeps the buttons

    # Telegram gives the caption back without the HTML tags.
    plain = re.sub(r"</?\w+>", "", caption)
    draft = {"indicator": "Inflação: IPCA", "telegram_message_id": 11}
    other = {"indicator": "Inflação: IPCA-15", "telegram_message_id": 12}
    assert _replied_draft({"message_id": 13, "caption": plain}, [other, draft]) is draft
