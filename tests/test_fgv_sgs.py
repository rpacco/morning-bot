import io
import logging
from datetime import date
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from src.fgv_ibre.build_messages import gen_text
from src.fgv_ibre.fgv_sgs import SGS_SERIES, describe_base, get_fgv_from_sgs, index_from_changes

LOGGER = logging.getLogger("test")


def _changes(months=90, end="2026-11-01", **cols):
    index = pd.date_range(end=end, periods=months, freq="MS")
    return pd.DataFrame({name: [value] * months for name, value in cols.items()}, index=index)


def test_index_keeps_the_monthly_changes():
    changes = _changes(**{"IGP-M": 1.0})
    changes.iloc[-1] = 1.24

    levels = index_from_changes(changes)

    assert len(levels) == 72
    assert levels["IGP-M"].iloc[-60] == pytest.approx(100)  # first month in the chart
    assert levels["IGP-M"].pct_change().iloc[-1] == pytest.approx(0.0124)


def test_gen_text_reports_point_to_point_12_month_change():
    levels = index_from_changes(_changes(**{"IGP-M": 1.0}))

    text = gen_text(levels, "IGP-M", "📋")

    # 1% a month for 12 months = 12.68%, as FGV reports "acumulado em 12 meses"
    assert "• MoM: +1.00%" in text
    assert "• YoY: +12.68%" in text


@patch("src.fgv_ibre.fgv_sgs.sgs_get")
def test_sgs_not_updated_yet(mock_get):
    mock_get.return_value = _changes(end="2026-10-01", **{"IGP-M": 1.0})

    assert get_fgv_from_sgs({"IGP-M": 189}, date(2026, 11, 1), LOGGER) is None


@patch("src.fgv_ibre.fgv_sgs.sgs_get")
def test_sgs_updated(mock_get):
    mock_get.return_value = _changes(**{"IGP-M": 1.0, "IPA-M": 2.0})

    levels = get_fgv_from_sgs({"IGP-M": 189, "IPA-M": 7450}, date(2026, 11, 1), LOGGER)

    assert list(levels.columns) == ["IGP-M", "IPA-M"]
    assert mock_get.call_args.kwargs["codes"] == {"IGP-M": 189, "IPA-M": 7450}
    assert describe_base(levels) == "número-índice, dez/2021 = 100"


def _calendar_row(title, meta, reference="2026-11-01"):
    return pd.DataFrame([{
        "title": title, "reference": pd.Timestamp(reference), "codes": [], "meta": meta,
        "name": title.split(":")[0], "subtitle": ", ".join(meta), "emojis": "📋📊", "hora": "08:00",
    }])


@patch("src.run_fgv.deliver_draft")
@patch("src.run_fgv.chart_viz", return_value=io.BytesIO(b"jpg"))
@patch("src.run_fgv.get_fgv_from_sgs")
@patch("src.run_fgv.run_crawler")
def test_run_fgv_uses_sgs_and_describes_only_shown_series(mock_cal, mock_sgs, mock_chart, mock_deliver):
    from src.run_fgv import run_fgv_scheduler

    title = "IGP-DI e os componentes: IPA-DI, IPC-DI e INCC-DI"
    mock_cal.return_value = _calendar_row(title, ["IGP-DI", "IPA-DI", "IPC-DI", "INCC-DI"])
    mock_sgs.return_value = index_from_changes(_changes(**{"IGP-DI": 1.0, "IPA-DI": 1.5}))

    result = run_fgv_scheduler(LOGGER, set())

    assert result.processed == 1
    assert mock_sgs.call_args.args[:2] == (SGS_SERIES[title], date(2026, 11, 1))
    source, key, text, _ = mock_deliver.call_args.args
    assert (source, key) == ("fgv", title)  # Firestore/Telegram key unchanged
    assert text.startswith("📋📊 IGP-DI e os componentes: IGP-DI e IPA-DI (11-2026)")
    assert "INCC-DI" not in text
    assert mock_chart.call_args.args[2].startswith("IGP-DI e IPA-DI (número-índice")
    assert "SGS" in mock_deliver.call_args.kwargs["notes"][0]  # rounding caveat shown in Telegram


@patch("src.run_fgv.deliver_draft")
@patch("src.run_fgv.get_fgv_from_sgs")
@patch("src.run_fgv.run_crawler")
def test_run_fgv_without_public_source(mock_cal, mock_sgs, mock_deliver):
    from src.run_fgv import run_fgv_scheduler

    mock_cal.return_value = _calendar_row("Sondagem do Consumidor", ["Total", "Expectativas", "Atual"])

    result = run_fgv_scheduler(LOGGER, set())

    assert (result.processed, result.no_data) == (0, 1)
    mock_sgs.assert_not_called()
    mock_deliver.assert_not_called()
