import json
from types import SimpleNamespace
from unittest.mock import MagicMock
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

import utils.reply_suggestions as rs
from utils.reply_suggestions import (
    CLAUDE_MODEL,
    EmbeddedPost,
    FREE_ROUTER,
    MAX_REPLY_CHARS,
    OEMBED_URL,
    OPENROUTER_MODELS_URL,
    OPENROUTER_URL,
    PREFERRED_FREE_MODELS,
    PostLink,
    ReplySuggestion,
    ReplySuggestions,
    SuggestionError,
    Suggestions,
    LINK_CHARS,
    build_prompt,
    fetch_post,
    fetch_post_text,
    find_post_link,
    is_own_post,
    match_draft,
    note_without_link,
    openrouter_models,
    parse_answer,
    related_post,
    render_suggestions,
    reply_url,
    suggest_replies,
    unverified_figures,
)

LINK = PostLink("g1", "1865000000000000001")


@pytest.fixture(autouse=True)
def no_keys(monkeypatch):
    for name in ("OPENROUTER_API_KEY", "ANTHROPIC_API_KEY", "OPENROUTER_MODELS", "X_HANDLE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(rs, "_free_models_cache", (0.0, set()))


@pytest.mark.parametrize(
    "text",
    [
        "https://x.com/g1/status/1865000000000000001",
        "https://twitter.com/g1/status/1865000000000000001?s=46&t=abc",
        "olha esse https://mobile.x.com/g1/status/1865000000000000001 foco em serviços",
        "https://www.x.com/g1/statuses/1865000000000000001",
    ],
)
def test_find_post_link(text):
    assert find_post_link(text) == LINK
    assert LINK.url == "https://x.com/g1/status/1865000000000000001"


@pytest.mark.parametrize("text", ["", "oi", "https://x.com/g1", "https://example.com/g1/status/1"])
def test_messages_without_a_post_link(text):
    assert find_post_link(text) is None


def test_note_without_link():
    assert note_without_link("foco em serviços https://x.com/g1/status/1?s=46 ") == "foco em serviços"
    assert note_without_link("https://x.com/g1/status/1") == ""


def _oembed_client(status=200, body=None):
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url).startswith(OEMBED_URL)
        assert request.url.params["url"] == LINK.url
        return httpx.Response(status, json=body or {})

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_fetch_post_text_reads_the_embed():
    embed = (
        '<blockquote class="twitter-tweet"><p lang="pt" dir="ltr">IPCA-15 sobe 0,20% em novembro'
        '<br>Alimentos puxam a alta <a href="https://t.co/abc">pic.x.com/xyz</a></p>'
        '&mdash; g1 (@g1) <a href="https://x.com/g1/status/1">December 5, 2026</a></blockquote>'
    )
    text = fetch_post_text(LINK, http=_oembed_client(body={"html": embed}))
    assert text == "IPCA-15 sobe 0,20% em novembro\nAlimentos puxam a alta"


def test_fetch_post_tells_whether_the_post_has_an_image():
    with_chart = (
        '<blockquote><p lang="pt">Taxas de Juros, referência 02/2026<br><br>Fonte: '
        '<a href="https://x.com/BancoCentralBR">@BancoCentralBR</a> '
        '<a href="https://t.co/wkMnNoDVJR">pic.twitter.com/wkMnNoDVJR</a></p>&mdash; EconDataViz</blockquote>'
    )
    post = fetch_post(LINK, http=_oembed_client(body={"html": with_chart}))
    assert post == EmbeddedPost("Taxas de Juros, referência 02/2026\n\nFonte: @BancoCentralBR", has_media=True)

    text_only = '<blockquote><p lang="pt">Só texto, sem gráfico</p>&mdash; EconDataViz</blockquote>'
    assert fetch_post(LINK, http=_oembed_client(body={"html": text_only})).has_media is False


def test_fetch_post_text_returns_none_when_the_post_cannot_be_read():
    assert fetch_post_text(LINK, http=_oembed_client(status=404)) is None
    assert fetch_post_text(LINK, http=_oembed_client(body={"html": "<div></div>"})) is None


OUR_PIB = {
    "draft_id": "d-pib", "indicator": "Produto Interno Bruto- PIB", "date": "2026-12-02", "status": "posted",
    "text": "PIB do 3º tri/2026: -0,4% frente ao 2º tri. Em 4 trimestres, +2,0%.",
    "post_url": "https://x.com/EconDataViz/status/2129000000000000001",
}
OUR_IPCA = {
    "draft_id": "d-ipca", "indicator": "Inflação: IPCA-15", "date": "2026-12-05", "status": "pending",
    "text": "IPCA-15 de novembro: +0,20%",
}


def test_own_posts_are_recognised(monkeypatch):
    assert is_own_post(PostLink("econdataviz", "1"))
    assert not is_own_post(LINK)
    monkeypatch.setenv("X_HANDLE", "outra_conta")
    assert is_own_post(PostLink("Outra_Conta", "1"))


def test_match_draft_finds_the_draft_a_post_came_from():
    drafts = [OUR_IPCA, OUR_PIB]
    post = "PIB do 3º tri/2026: -0,4% frente ao 2º tri. Em 4 trimestres, +2,0%.\n\nA indústria puxou a queda."
    assert match_draft(post, drafts) is OUR_PIB
    assert match_draft("Bom dia! Hoje tem Copom.", drafts) is None


def test_prompt_lists_our_posts_with_their_situation():
    prompt = build_prompt("g1", "Economia encolhe", [OUR_PIB, OUR_IPCA, dict(OUR_PIB, post_url=None)], note="foco")

    assert '<post_original autor="@g1">\nEconomia encolhe\n</post_original>' in prompt
    assert (
        '<post_nosso id="p1" data="02/12/2026" indicador="Produto Interno Bruto- PIB" '
        'situacao="publicado; o link vai junto na resposta">'
    ) in prompt
    assert 'id="p2" data="05/12/2026" indicador="Inflação: IPCA-15" situacao="rascunho ainda não publicado"' in prompt
    assert 'id="p3" data="02/12/2026" indicador="Produto Interno Bruto- PIB" situacao="publicado, sem link registrado"' in prompt
    assert "<nota_do_usuario>\nfoco\n</nota_do_usuario>" in prompt
    assert "Em related_post, coloque o id" in prompt


def test_prompt_with_a_chosen_post_and_without_posts():
    assert 'Baseie as respostas no post p1 e preencha related_post com "p1".' in build_prompt(
        "g1", "PIB cresce", [OUR_PIB], chosen=True
    )
    assert "<nossos_posts>nenhum nos últimos 7 dias</nossos_posts>" in build_prompt("g1", "PIB cresce", [])


@pytest.mark.parametrize("answer, expected", [("p2", OUR_IPCA), ("2", OUR_IPCA), ("p1", OUR_PIB), ("", None), ("p9", None), ("nenhum", None)])
def test_related_post(answer, expected):
    assert related_post(answer, [OUR_PIB, OUR_IPCA]) is expected


def _claude(parsed=None, stop_reason="end_turn"):
    client = MagicMock()
    client.messages.parse.return_value = SimpleNamespace(parsed_output=parsed, stop_reason=stop_reason)
    return client


def _suggestions(n=3, related=""):
    return ReplySuggestions(
        related_post=related,
        suggestions=[ReplySuggestion(angle=f"ângulo {i}", text=f"resposta {i}") for i in range(1, n + 1)],
    )


def test_suggest_replies_asks_claude_for_structured_output():
    client = _claude(_suggestions(4))

    result = suggest_replies("g1", "IPCA-15 sobe", [], note="", client=client)

    assert [s.text for s in result.items] == ["resposta 1", "resposta 2", "resposta 3"]
    assert result.model == CLAUDE_MODEL
    kwargs = client.messages.parse.call_args.kwargs
    assert kwargs["model"] == CLAUDE_MODEL
    assert kwargs["output_format"] is ReplySuggestions
    assert "@EconDataViz" in kwargs["system"]
    assert kwargs["messages"][0]["content"].startswith('<post_original autor="@g1">')
    assert result.related is None


def test_the_model_picks_our_related_post():
    result = suggest_replies("g1", "Economia encolhe", [OUR_IPCA, OUR_PIB], client=_claude(_suggestions(related="p2")))
    assert result.related is OUR_PIB


def test_a_chosen_post_is_kept_whatever_the_model_answers():
    result = suggest_replies("g1", "x", [OUR_IPCA], chosen=True, client=_claude(_suggestions(related="")))
    assert result.related is OUR_IPCA


def test_suggest_replies_errors():
    with pytest.raises(SuggestionError, match="recusou"):
        suggest_replies("g1", "x", [], client=_claude(stop_reason="refusal"))
    with pytest.raises(SuggestionError, match="sem sugestões"):
        suggest_replies("g1", "x", [], client=_claude(parsed=None))


def test_suggest_replies_without_api_keys():
    with pytest.raises(SuggestionError, match="OPENROUTER_API_KEY"):
        suggest_replies("g1", "x", [])


# ------------------------------------------------------------------ OpenRouter

FREE_LIST = {
    "data": [
        {"id": "google/gemma-4-31b-it:free"},
        {"id": "baidu/ernie-5.5-flash-preview:free"},
        {"id": "some/coding-model:free"},
        {"id": "paid/model"},
    ]
}


def _answer(content, model):
    return {"model": model, "choices": [{"message": {"role": "assistant", "content": content}}]}


VALID = json.dumps(
    {"related_post": "p1", "suggestions": [{"angle": f"a{i}", "text": f"resposta {i}"} for i in (1, 2, 3)]}
)


def _openrouter(replies, models_list=FREE_LIST):
    """Mock OpenRouter: `replies` maps a model id to (status, body)."""
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == OPENROUTER_MODELS_URL:
            return httpx.Response(200, json=models_list)
        assert str(request.url) == OPENROUTER_URL
        assert request.headers["Authorization"] == "Bearer or-key"
        payload = json.loads(request.content)
        calls.append(payload)
        status, body = replies[payload["model"]]
        return httpx.Response(status, json=body)

    return httpx.Client(transport=httpx.MockTransport(handler)), calls


def test_free_models_in_preference_order_then_the_router():
    http, _ = _openrouter({})
    assert openrouter_models(http) == [
        m for m in PREFERRED_FREE_MODELS if m in {"google/gemma-4-31b-it:free", "baidu/ernie-5.5-flash-preview:free"}
    ] + [FREE_ROUTER]


def test_configured_models_replace_the_list(monkeypatch):
    monkeypatch.setenv("OPENROUTER_MODELS", "a/b:free, c/d:free")
    http, _ = _openrouter({})
    assert openrouter_models(http) == ["a/b:free", "c/d:free"]


def test_without_the_model_list_only_the_router_is_tried():
    http, _ = _openrouter({}, models_list={"unexpected": True})
    assert openrouter_models(http) == [FREE_ROUTER]


def test_free_model_failure_moves_on_to_the_next(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-key")
    http, calls = _openrouter({
        "baidu/ernie-5.5-flash-preview:free": (429, {"error": {"message": "Rate limit exceeded", "code": 429}}),
        "google/gemma-4-31b-it:free": (200, _answer("```json\n" + VALID + "\n```", "google/gemma-4-31b-it:free")),
    })

    result = suggest_replies("g1", "IPCA-15 sobe", [], http=http)

    assert [s.text for s in result.items] == ["resposta 1", "resposta 2", "resposta 3"]
    assert result.model == "google/gemma-4-31b-it:free"
    assert [c["model"] for c in calls] == ["baidu/ernie-5.5-flash-preview:free", "google/gemma-4-31b-it:free"]
    assert calls[0]["response_format"]["type"] == "json_schema"
    assert "JSON" in calls[0]["messages"][0]["content"]
    assert calls[0]["messages"][1]["content"].startswith('<post_original autor="@g1">')
    assert calls[0]["response_format"]["json_schema"]["schema"]["required"] == ["related_post", "suggestions"]


def test_router_reports_the_model_it_picked(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-key")
    monkeypatch.setenv("OPENROUTER_MODELS", FREE_ROUTER)
    http, _ = _openrouter({FREE_ROUTER: (200, _answer(VALID, "google/gemma-4-26b-a4b-it:free"))})

    assert suggest_replies("g1", "x", [], http=http).model == "google/gemma-4-26b-a4b-it:free"


def test_partial_answer_is_kept_when_nothing_better_comes(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-key")
    monkeypatch.setenv("OPENROUTER_MODELS", "a:free,b:free")
    two = json.dumps({"suggestions": [{"angle": "a", "text": "um"}, {"angle": "b", "text": "dois"}]})
    http, _ = _openrouter({"a:free": (200, _answer(two, "a:free")), "b:free": (200, _answer("não sei", "b:free"))})

    result = suggest_replies("g1", "x", [], http=http)
    assert ([s.text for s in result.items], result.model) == (["um", "dois"], "a:free")


def test_when_every_free_model_fails_claude_takes_over(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-key")
    monkeypatch.setenv("OPENROUTER_MODELS", "a:free")
    http, _ = _openrouter({"a:free": (503, {"error": {"message": "No endpoints available"}})})

    result = suggest_replies("g1", "x", [], http=http, client=_claude(_suggestions()))
    assert result.model == CLAUDE_MODEL


def test_when_every_free_model_fails_without_claude(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-key")
    monkeypatch.setenv("OPENROUTER_MODELS", "a:free")
    http, _ = _openrouter({"a:free": (503, {"error": {"message": "No endpoints available"}})})

    with pytest.raises(SuggestionError, match="a:free: HTTP 503 No endpoints available"):
        suggest_replies("g1", "x", [], http=http)


@pytest.mark.parametrize(
    "content, count, related",
    [
        (VALID, 3, "p1"),
        ("Claro! Aqui está:\n" + VALID + "\nEspero ter ajudado.", 3, "p1"),
        ('{"suggestions": [{"angle": "a", "text": "um"}]}', 1, ""),  # related_post missing
        ('{"suggestions": [{"angle": "a", "text": "  "}]}', 0, ""),
        ('{"sugestoes": []}', 0, ""),
        ("{quebrado", 0, ""),
        (None, 0, ""),
    ],
)
def test_parse_answer_tolerates_text_around_the_json(content, count, related):
    items, related_id = parse_answer(content)
    assert (len(items), related_id) == (count, related)


def test_unverified_figures():
    sources = "IPCA-15 de novembro: +0,20%. Em 12 meses, 4,46%. Alimentos 0.35%. R$ 1.234,5 bi"
    text = "Em 12 meses, 4,46%; alimentos 0,35%; serviços 5,1%; no mês 0,2%; R$ 1.234,5 bi; 2026; 7%"
    assert unverified_figures(text, sources) == ["5,1%", "7%"]


def test_reply_url_opens_the_reply_composer():
    url = reply_url("123", "IPCA-15: +0,20% & alimentos")
    params = parse_qs(urlparse(url).query)
    assert url.startswith("https://x.com/intent/post?")
    assert params == {"in_reply_to": ["123"], "text": ["IPCA-15: +0,20% & alimentos"]}

    quoted = parse_qs(urlparse(reply_url("123", "oi", OUR_PIB["post_url"])).query)
    assert quoted["url"] == [OUR_PIB["post_url"]]


def test_render_suggestions():
    long_text = "a" * (MAX_REPLY_CHARS + 1)
    suggestions = [
        ReplySuggestion(angle="O número que faltou", text="No acumulado em 12 meses, 4,5% <alta>"),
        ReplySuggestion(angle="Contexto", text="Maior alta desde março."),
        ReplySuggestion(angle="Leitura", text=long_text),
    ]

    body, keyboard = render_suggestions(
        LINK, "IPCA-15 sobe", Suggestions(suggestions, "google/gemma-4-31b-it:free"), "4,5% ao ano"
    )

    assert "Respostas para @g1" in body
    assert "<i>Modelo: google/gemma-4-31b-it:free</i>" in body
    assert "⚠️ Não achei" not in body
    assert "<pre>No acumulado em 12 meses, 4,5% &lt;alta&gt;</pre>" in body
    assert f"({MAX_REPLY_CHARS + 1} caracteres ⚠️ passa de {MAX_REPLY_CHARS})" in body
    assert "Nenhum post nosso dos últimos 7 dias" in body
    assert "(23 caracteres)" in body

    replies, post = keyboard["inline_keyboard"]
    assert [b["text"] for b in replies] == ["✍️ Responder 1", "✍️ Responder 2", "✍️ Responder 3"]
    first = parse_qs(urlparse(replies[0]["url"]).query)
    assert first["in_reply_to"] == [LINK.post_id]
    assert first["text"] == ["No acumulado em 12 meses, 4,5% <alta>"]
    assert "url" not in first  # no post of ours to quote
    assert post == [{"text": "Abrir o post", "url": LINK.url}]
    json.dumps(keyboard)  # serializable for the Bot API


def test_render_quotes_our_linked_post():
    limit = MAX_REPLY_CHARS - LINK_CHARS
    items = [ReplySuggestion(angle="a", text="b" * (limit + 1))]

    body, keyboard = render_suggestions(LINK, "x", Suggestions(items, "m", "p1", OUR_PIB))

    assert f'citam o <a href="{OUR_PIB["post_url"]}">seu post</a> sobre <b>Produto Interno Bruto- PIB</b> de 02/12' in body
    assert f"({limit + 1} caracteres ⚠️ passa de {limit})" in body
    params = parse_qs(urlparse(keyboard["inline_keyboard"][0][0]["url"]).query)
    assert params["url"] == [OUR_PIB["post_url"]]


def test_render_asks_for_the_link_of_an_unlinked_post():
    body, keyboard = render_suggestions(LINK, "x", Suggestions([ReplySuggestion(angle="a", text="b")], "m", "p1", OUR_IPCA))

    assert "Baseado no rascunho <b>Inflação: IPCA-15</b> de 05/12" in body
    assert "mande aqui o link dele" in body
    assert "url" not in parse_qs(urlparse(keyboard["inline_keyboard"][0][0]["url"]).query)
