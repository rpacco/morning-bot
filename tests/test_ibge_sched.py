import logging
from datetime import datetime
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from src.ibge.ibge_sched import CALENDAR_API, CATALOG_PATH, run_crawler


def _item(titulo, divulgacao, ano_ini, mes_ini, ano_fim=0, mes_fim=0):
    return {
        "titulo": titulo,
        "data_divulgacao": f"{divulgacao} 12:00:00",
        "tipo_id": 1,
        "ano_referencia_inicio": ano_ini,
        "mes_referencia_inicio": mes_ini,
        "ano_referencia_fim": ano_fim,
        "mes_referencia_fim": mes_fim,
    }


API_ITEMS = [
    _item("Índice Nacional de Preços ao Consumidor Amplo", "11/12/2026", 2026, 11),
    _item("Índice Nacional de Preços ao Consumidor", "11/12/2026", 2026, 11),  # INPC: not catalogued
    _item("Sistema de Contas Nacionais Trimestrais", "02/12/2026", 2026, 7, 2026, 9),  # quarterly GDP
    _item("Sistema de Contas Nacionais: Brasil", "06/11/2026", 2024, 0),  # annual accounts: not catalogued
]

# Titles of the economic releases the calendar API listed from June to
# December 2026 (the catalogue must use these exact titles).
CALENDAR_TITLES = {
    "Índice Nacional de Preços ao Consumidor Amplo",
    "Índice Nacional de Preços ao Consumidor Amplo 15",
    "Índice Nacional de Preços ao Consumidor",
    "Índice Nacional de Preços ao Consumidor Amplo Especial",
    "Índice de Preços ao Produtor - Indústrias Extrativas e de Transformação",
    "Pesquisa Industrial Mensal: Produção Física - Brasil",
    "Pesquisa Industrial Mensal: Produção Física - Regional",
    "Pesquisa Mensal de Comércio",
    "Pesquisa Mensal de Serviços",
    "Pesquisa Nacional por Amostra de Domicílios Contínua Mensal",
    "Pesquisa Nacional por Amostra de Domicílios Contínua Trimestral",
    "Sistema de Contas Nacionais Trimestrais",
    "Sistema de Contas Nacionais: Brasil",
    "Sistema Nacional de Pesquisa de Custos e Índices da Construção Civil",
}


@pytest.fixture
def test_logger():
    return logging.getLogger("test_logger")


@pytest.fixture
def http():
    """Replace httpx.Client in the scheduler; yields the client instance."""
    with patch("src.ibge.ibge_sched.httpx.Client") as client_cls:
        client = MagicMock()
        client.__enter__.return_value = client
        client_cls.return_value = client
        yield client


def _answer(http, items):
    response = MagicMock()
    response.json.return_value = {"items": items}
    response.raise_for_status.return_value = None
    http.get.return_value = response


@patch("src.ibge.ibge_sched.datetime")
def test_catalogued_release_today(mock_datetime, http, test_logger):
    mock_datetime.today.return_value = datetime(2026, 12, 11)
    _answer(http, API_ITEMS)

    df = run_crawler(logger=test_logger)

    url = http.get.call_args.args[0]
    params = http.get.call_args.kwargs["params"]
    assert url == CALENDAR_API
    assert params["de"] == params["ate"] == "12-11-2026"  # MM-DD-YYYY

    assert list(df["name"]) == ["Inflação: IPCA"]
    row = df.iloc[0]
    assert row["referencia"] == pd.Timestamp(2026, 11, 1)
    assert row["table"] == "1737"
    assert df.index[0] == pd.Timestamp(2026, 12, 11)


@patch("src.ibge.ibge_sched.datetime")
def test_releases_on_other_days_are_ignored(mock_datetime, http, test_logger):
    mock_datetime.today.return_value = datetime(2026, 12, 12)
    _answer(http, API_ITEMS)  # all dated 11/12

    assert run_crawler(logger=test_logger) is None


@patch("src.ibge.ibge_sched.datetime")
def test_no_catalogued_release(mock_datetime, http, test_logger):
    mock_datetime.today.return_value = datetime(2026, 12, 11)
    _answer(http, API_ITEMS[1:])

    assert run_crawler(logger=test_logger) is None


def test_http_error_returns_none(http, test_logger):
    http.get.side_effect = Exception("Network error")

    assert run_crawler(logger=test_logger) is None


@patch("src.ibge.ibge_sched.datetime")
def test_quarterly_gdp_release_matches_catalog(mock_datetime, http, test_logger):
    mock_datetime.today.return_value = datetime(2026, 12, 2)
    _answer(http, API_ITEMS)

    df = run_crawler(logger=test_logger)

    assert list(df["name"]) == ["Produto Interno Bruto- PIB"]
    row = df.iloc[0]
    assert row["title"] == "Sistema de Contas Nacionais Trimestrais"
    assert row["table"] == "5932"
    assert row["referencia"] == pd.Timestamp(2026, 9, 1)  # last month of the 3rd quarter


@patch("src.ibge.ibge_sched.datetime")
def test_annual_national_accounts_not_matched(mock_datetime, http, test_logger):
    mock_datetime.today.return_value = datetime(2026, 11, 6)
    _answer(http, API_ITEMS)

    assert run_crawler(logger=test_logger) is None


def test_active_catalog_titles_exist_in_calendar():
    catalog = pd.read_csv(CATALOG_PATH, dtype=str).dropna()  # incomplete rows are disabled
    assert set(catalog["indicator"]) <= CALENDAR_TITLES
    assert "Produto Interno Bruto- PIB" in set(catalog["name"])
