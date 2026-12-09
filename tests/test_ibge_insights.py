import matplotlib

matplotlib.use("Agg")

import httpx
import pandas as pd
import pytest

from src.ibge.insight_charts import _wrap_title, contributions_chart, yearly_rate_chart
from src.ibge.insights import (
    GROUPS,
    PRICE_INDICES,
    describe_contributions,
    describe_yearly_rate,
    fetch_contributions,
    find_record,
    number,
    parse_contributions,
)

IPCA = PRICE_INDICES["Inflação: IPCA"]
OCTOBER = pd.Timestamp(2026, 10, 1)

# SIDRA 7060, outubro de 2026 (IPCA 0.14%): (change, weight) in the order of GROUPS.
OCTOBER_GROUPS = [
    (1.04, 21.5110), (-0.51, 15.4865), (0.44, 3.4652), (0.38, 4.6124), (-0.59, 20.1739),
    (0.09, 13.7391), (0.36, 10.3488), (0.07, 6.1605), (0.71, 4.5028),
]


def _rates(values, end="2026-10-01"):
    return pd.Series(values, index=pd.date_range(end=end, periods=len(values), freq="MS"), dtype=float)


def _sidra(groups=OCTOBER_GROUPS):
    rows = [{"V": "Valor", "D2C": "Variável (Código)", "D4C": "Grupo (Código)"}]
    for code, (change, weight) in zip(GROUPS, groups):
        rows.append({"V": str(change), "D2C": "63", "D4C": code})
        rows.append({"V": str(weight), "D2C": "66", "D4C": code})
    return rows


@pytest.mark.parametrize("value, signed, expected", [
    (4.63, False, "4,63"), (-0.119, True, "−0,12"), (0.224, True, "+0,22"), (-0.001, True, "0,00"),
])
def test_number(value, signed, expected):
    assert number(value, signed) == expected


def test_record_points_to_the_last_month_at_or_beyond_the_value():
    series = _rates([6.0, 5.0, 5.2, 4.0, 4.1, 4.2, 4.3, 4.4, 4.5, 5.0])
    record = find_record(series)
    assert (record.kind, record.since, record.months) == ("maior", series.index[2], 7)

    lowest = find_record(-series)
    assert (lowest.kind, lowest.since) == ("menor", series.index[2])


def test_recent_or_equal_values_are_not_a_record():
    assert find_record(_rates([1, 1, 1, 1, 1, 1, 5, 4, 4.5])) is None
    assert find_record(_rates([1, 2, 3, 4, 5, 6, 7, 7])) is None


def test_yearly_rate_title_with_a_record():
    insight = describe_yearly_rate("IPCA", _rates([5.17] + [4.5] * 12 + [4.95], end="2026-11-01"))
    assert insight.title == "IPCA em 12 meses sobe a 4,95%, maior nível desde outubro de 2025"
    assert insight.detail == "Em outubro de 2025, estava em 5,17%."


def test_yearly_rate_title_without_a_record():
    insight = describe_yearly_rate("IPCA", _rates([4.68, 4.46, 4.26, 4.44, 3.81, 4.14, 4.39, 4.72, 4.64, 4.44, 4.22, 4.58, 4.63]))
    assert insight.record is None
    assert insight.title == "IPCA em 12 meses sobe de 4,58% para 4,63%"
    assert insight.detail == "Em outubro de 2025, estava em 4,68%."


def test_highest_of_the_whole_series_does_not_claim_more_than_the_data():
    insight = describe_yearly_rate("IPCA", _rates(range(1, 15)))
    assert insight.title == "IPCA em 12 meses sobe a 14,00%, maior nível desde pelo menos setembro de 2025"


def test_hyperinflation_is_left_out_and_short_series_have_no_insight():
    insight = describe_yearly_rate("IPCA", _rates([2000.0] * 20 + [20.0] * 14, end="1996-07-01"))
    assert insight.series.index[0] == pd.Timestamp(1995, 6, 1)
    assert insight.series.max() == 20.0
    assert describe_yearly_rate("IPCA", _rates([4.0] * 12)) is None


def test_contributions_add_up_to_the_published_index():
    values = parse_contributions(_sidra(), IPCA)
    assert values.sum() == pytest.approx(0.14, abs=0.01)
    assert (values.index[0], values.index[-1]) == ("Alimentação e bebidas", "Transportes")

    insight = describe_contributions("IPCA", values, 0.14, OCTOBER)
    assert insight.title == "Maior pressão no IPCA de outubro veio de alimentação"
    assert insight.detail == "Alimentação: +0,22 p.p.; transportes: −0,12 p.p."
    assert "alta de 0,14% no mês" in insight.subtitle


def test_contributions_that_do_not_add_up_are_refused():
    assert describe_contributions("IPCA", parse_contributions(_sidra(), IPCA), 0.30, OCTOBER) is None


def test_deflation_leads_with_the_group_that_pulled_it_down():
    values = pd.Series({"Vestuário": 0.02, "Habitação": -0.13})
    insight = describe_contributions("IPCA", values, -0.11, OCTOBER)
    assert insight.title == "Maior alívio no IPCA de outubro veio de habitação"
    assert "queda de 0,11% no mês" in insight.subtitle


def test_groups_tied_at_two_decimals_share_the_title():
    values = pd.Series({"Habitação": 0.101, "Transportes": 0.099, "Educação": 0.0})
    insight = describe_contributions("IPCA", values, 0.20, OCTOBER)
    assert insight.title == "Maior pressão no IPCA de outubro veio de habitação e transportes"


def test_missing_group_or_unpublished_month():
    assert parse_contributions(_sidra(OCTOBER_GROUPS[:-1]), IPCA) is None
    assert parse_contributions(_sidra()[:1], IPCA) is None
    dots = _sidra()
    dots[1]["V"] = "..."
    assert parse_contributions(dots, IPCA) is None


def _http(answers):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        answer = answers[min(len(calls), len(answers)) - 1]
        return httpx.Response(answer) if isinstance(answer, int) else httpx.Response(200, json=answer)

    return httpx.Client(transport=httpx.MockTransport(handler)), calls


def test_fetch_waits_for_the_groups_table():
    http, calls = _http([_sidra()[:1], 503, _sidra()])
    waits = []
    values = fetch_contributions(IPCA, OCTOBER, http=http, sleep=waits.append)

    assert values["Alimentação e bebidas"] == pytest.approx(0.2237, abs=1e-4)
    assert len(calls) == 3 and waits == [15.0, 15.0]
    assert "/t/7060/" in calls[0] and "/p/202610/" in calls[0]


def test_fetch_gives_up_after_the_last_attempt():
    http, calls = _http([_sidra()[:1]])
    assert fetch_contributions(IPCA, OCTOBER, http=http, sleep=lambda _: None) is None
    assert len(calls) == 4


def test_title_lines_are_balanced():
    assert _wrap_title("Maior pressão no IPCA de outubro veio de alimentação") == [
        "Maior pressão no IPCA de", "outubro veio de alimentação",
    ]
    assert _wrap_title("IPCA em 12 meses fica em 4,63%") == ["IPCA em 12 meses fica em 4,63%"]


@pytest.mark.parametrize("rates", [
    [5.17] + [4.5] * 12 + [4.95],  # record inside the window
    [9.0] + [4.5] * 150 + [4.95],  # record older than the 10-year window
    list(range(1, 15)),            # highest of the whole series
    [4.0, 5.0] * 7,                # no record
])
def test_charts_are_jpg_and_leave_no_figure_open(rates):
    import matplotlib.pyplot as plt

    before = plt.get_fignums()
    chart = yearly_rate_chart(describe_yearly_rate("IPCA", _rates(rates)))
    groups = contributions_chart(describe_contributions("IPCA", parse_contributions(_sidra(), IPCA), 0.14, OCTOBER))
    assert chart.read(2) == groups.read(2) == b"\xff\xd8"
    assert plt.get_fignums() == before
