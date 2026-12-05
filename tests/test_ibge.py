from unittest.mock import patch

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pandas as pd
import pytest

from src.ibge.build_messages import gen_text
from src.ibge.gen_viz import gen_chart, period_labels, wrangle
from src.ibge.ibge import (
    MONTH_INDEX,
    QUARTER_INDEX,
    get_ibge_index,
    is_quarterly,
    parse_sidra,
    parse_sidra_period,
    quarter_label,
)

PIB_ACC = "Taxa acumulada em quatro trimestres (em relação ao mesmo período do ano anterior)"
PIB_QOQ = "Taxa trimestre contra trimestre imediatamente anterior"
PIM_MOM = "PIMPF - Variação mês/mês imediatamente anterior, com ajuste sazonal (M/M-1)"
PIM_12M = "PIMPF - Variação acumulada em 12 meses (em relação ao período anterior de 12 meses)"


def _sidra(period_name, rows):
    """A SIDRA /values answer as pd.read_json returns it: header row first."""
    header = {"V": "Valor", "D2N": "Variável", "D3C": f"{period_name} (Código)", "D3N": period_name}
    return pd.DataFrame([header] + [{"V": v, "D2N": var, "D3C": code, "D3N": ""} for code, var, v in rows])


# SIDRA table 5932 (PIB), 3rd quarter of 2026 published on 02/12/2026
PIB_RAW = _sidra("Trimestre", [
    ("202601", PIB_ACC, "2.3"), ("202601", PIB_QOQ, "1.0"),
    ("202602", PIB_ACC, "2.3"), ("202602", PIB_QOQ, "0.3"),
    ("202603", PIB_ACC, "2.0"), ("202603", PIB_QOQ, "-0.4"),
])

# SIDRA table 8888 (PIM), October 2026 published on 03/12/2026
PIM_RAW = _sidra("Mês", [
    ("202609", PIM_12M, "0.2"), ("202609", PIM_MOM, "-0.9"),
    ("202610", PIM_12M, "-0.1"), ("202610", PIM_MOM, "-0.2"),
])


@pytest.fixture(autouse=True)
def close_figures():
    yield
    plt.close("all")


@pytest.mark.parametrize("code, quarterly, expected", [
    ("202610", False, pd.Timestamp(2026, 10, 1)),
    (202601, False, pd.Timestamp(2026, 1, 1)),
    ("202601", True, pd.Timestamp(2026, 3, 1)),
    ("202603", True, pd.Timestamp(2026, 9, 1)),  # 3rd quarter, not March
    ("202604", True, pd.Timestamp(2026, 12, 1)),
])
def test_parse_sidra_period(code, quarterly, expected):
    assert parse_sidra_period(code, quarterly) == expected


def test_parse_sidra_period_rejects_invalid_quarter():
    with pytest.raises(ValueError):
        parse_sidra_period("202605", quarterly=True)


def test_parse_sidra_quarterly_table():
    df = parse_sidra(PIB_RAW)

    assert is_quarterly(df)
    assert df.index.name == QUARTER_INDEX
    assert list(df.index) == [pd.Timestamp(2026, 3, 1), pd.Timestamp(2026, 6, 1), pd.Timestamp(2026, 9, 1)]
    assert df.loc["2026-09-01", PIB_QOQ] == pytest.approx(-0.4)
    assert df.loc["2026-09-01", PIB_ACC] == pytest.approx(2.0)


def test_parse_sidra_monthly_table():
    df = parse_sidra(PIM_RAW)

    assert not is_quarterly(df)
    assert df.index.name == MONTH_INDEX
    assert list(df.index) == [pd.Timestamp(2026, 9, 1), pd.Timestamp(2026, 10, 1)]


def test_parse_sidra_moving_quarter_is_coded_by_month():
    # PNAD's "Trimestre Móvel" codes are YYYYMM of the last month (202610 = ago-set-out)
    raw = _sidra("Trimestre Móvel", [("202610", "Taxa de desocupação", "5.4")])

    df = parse_sidra(raw)

    assert not is_quarterly(df)
    assert list(df.index) == [pd.Timestamp(2026, 10, 1)]


@patch("src.ibge.ibge.pd.read_json")
def test_get_ibge_index_quarterly_release_is_fresh(read_json):
    read_json.return_value = PIB_RAW

    # calendar reference of the 3rd-quarter release: end month 2026-09
    df = get_ibge_index("Sistema de Contas Nacionais Trimestrais", pd.Timestamp(2026, 9, 1),
                        "5932", "6562,6564", "c11255/90707/d/v6562%201,v6564%201", "PIB")

    assert df is not None
    assert df.index[-1] == pd.Timestamp(2026, 9, 1)
    assert "t/5932/" in read_json.call_args.args[0]


@patch("src.ibge.ibge.pd.read_json")
def test_get_ibge_index_quarterly_not_yet_published(read_json):
    read_json.return_value = PIB_RAW

    assert get_ibge_index("Sistema de Contas Nacionais Trimestrais", pd.Timestamp(2026, 12, 1),
                          "5932", "6562,6564", "", "PIB") is None


@patch("src.ibge.ibge.pd.read_json")
def test_get_ibge_index_monthly_release_is_fresh(read_json):
    read_json.return_value = PIM_RAW

    df = get_ibge_index("Pesquisa Industrial Mensal: Produção Física - Brasil", pd.Timestamp(2026, 10, 1),
                        "8888", "11601,11604", "", "Pesquisa Industrial Mensal")

    assert df is not None
    assert df.index[-1] == pd.Timestamp(2026, 10, 1)


def test_quarter_label():
    assert quarter_label(pd.Timestamp(2026, 9, 1)) == "3º tri/2026"
    assert quarter_label(pd.Timestamp(2026, 12, 1), sep="\n") == "4º tri\n2026"


def test_quarterly_text_and_chart():
    df = wrangle(parse_sidra(PIB_RAW))

    assert set(df.columns) == {"Variação trimestral", "Variação acumulada em 4 trimestres"}

    text = gen_text(df, "Produto Interno Bruto- PIB")
    assert text.startswith("## Produto Interno Bruto- PIB, referência 3º tri/2026:")
    assert "Queda de -0.40% frente ao trimestre anterior." in text
    assert "Alta de 2.00% acumulada em 4 trimestres." in text

    assert period_labels(df) == ["1º tri\n2026", "2º tri\n2026", "3º tri\n2026"]
    assert gen_chart(df, "Produto Interno Bruto- PIB", "Volume trimestral").getbuffer().nbytes > 0


def test_monthly_text_and_chart_unchanged():
    df = wrangle(parse_sidra(PIM_RAW))

    assert set(df.columns) == {"Variação mensal", "Variação acumulada em 12 meses"}

    text = gen_text(df, "Pesquisa Industrial Mensal")
    assert text == (
        "## Pesquisa Industrial Mensal, referência 10-2026:\n\n"
        "\U0001F4C9 Queda de -0.10% em 12 meses.\n"
        "\U0001F4C9 Queda de -0.20% mensal.\n"
        "\nFonte: IBGE @ibgecomunica"
    )

    assert period_labels(df) == [x.strftime("%b/%y") for x in df.index]
    assert gen_chart(df, "Pesquisa Industrial Mensal", "Produção Física - Brasil").getbuffer().nbytes > 0
