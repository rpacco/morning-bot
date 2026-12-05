import logging
from unittest.mock import patch

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pandas as pd
import pytest

from src.ibge.ibge import QUARTER_INDEX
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
