import io
import logging
import zipfile
from datetime import date
from unittest.mock import MagicMock

import numpy as np
import pytest

from src import run_ssp_phones as runner
from src.run_ssp import is_previous_month
from src.ssp import phones, ssp
from src.ssp.phone_charts import PIN_GAP, _center, district_map, evolution_chart, hours_chart, spread
from src.ssp.phone_insights import (
    DISTRICT_AREAS, DISTRICT_NAMES, PhoneTotals, describe_districts, describe_evolution, describe_hours, last_month, post_text,
)
from src.ssp.phones import Spreadsheet, count_reports, read_rows
from utils.engagement import search_terms
from utils.post_review import review_post_text

LOG = logging.getLogger("test_ssp_phones")


def report(number="1", **changes):
    row = {
        "NOME_DELEGACIA": "DELEGACIA ELETRONICA", "ANO_BO": "2026", "NUM_BO": number, "RUBRICA": "Roubo (art. 157)",
        "NOME_MUNICIPIO_CIRC": "S.PAULO", "NOME_DELEGACIA_CIRC": "04º D.P. CONSOLAÇÃO",
        "DATA_OCORRENCIA_BO": "46027", "HORA_OCORRENCIA": "0.89583333333333337", "MES_REGISTRO_BO": "1",
    }
    return {**row, **changes}


def totals(months=12, robbery=100, theft=200, districts=None, hour=20):
    """Totals with the same numbers every month."""
    hours = [0] * 168
    for day in range(7):
        hours[day * 24 + hour] = 10
    counts = {d: 10 for d in DISTRICT_NAMES} | (districts or {})
    return {str(m): {
        "state": {"Roubo": robbery, "Furto": theft}, "capital": {"Roubo": sum(counts.values()), "Furto": theft},
        "districts": counts, "hours": hours,
    } for m in range(1, months + 1)}


# ------------------------------------------------------------ spreadsheet


def workbook(rows):
    """A minimal .xlsx: shared strings, inline numbers and an empty cell."""
    strings, xml = [], []
    for n, row in enumerate(rows, 1):
        cells = []
        for i, value in enumerate(row):
            ref = f'r="{chr(65 + i)}{n}"'
            if value is None:
                cells.append(f'<c {ref} s="1"/>')
            elif isinstance(value, float):
                cells.append(f"<c {ref}><v>{value}</v></c>")
            else:
                strings.append(value)
                cells.append(f'<c {ref} t="s"><v>{len(strings) - 1}</v></c>')
        xml.append(f'<row r="{n}">{"".join(cells)}</row>')
    file = io.BytesIO()
    with zipfile.ZipFile(file, "w") as book:
        book.writestr("xl/sharedStrings.xml", "<sst>" + "".join(f"<si><t>{s}</t></si>" for s in strings) + "</sst>")
        book.writestr("xl/worksheets/sheet1.xml", "<worksheet/>")
        book.writestr("xl/worksheets/sheet2.xml", f"<worksheet><sheetData>{''.join(xml)}</sheetData></worksheet>")
    file.seek(0)
    return file


def test_read_rows_keeps_the_needed_columns():
    header = ["BAIRRO", *phones.COLUMNS]
    rows = list(read_rows(workbook([header, ["SE &amp; LUZ", "01º D.P. SE", 2026.0, "AA1", "Furto (art. 155)", "S.PAULO",
                                             "01º D.P. SE", 46027.0, None, 1.0]])))
    assert rows == [{
        "NOME_DELEGACIA": "01º D.P. SE", "ANO_BO": "2026.0", "NUM_BO": "AA1", "RUBRICA": "Furto (art. 155)",
        "NOME_MUNICIPIO_CIRC": "S.PAULO", "NOME_DELEGACIA_CIRC": "01º D.P. SE", "DATA_OCORRENCIA_BO": "46027.0",
        "MES_REGISTRO_BO": "1.0",
    }]


def test_read_rows_rejects_a_file_without_the_columns():
    with pytest.raises(ValueError, match="RUBRICA"):
        list(read_rows(workbook([["BAIRRO", "NUM_BO"], ["SE", "1"]])))


def test_reports_are_counted_once():
    months = count_reports(iter([
        report("1"), report("1"),  # two rows of the same report
        report("1", NOME_DELEGACIA="01º D.P. SE"),  # the number repeats in another station
        report("2", RUBRICA="Perda/Extravio"),
        report("3", RUBRICA="Furto (art. 155)"),
        report("4", NOME_MUNICIPIO_CIRC="GUARULHOS", NOME_DELEGACIA_CIRC="01º D.P. GUARULHOS"),
        report("5", NOME_DELEGACIA_CIRC="27º DP DR. IGNÁCIO FRANCISCO", HORA_OCORRENCIA="NULL", MES_REGISTRO_BO="2"),
    ]))
    assert months["1"]["state"] == {"Roubo": 3, "Furto": 1}
    assert months["1"]["capital"] == {"Roubo": 2, "Furto": 1}
    assert months["1"]["districts"] == {"4": 2}
    assert months["2"]["districts"] == {"27": 1}
    assert sum(months["2"]["hours"]) == 0
    # 46027 is Monday, 5 January 2026; 0.8958 of the day is 21h30
    assert months["1"]["hours"][21] == 2 and sum(months["1"]["hours"]) == 2


@pytest.mark.parametrize("status, headers, expected", [
    (200, {"content-type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "last-modified": "x"},
     Spreadsheet(2026, "x")),
    (404, {}, None),
    (200, {"content-type": "text/html"}, None),
])
def test_find_spreadsheet(monkeypatch, status, headers, expected):
    monkeypatch.setattr(phones.requests, "head", lambda *a, **k: MagicMock(status_code=status, headers=headers))
    assert phones.find_spreadsheet(2026) == expected


# --------------------------------------------------------------- insights


def test_every_district_has_a_name_and_an_area():
    assert len(DISTRICT_NAMES) == 93
    assert {str(a["district"]) for a in DISTRICT_AREAS if a["district"]} == set(DISTRICT_NAMES)


def test_last_month_refuses_doubtful_totals():
    assert last_month({}) is None
    assert last_month(totals(10)) == 10
    with pytest.raises(ValueError, match="missing"):
        last_month({m: v for m, v in totals(10).items() if m != "4"})
    partial = totals(10)
    partial["10"]["state"] = {"Roubo": 10, "Furto": 20}
    with pytest.raises(ValueError, match="incomplete"):
        last_month(partial)


def test_districts_title_lists_and_text():
    now = totals(10, districts={d: 8 for d in DISTRICT_NAMES} | {"4": 20, "11": 15, "37": 1})
    data = PhoneTotals(2026, 10, now, totals())
    insight = describe_districts(data)

    assert insight.title == (
        "Roubo de celular cai em 91 dos 93 distritos policiais da capital; Consolação e Santo Amaro têm as maiores altas"
    )
    assert insight.subtitle.endswith("jan–out de 2026 contra jan–out de 2025")
    assert insight.rises["diff"].to_dict() == {"4": 100, "11": 50}
    assert insight.falls.index[0] == "37" and len(insight.falls) == 5

    text = post_text(data, insight)
    assert "Maior alta: Consolação (+100)" in text and "não oficial" in text
    assert "🔻" in text and "queda de" in text
    review = review_post_text(text)
    assert review.errors == [] and review.warnings == []


@pytest.mark.parametrize("each, title", [
    (8, "Roubo de celular cai em todos os 93 distritos policiais da capital"),
    (12, "Roubo de celular sobe em todos os 93 distritos policiais da capital; "),
])
def test_districts_all_in_one_direction(each, title):
    data = PhoneTotals(2027, 1, totals(1, districts=dict.fromkeys(DISTRICT_NAMES, each)), totals())
    insight = describe_districts(data)
    assert insight.title.startswith(title)
    assert insight.subtitle.endswith("jan de 2027 contra jan de 2026")
    assert insight.rises.empty == (each == 8) and insight.falls.empty == (each == 12)
    assert district_map(insight).getvalue()[:2] == b"\xff\xd8"


def test_evolution_titles():
    data = PhoneTotals(2026, 10, totals(10, robbery=80, theft=200), totals())
    assert describe_evolution(data).title == "Roubos de celular caem 20,0% em SP no ano; furtos ficam estáveis"


@pytest.mark.parametrize("year, month, hour, words", [
    (2026, 10, 21, "nov/25 a out/26"), (2026, 12, 21, "jan/26 a dez/26"),
])
def test_hours_use_the_last_12_months(year, month, hour, words):
    insight = describe_hours(PhoneTotals(year, month, totals(month, hour=hour), totals(hour=hour)))
    assert words in insight.detail and insight.detail.startswith("100%")
    assert abs(insight.share.to_numpy().sum() - 100) < 1e-6


def test_hours_window_can_cross_midnight():
    now = totals(12, hour=23)
    for month in now.values():
        month["hours"][2] = month["hours"][26] = 50
    title = describe_hours(PhoneTotals(2026, 12, now, totals())).title
    assert title.endswith("entre 22h e 3h")


# ----------------------------------------------------------------- charts


def test_charts_are_drawn_with_a_single_month():
    data = PhoneTotals(2027, 1, totals(1), totals())
    for chart in (evolution_chart(describe_evolution(data), 2027), hours_chart(describe_hours(data))):
        assert chart.getvalue()[:2] == b"\xff\xd8"


def test_pins_of_small_neighbours_do_not_overlap():
    points = spread(np.array([_center(d) for d in ("1", "3", "4", "5", "77")]) * [1100, 1200], PIN_GAP)
    gaps = [((a - b) ** 2).sum() ** .5 for i, a in enumerate(points) for b in points[:i]]
    assert min(gaps) >= PIN_GAP - 0.5


# ----------------------------------------------------------------- runner


@pytest.fixture
def bot(monkeypatch):
    """The runner with an SSP that has 2025 and 2026 (up to October) and an in-memory state."""
    class Bot:
        state, drafts, options, downloads = {}, [], [], []
        files = {2025: "a", 2026: "b"}
        data = {2025: totals(), 2026: totals(10, districts={"4": 20, "11": 15})}

        def run(self, today=date(2026, 12, 22), posted=()):
            return runner.run_ssp_phones(LOG, set(posted), today)

    b = Bot()
    b.state, b.drafts, b.options, b.downloads = {}, [], [], []
    b.files, b.data = dict(Bot.files), dict(Bot.data)

    def download(year):
        b.downloads.append(year)
        if isinstance(b.data[year], Exception):
            raise b.data[year]
        return b.data[year]

    monkeypatch.setattr(runner, "find_spreadsheet", lambda y: Spreadsheet(y, b.files[y]) if y in b.files else None)
    monkeypatch.setattr(runner, "download_totals", download)
    monkeypatch.setattr(runner, "get_state", b.state.get)
    monkeypatch.setattr(runner, "save_state", b.state.__setitem__)
    monkeypatch.setattr(runner, "deliver_draft", lambda *a, **k: b.drafts.append(a))
    monkeypatch.setattr(runner, "deliver_chart_option", lambda *a: b.options.append(a))
    return b


def test_reads_one_file_per_run_and_delivers_once(bot):
    assert bot.run().processed == 0 and bot.downloads == [2026] and not bot.drafts
    assert bot.run().processed == 1 and bot.downloads == [2026, 2025]
    assert len(bot.drafts) == 1 and len(bot.options) == 2

    assert bot.run().message == "No new month"  # the next day
    assert bot.run(posted=[runner.INDICATOR]).skipped == 1
    assert len(bot.drafts) == 1 and len(bot.downloads) == 2


def test_revision_without_a_new_month_is_not_delivered(bot):
    bot.run(), bot.run()
    bot.files[2026] = "c"
    assert bot.run().message == "No new month"
    assert bot.downloads == [2026, 2025, 2026]


def test_december_is_delivered_in_january(bot):
    bot.data[2026] = totals(12)
    for _ in range(2):
        result = bot.run(date(2027, 1, 28))
    assert result.processed == 1 and bot.state[runner.DELIVERED] == {"month": "2026-12"}


def test_current_month_is_ignored(bot):
    bot.run(date(2026, 10, 30)), bot.run(date(2026, 10, 30))
    assert bot.state[runner.DELIVERED] == {"month": "2026-09"}


def test_unreadable_file_is_not_downloaded_again(bot):
    bot.data[2026] = ValueError("columns")
    assert bot.run().errors == 1 and bot.run().errors == 1
    assert bot.downloads == [2026]


def test_failed_download_is_tried_again(bot):
    bot.data[2026] = ConnectionError("reset")
    assert bot.run().errors == 1 and bot.run().errors == 1
    assert bot.downloads == [2026, 2026]


def test_failed_delivery_is_tried_again(bot, monkeypatch):
    bot.run()
    monkeypatch.setattr(runner, "deliver_draft", MagicMock(side_effect=RuntimeError("telegram")))
    assert bot.run().errors == 1 and runner.DELIVERED not in bot.state


def test_failed_option_keeps_the_draft(bot, monkeypatch):
    monkeypatch.setattr(runner, "hours_chart", MagicMock(side_effect=RuntimeError("x")))
    bot.run()
    assert bot.run().processed == 1 and len(bot.options) == 1


def test_search_buttons_are_about_phones():
    assert '"roubo de celular"' in search_terms(runner.INDICATOR)


# ------------------------------------------------- monthly robberies (run_ssp)


@pytest.mark.parametrize("last, today, expected", [
    (date(2026, 10, 1), date(2026, 11, 26), True),
    (date(2026, 12, 1), date(2027, 1, 26), True),
    (date(2026, 11, 1), date(2027, 1, 26), False),
    (date(2025, 10, 1), date(2026, 11, 26), False),
])
def test_is_previous_month(last, today, expected):
    assert is_previous_month(last, today) is expected


def test_year_without_data_is_skipped(monkeypatch):
    monkeypatch.setattr(ssp.requests, "get", lambda url: MagicMock(content=b'{"success":true,"data":[]}'))
    assert ssp.get_data("2027", "ESTADO", "0") is None
