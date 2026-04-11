from src.abicom.ppi import PpiCrawler
from src.abicom.gen_viz import gen_text, gen_graph
from utils.twitter_client import create_tweet
from utils.bq_conn import get_data_from_bq_table, upsert_bq_table
from utils.firestore_logs import mark_as_posted
from src.models import RunResult
from datetime import datetime, timedelta
import pandas as pd
import os
import logging

logger = logging.getLogger(__name__)


def run_ppi(logger: logging.Logger, already_posted: set[str]) -> RunResult:
    """
    Run the ABICOM PPI crawler: fetch, visualize, and post each fuel indicator.

    Args:
        logger:         Configured logger.
        already_posted: Set of indicator names already posted today (from Firestore).

    Returns:
        RunResult with counts of processed, skipped, and error indicators.
    """
    logger.info("Starting ABICOM PPI crawler")

    PROJECT_ID = os.environ.get('PROJECT_ID')
    DATASET_ID = os.environ.get('DATASET_ID')
    TABLE_ID = os.environ.get('TABLE_ID')

    combs = ['diesel_pct', 'gasolina_pct']
    result = RunResult(source="abicom")

    pending = [c for c in combs if c not in already_posted]
    result.skipped = len(combs) - len(pending)

    if not pending:
        logger.info("ABICOM PPI data already tweeted for all indicators.")
        return result

    today = datetime.today().date()

    df_raw = get_data_from_bq_table(project_id=PROJECT_ID, dataset_id=DATASET_ID, table_id=TABLE_ID)
    start_date = df_raw.index[-1].date() if not df_raw.empty else today - timedelta(5)

    crawler = PpiCrawler(start_date)
    data = crawler.run()

    if data is None:
        logger.warning("ABICOM PPI crawler returned no data.")
        result.no_data = len(pending)
        return result

    df_new = pd.DataFrame(data)
    df_new.set_index('date', inplace=True)
    df_new.index = pd.to_datetime(df_new.index)
    df_updated = df_new.combine_first(df_raw).dropna()

    for comb in pending:
        try:
            if df_updated.empty or df_updated.index[-1].date() != today:
                logger.warning("No new or updated data available for today.")
                result.no_data += 1
                continue

            twt_txt = gen_text(df_updated, comb)
            chart = gen_graph(df_updated, comb)
            create_tweet(text=twt_txt, image_path=comb, image_buffer=chart)
            chart.close()

            logger.info("Tweet created and sent for %s", comb)
            mark_as_posted("abicom", comb)
            result.processed += 1
        except Exception as e:
            logger.error("Failed to process indicator %s: %s", comb, e)
            result.errors += 1

    if result.processed == len(pending):
        upsert_bq_table(PROJECT_ID, DATASET_ID, TABLE_ID, data)

    return result


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _logger = logging.getLogger(__name__)
    run_result = run_ppi(_logger, set())
    _logger.info(run_result.summary())
