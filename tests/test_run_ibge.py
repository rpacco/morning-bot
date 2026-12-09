import logging
from unittest.mock import patch

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pandas as pd
import pytest

from src.ibge.ibge import MONTH_INDEX, QUARTER_INDEX
from src.run_ibge import run_ibge

LOGGER = logging.getLogger("test")

PIB_ACC = "Taxa acumulada em quatro trimestres (em relação ao mesmo período do ano anterior)"
PIB_QOQ = "Taxa trimestre contra trimestre imediatamente anterior"


@pytest.fixture(autouse=True)
def close_figures():
    yield
    plt.close("all")


def _pib_calendar():
    """run_crawler's answer for 02/12/2026: the 3rd-quarter GDP release."""
    return pd.DataFrame([{
        "title": "Sistema de Contas Nacionais Trimestrais",
        "referencia": pd.Timestamp(2026, 9, 1),
        "table": "5932",
        "v": "6562,6564",
        "d": "c11255/90707/d/v6562%201,v6564%201",
        "name": "Produto Interno Bruto- PIB",
        "subtitle": "Volume trimestral",
    }], index=pd.DatetimeIndex([pd.Timestamp(2026, 12, 2)], name="divulgacao"))


def _pib_series():
    index = pd.DatetimeIndex([pd.Timestamp(2026, 6, 1), pd.Timestamp(2026, 9, 1)], name=QUARTER_INDEX)
    return pd.DataFrame({PIB_ACC: [2.3, 2.0], PIB_QOQ: [0.3, -0.4]}, index=index)


@patch("src.run_ibge.deliver_draft")
@patch("src.run_ibge.get_ibge_index")
@patch("src.run_ibge.run_crawler")
def test_sidra_not_updated_counts_as_no_data(mock_cal, mock_index, mock_deliver):
    mock_cal.return_value = _pib_calendar()
    mock_index.return_value = None  # SIDRA still ends at the previous quarter

    result = run_ibge(LOGGER, set())

    assert (result.processed, result.no_data, result.errors) == (0, 1, 0)
    assert mock_index.call_args.args[1] == pd.Timestamp(2026, 9, 1)
    mock_deliver.assert_not_called()


@patch("src.run_ibge.deliver_draft")
@patch("src.run_ibge.get_ibge_index")
@patch("src.run_ibge.run_crawler")
def test_quarterly_gdp_draft_delivered(mock_cal, mock_index, mock_deliver):
    mock_cal.return_value = _pib_calendar()
    mock_index.return_value = _pib_series()

    result = run_ibge(LOGGER, set())

    assert (result.processed, result.no_data, result.errors) == (1, 0, 0)
    source, key, text, _ = mock_deliver.call_args.args
    assert (source, key) == ("ibge", "Produto Interno Bruto- PIB")
    assert text.startswith("## Produto Interno Bruto- PIB, referência 3º tri/2026:")


def _ipca_calendar():
    return pd.DataFrame([{
        "title": "Índice Nacional de Preços ao Consumidor Amplo",
        "referencia": pd.Timestamp(2026, 10, 1),
        "table": "1737",
        "v": "63,2265",
        "d": "d/v63%202,v2265%202",
        "name": "Inflação: IPCA",
        "subtitle": "Índice Nacional de Preços ao Consumidor Amplo",
    }], index=pd.DatetimeIndex([pd.Timestamp(2026, 11, 12)], name="divulgacao"))


def _ipca_series():
    index = pd.date_range(end="2026-10-01", periods=24, freq="MS", name=MONTH_INDEX)
    return pd.DataFrame(
        {"IPCA - Variação acumulada em 12 meses": [4.5] * 22 + [4.58, 4.63], "IPCA - Variação mensal": [0.4] * 23 + [0.14]},
        index=index,
    )


GROUP_VALUES = pd.Series({"Alimentação e bebidas": 0.22, "Comunicação": 0.04, "Transportes": -0.12})


@patch("src.run_ibge.fetch_contributions", return_value=GROUP_VALUES)
@patch("src.run_ibge.deliver_chart_option")
@patch("src.run_ibge.deliver_draft")
@patch("src.run_ibge.get_ibge_index")
@patch("src.run_ibge.run_crawler")
def test_ipca_draft_is_followed_by_the_chart_options(mock_cal, mock_index, mock_deliver, mock_option, mock_fetch):
    mock_cal.return_value = _ipca_calendar()
    mock_index.return_value = _ipca_series()
    order = []
    mock_deliver.side_effect = lambda *a, **k: order.append("draft")
    mock_option.side_effect = lambda *a, **k: order.append(a[3])

    result = run_ibge(LOGGER, set())

    assert (result.processed, result.errors) == (1, 0)
    assert order == [
        "draft",
        "IPCA em 12 meses sobe a 4,63%, maior nível desde pelo menos novembro de 2024",
        "Maior pressão no IPCA de outubro veio de alimentação",
    ]
    assert mock_fetch.call_args.args[1] == pd.Timestamp(2026, 10, 1)


@patch("src.run_ibge.fetch_contributions", return_value=None)
@patch("src.run_ibge.deliver_chart_option", side_effect=RuntimeError("Telegram fora do ar"))
@patch("src.run_ibge.deliver_draft")
@patch("src.run_ibge.get_ibge_index")
@patch("src.run_ibge.run_crawler")
def test_failed_options_do_not_fail_the_draft(mock_cal, mock_index, mock_deliver, mock_option, mock_fetch):
    mock_cal.return_value = _ipca_calendar()
    mock_index.return_value = _ipca_series()

    result = run_ibge(LOGGER, set())

    assert (result.processed, result.errors) == (1, 0)
    mock_deliver.assert_called_once()
    mock_option.assert_called_once()  # the groups were missing, so only the 12-month chart was tried
