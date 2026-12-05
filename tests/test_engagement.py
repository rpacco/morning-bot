from urllib.parse import parse_qs, urlparse

import pytest

from utils.engagement import (
    MAX_QUERY_CHARS,
    MAX_WATCHLIST_BUTTONS,
    WATCHLISTS,
    X_SEARCH_URL,
    engagement_rows,
    load_watchlist,
    search_rows,
    search_terms,
    x_search_url,
)


def _query(url: str) -> tuple[str, str]:
    params = parse_qs(urlparse(url).query)
    return params["q"][0], params["f"][0]


@pytest.mark.parametrize(
    "indicator, expected",
    [
        # Names as the collectors pass them to deliver_draft.
        ("Inflação: IPCA-15", '"IPCA-15"'),
        ("Inflação: IPCA", "IPCA"),
        ("IGP-M e os componentes: IPA-M e IPC-M", '"IGP-M"'),
        ("IGP-DI: IGP-DI e IPA-DI", '"IGP-DI"'),
        ("Prévia do PIB (IBC-BR) Índice de Atividade Econômica do Banco Central (IBC-Br)", '"IBC-Br"'),
        ("Produto Interno Bruto- PIB", "PIB"),
        ("Estatísticas fiscais: Primário + Juros (em bilhões de R$)", '"resultado primário"'),
        ("Taxas de Juros - Créditos do SFN (em % a.a.)", '"spread bancário"'),
        ("Créditos do Sistema Financeiro (Saldo, em bilhões de R$)", '"saldo de crédito"'),
        ("Investimentos diretos no país Saldo mensal (em bilhões de US$)", '"investimento direto"'),
        ("diesel_pct", "(diesel defasagem)"),
        ("roubos", "(roubos SSP)"),
    ],
)
def test_search_terms_pick_the_most_specific_match(indicator, expected):
    assert search_terms(indicator)[0] == expected


def test_unknown_indicator_falls_back_to_its_quoted_name():
    assert search_terms('Teste: algo "novo"') == ['"algo novo"']


def test_x_search_url_encodes_the_query():
    url = x_search_url('"IPCA-15" since:2026-12-05', latest=True)
    assert url.startswith(X_SEARCH_URL + "?")
    assert _query(url) == ('"IPCA-15" since:2026-12-05', "live")
    assert _query(x_search_url("PIB", latest=False))[1] == "top"


def test_load_watchlist(tmp_path):
    path = tmp_path / "x_watchlist.txt"
    path.write_text(
        "# comentário\n\n@conta_um\nconta_dois  # com comentário\nCONTA_UM\nnome com espaço\n@longo_demais_para_o_x\n",
        encoding="utf-8",
    )
    assert load_watchlist(path) == ["conta_um", "conta_dois"]
    assert load_watchlist(tmp_path / "nao_existe.txt") == []


def test_the_shipped_lists_have_only_valid_handles():
    for _, path in WATCHLISTS:
        lines = [
            line.split("#", 1)[0].strip()
            for line in path.read_text(encoding="utf-8").splitlines()
        ]
        listed = [line for line in lines if line]
        assert listed, path.name
        assert load_watchlist(path) == [h.lstrip("@") for h in listed], path.name


def test_without_watchlist_only_the_top_posts_button():
    rows = engagement_rows("Inflação: IPCA-15", "2026-12-05", watchlists=[])

    assert len(rows) == 1
    button = rows[0][0]
    assert button["text"] == "🔥 Repercussão hoje"
    query, tab = _query(button["url"])
    assert query == '("IPCA-15" OR "IPCA 15") since:2026-12-05 lang:pt -filter:replies'
    assert tab == "top"


def test_watchlist_button_searches_latest_posts_from_the_accounts():
    rows = engagement_rows(
        "Inflação: IPCA", "2026-12-05", watchlists=[("🔎 Contas da lista", ["conta_um", "conta_dois"])]
    )

    assert [b["text"] for b in rows[1]] == ["🔎 Contas da lista"]
    query, tab = _query(rows[1][0]["url"])
    assert query == "IPCA since:2026-12-05 (from:conta_um OR from:conta_dois)"
    assert tab == "live"


def test_long_watchlist_is_split_and_capped():
    handles = [f"conta_{i:09d}" for i in range(200)]  # 15-character handles
    rows = engagement_rows("Inflação: IPCA", "2026-12-05", watchlists=[("🔎 Contas da lista", handles)])

    buttons = [b for row in rows[1:] for b in row]
    assert len(buttons) == MAX_WATCHLIST_BUTTONS
    assert buttons[0]["text"] == f"🔎 Contas da lista 1/{MAX_WATCHLIST_BUTTONS}"
    assert all(len(row) <= 2 for row in rows)
    for button in buttons:
        query, _ = _query(button["url"])
        assert len(query) <= MAX_QUERY_CHARS

    searched = [h for b in buttons for h in _query(b["url"])[0].split("from:")[1:]]
    assert len(searched) > 50  # the groups are filled, not one account each


def test_each_list_gets_its_own_rows():
    rows = engagement_rows(
        "Produto Interno Bruto- PIB",
        "2026-12-05",
        watchlists=[("🔎 Contas da lista", ["pessoa"]), ("📣 Perfis de notícia", ["jornal", "portal"]), ("vazia", [])],
    )

    assert [[b["text"] for b in row] for row in rows] == [
        ["🔥 Repercussão hoje"],
        ["🔎 Contas da lista"],
        ["📣 Perfis de notícia"],
    ]
    query, tab = _query(rows[2][0]["url"])
    assert query == "PIB since:2026-12-05 (from:jornal OR from:portal)"
    assert tab == "live"


def test_by_default_every_list_file_is_read(monkeypatch):
    read = []

    def fake_load(path):
        read.append(path)
        return [path.stem]

    monkeypatch.setattr("utils.engagement.load_watchlist", fake_load)
    rows = engagement_rows("Inflação: IPCA", "2026-12-05")

    assert read == [path for _, path in WATCHLISTS]
    assert [row[0]["text"] for row in rows[1:]] == [label for label, _ in WATCHLISTS]


def test_search_rows_keeps_only_the_x_search_links():
    markup = {
        "inline_keyboard": [
            [{"text": "Abrir no X", "url": "https://x.com/intent/post?text=oi"}],
            [{"text": "✅ Postei", "callback_data": "posted:abc"}],
            [{"text": "🔥 Repercussão hoje", "url": X_SEARCH_URL + "?q=IPCA&f=top"}],
            [{"text": "🔎 Contas da lista", "url": X_SEARCH_URL + "?q=x&f=live"}],
            [{"text": "📣 Perfis de notícia", "url": X_SEARCH_URL + "?q=y&f=live"}],
        ]
    }
    assert [row[0]["text"] for row in search_rows(markup)] == [
        "🔥 Repercussão hoje",
        "🔎 Contas da lista",
        "📣 Perfis de notícia",
    ]
    assert search_rows(None) == []
