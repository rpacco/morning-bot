import json

import httpx
import pytest

from utils.telegram_client import TelegramClient, TelegramError

TOKEN = "123456:SECRET-TOKEN"


def _client(handler):
    return TelegramClient(token=TOKEN, chat_id="42", http=httpx.Client(transport=httpx.MockTransport(handler)))


def test_send_message_payload():
    seen = {}

    def handler(request):
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 7}})

    result = _client(handler).send_message("<b>oi</b>", reply_markup={"inline_keyboard": []}, reply_to_message_id=5)

    assert result == {"message_id": 7}
    assert seen["path"] == f"/bot{TOKEN}/sendMessage"
    assert seen["body"]["chat_id"] == "42"
    assert seen["body"]["parse_mode"] == "HTML"
    assert seen["body"]["reply_parameters"] == {"message_id": 5}


def test_send_photo_is_multipart_with_json_fields():
    seen = {}

    def handler(request):
        seen["content_type"] = request.headers["content-type"]
        seen["content"] = request.content
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 8}})

    _client(handler).send_photo(b"\xff\xd8jpeg", filename="ipca.jpg", caption="📊 IBGE")

    assert seen["content_type"].startswith("multipart/form-data")
    assert b'filename="ipca.jpg"' in seen["content"]
    assert "📊 IBGE".encode() in seen["content"]


def test_api_error_is_raised_without_token():
    def handler(request):
        return httpx.Response(400, json={"ok": False, "description": "Bad Request: chat not found"})

    with pytest.raises(TelegramError) as exc:
        _client(handler).send_message("oi")
    assert "chat not found" in str(exc.value)
    assert TOKEN not in str(exc.value)


def test_network_error_is_raised_without_token():
    def handler(request):
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(TelegramError) as exc:
        _client(handler).send_message("oi")
    assert TOKEN not in str(exc.value)
    assert exc.value.__cause__ is None  # the original error (with the URL) is not chained
