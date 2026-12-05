"""
IBGE release calendar.

Reads the official calendar API (servicodados.ibge.gov.br/api/v3/calendario)
and returns the catalogued indicators released today. The HTML calendar page
(ibge.gov.br/calendario/mensal.html) answers 403 to automated clients since
late 2026, so it is no longer used.
"""
import logging
from datetime import date, datetime

import httpx
import pandas as pd

CALENDAR_API = "https://servicodados.ibge.gov.br/api/v3/calendario/"
CATALOG_PATH = "src/ibge/cat_ibge.csv"


def fetch_calendar(day: date, logger: logging.Logger = None) -> list[dict]:
    """Return the calendar API items released on `day`."""
    api_day = day.strftime("%m-%d-%Y")  # the API expects MM-DD-YYYY
    if logger:
        logger.info(f"Fetching IBGE calendar for {day} from {CALENDAR_API}")

    with httpx.Client(follow_redirects=True, timeout=30) as client:
        response = client.get(CALENDAR_API, params={"de": api_day, "ate": api_day, "qtd": 100})
        response.raise_for_status()
        return response.json().get("items", [])


def _reference_month(item: dict) -> pd.Timestamp | None:
    """Last month covered by the release (the end of the range, if there is one)."""
    year, month = item.get("ano_referencia_fim"), item.get("mes_referencia_fim")
    if not (year and month):
        year, month = item.get("ano_referencia_inicio"), item.get("mes_referencia_inicio")
    if not (year and month):
        return None
    return pd.Timestamp(year=int(year), month=int(month), day=1)


def parse_calendar(items: list[dict], day: date, logger: logging.Logger = None) -> pd.DataFrame:
    """Keep the catalogued indicators released on `day`, with their SIDRA parameters."""
    rows = []
    for item in items:
        released = pd.to_datetime(item["data_divulgacao"], format="%d/%m/%Y %H:%M:%S")
        reference = _reference_month(item)
        if released.date() != day or reference is None:
            continue
        rows.append({
            "title": item["titulo"].strip(),
            "divulgacao": released.normalize(),
            "referencia": reference,
        })

    if logger:
        logger.info(f"{len(rows)} IBGE releases on {day}")
    if not rows:
        return pd.DataFrame()

    catalog = pd.read_csv(CATALOG_PATH, delimiter=",", dtype=str)
    df = pd.DataFrame(rows).merge(catalog, left_on="title", right_on="indicator", how="inner")
    df = df.drop(columns="indicator").dropna()
    return df.set_index("divulgacao").sort_index()


def run_crawler(logger: logging.Logger = None, **kwargs) -> pd.DataFrame | None:
    """Catalogued IBGE indicators released today, or None if there are none."""
    if logger:
        logger.info("Starting IBGE Crawler execution.")

    today = datetime.today().date()
    try:
        df = parse_calendar(fetch_calendar(today, logger), today, logger)
    except Exception as e:
        if logger:
            logger.error(f"Error during IBGE crawler execution: {e}")
        return None

    if df.empty:
        if logger:
            logger.info(f"No catalogued IBGE indicator released on {today}")
        return None

    if logger:
        logger.info(f"{len(df)} indicators release predicted for today")
    return df


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
    _logger = logging.getLogger("ibge_sched_test")
    df_sched = run_crawler(logger=_logger)
    print("\n=== IBGE Sched Test ===")
    print(df_sched)
