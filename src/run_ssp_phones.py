"""
Monthly charts of stolen phones in São Paulo (src/ssp/phones.py).

There is no release calendar, so every run asks the SSP whether a spreadsheet
changed. A changed file is reduced to monthly totals kept in Firestore, at most
one file per run: reading one takes a minute or two of the function's CPU, and
the scheduler waits 3 minutes. Once the totals are up to date and have a new
month, the map goes out as a draft and the other two charts as options.
"""
import json
import logging
from datetime import date

from src.models import RunResult
from src.ssp.phone_charts import district_map, evolution_chart, hours_chart
from src.ssp.phone_insights import (
    PhoneTotals, describe_districts, describe_evolution, describe_hours, last_month, post_text,
)
from src.ssp.phones import Spreadsheet, download_totals, find_spreadsheet
from utils.delivery import deliver_chart_option, deliver_draft
from utils.firestore_logs import get_state, save_state

INDICATOR = "Celulares roubados na capital"
DELIVERED = "ssp_phones_delivered"
NOTES = ["A SSP avisa que esta base não é estatística oficial e revisa os meses anteriores."]


class _Reader:
    """Monthly totals of a spreadsheet: from Firestore, or from the file if it changed."""

    def __init__(self, logger: logging.Logger, max_files: int):
        self.logger, self.files_left = logger, max_files

    def totals(self, sheet: Spreadsheet) -> dict | None:
        """None if the file changed but has to wait for the next run."""
        key = f"ssp_phones_{sheet.year}"
        saved = get_state(key)
        if not saved or saved.get("version") != sheet.version:
            if not self.files_left:
                return None
            self.files_left -= 1
            self.logger.info("Reading the SSP phone spreadsheet of %s (%s)", sheet.year, sheet.version)
            try:
                saved = {"version": sheet.version, "totals": json.dumps(download_totals(sheet.year)), "error": None}
            except (KeyError, ValueError) as exc:
                # A file in another format stays so until the SSP replaces it:
                # remember it instead of downloading 100 MB again every 5 minutes.
                saved = {"version": sheet.version, "totals": None, "error": str(exc)}
            save_state(key, saved)
        if saved.get("error"):
            raise ValueError(f"SSP phone spreadsheet of {sheet.year} could not be read: {saved['error']}")
        return json.loads(saved["totals"])


def _load(reader: _Reader, today: date) -> PhoneTotals | None:
    """The totals to chart, or None if some file still has to be read in the next run."""
    for year in (today.year, today.year - 1):
        sheet = find_spreadsheet(year)
        if sheet is None:
            continue
        current = reader.totals(sheet)
        if current is None:
            return None
        # A month is only whole once it is over.
        current = {m: v for m, v in current.items() if (year, int(m)) < (today.year, today.month)}
        month = last_month(current)
        if month is None:
            continue
        before = find_spreadsheet(year - 1)
        if before is None:
            raise ValueError(f"SSP phone spreadsheet of {year - 1} not found")
        previous = reader.totals(before)
        return None if previous is None else PhoneTotals(year, month, current, previous)
    raise ValueError("No SSP phone spreadsheet found")


def run_ssp_phones(logger: logging.Logger, already_posted: set[str], today: date | None = None, max_files: int = 1) -> RunResult:
    """
    Deliver the stolen phones charts when the SSP publishes a new month.

    Args:
        logger:         Configured logger.
        already_posted: Set of indicator names already posted today (from Firestore).
        today:          Reference date (default: today).
        max_files:      Spreadsheets that may be read in this run.
    """
    if INDICATOR in already_posted:
        return RunResult(source="ssp_phones", skipped=1)
    try:
        data = _load(_Reader(logger, max_files), today or date.today())
        if data is None:
            return RunResult(source="ssp_phones", message="Another spreadsheet will be read in the next run")
        month = f"{data.year}-{data.month:02d}"
        if month <= (get_state(DELIVERED) or {}).get("month", ""):
            return RunResult(source="ssp_phones", message="No new month")

        districts = describe_districts(data)
        chart = district_map(districts)
        deliver_draft("ssp", INDICATOR, post_text(data, districts), chart, notes=NOTES)
        chart.close()
        save_state(DELIVERED, {"month": month})
        logger.info("Draft delivered for approval: %s (%s)", INDICATOR, month)
    except Exception as e:
        logger.error("Failed to process SSP phones: %s", e, exc_info=True)
        return RunResult(source="ssp_phones", errors=1)

    _send_options(data, logger)
    return RunResult(source="ssp_phones", processed=1)


def _send_options(data: PhoneTotals, logger: logging.Logger) -> None:
    """The other charts are optional: a failure is logged and the draft stays."""
    def hours():
        insight = describe_hours(data)
        return insight, hours_chart(insight)

    def evolution():
        insight = describe_evolution(data)
        return insight, evolution_chart(insight, data.year)

    for build in (hours, evolution):
        try:
            insight, chart = build()
            deliver_chart_option("ssp", INDICATOR, chart, insight.title, insight.detail)
            chart.close()
        except Exception as e:
            logger.warning("Chart option %s failed for %s: %s", build.__name__, INDICATOR, e, exc_info=True)


if __name__ == "__main__":
    import argparse
    from pathlib import Path
    from unittest.mock import patch

    from src.ssp.phones import count_reports, read_rows
    from utils.post_review import review_post_text

    parser = argparse.ArgumentParser(description="Simulate the stolen phones charts; nothing is sent or recorded.")
    parser.add_argument("--dry-run", action="store_true", required=True, help="Required: this command only simulates")
    parser.add_argument("--date", type=date.fromisoformat, help="Reference date, YYYY-MM-DD (default: today)")
    parser.add_argument("--files", type=Path, help="Folder with cel_<year>.xlsx, to avoid downloading them again")
    parser.add_argument("--out", type=Path, help="Folder where the charts are saved")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
    log = logging.getLogger("run_ssp_phones_cli")

    state: dict[str, dict] = {}

    def save(name, chart):
        if args.out:
            (args.out / f"{name}.jpg").write_bytes(chart.getvalue())

    def fake_draft(source, indicator, text, chart, notes=()):
        save("mapa", chart)
        log.info("WOULD DELIVER [%s] %s:\n%s\nREVIEW: %s", source, indicator, text, review_post_text(text))

    def fake_option(source, indicator, chart, title, detail=""):
        save("horario" if "concentram" in title else "evolucao", chart)
        log.info("WOULD DELIVER CHART OPTION: %s. %s", title, detail)

    def local_totals(year):
        with open(args.files / f"cel_{year}.xlsx", "rb") as file:
            return count_reports(read_rows(file))

    here = "__main__"
    with patch(f"{here}.get_state", state.get), patch(f"{here}.save_state", state.__setitem__), \
            patch(f"{here}.deliver_draft", fake_draft), patch(f"{here}.deliver_chart_option", fake_option), \
            patch(f"{here}.download_totals", local_totals if args.files else download_totals):
        print(run_ssp_phones(log, set(), args.date, max_files=3).summary())
