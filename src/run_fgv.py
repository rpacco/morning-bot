import logging
import pandas as pd
import os
from src.fgv_ibre.client_login import FGVPortalClient
from src.fgv_ibre.fgv_ibre import FGVSpider
from src.fgv_ibre.fgv_sched import run_crawler
from src.fgv_ibre.gen_viz import chart_viz
from src.fgv_ibre.build_messages import gen_text
from utils.twitter_client import create_tweet
from src.models import RunResult
from utils.firestore_logs import mark_as_posted


def run_fgv_scheduler(logger: logging.Logger, already_posted: set[str]) -> RunResult:
    """
    Run the FGV/IBRE scheduler: fetch, visualize, and post each indicator.

    Args:
        logger:         Configured logger (from utils.logging_config).
        already_posted: Set of indicator names already posted today (from Firestore).

    Returns:
        RunResult with counts of processed, skipped, error, and no-data indicators.
    """
    logger.info("Starting FGV scheduler crawler")

    df = run_crawler(logger=logger)

    if df is None or df.empty:
        logger.warning("FGV scheduler returned no data.")
        return RunResult(source="fgv", message="No FGV data to process")

    df = df.apply(lambda x: x.map(lambda y: y.isoformat() if isinstance(y, pd.Timestamp) else y))

    result = RunResult(source="fgv")

    for _, row in df.iterrows():
        title = row['title']
        if title in already_posted:
            logger.info("Indicator already tweeted: %s", title)
            result.skipped += 1
            continue

        codes = row['codes']
        ct_titles = row['meta']
        ref_date = pd.to_datetime(row['reference']).date()
        name = row['name']
        subtitle = row['subtitle']
        emojis = row['emojis']

        logger.info("Running FGVSpider for %s", title)
        try:
            fgv_user = os.environ.get("FGV_USER")
            fgv_password = os.environ.get("FGV_PASSWORD")
            fgv_portal = FGVPortalClient(gcp_logging_client=logger)
            client = fgv_portal.login(fgv_user, fgv_password)
            logger.debug("FGV client obtained: %s", client)

            spider = FGVSpider(client=client, serie=codes, columns=ct_titles, logger=logger, ref_date=ref_date)
            result_df = spider.run()
            logger.debug("Spider result for %s: %s", title, result_df)

            if result_df is None or result_df.empty:
                logger.warning("Spider returned no data for %s", title)
                result.no_data += 1
                continue

            try:
                twt_text = gen_text(result_df, title, emojis)
                img_buff = chart_viz(result_df, name, subtitle, logger)
                create_tweet(text=twt_text, image_path=f"{title}", image_buffer=img_buff)
                img_buff.close()
                logger.info("Tweet created and sent for %s", title)
                mark_as_posted("fgv", title)
                result.processed += 1
            except Exception as e:
                logger.error("Failed to tweet data of indicator: %s - %s", title, e)
                result.errors += 1
        except Exception as e:
            logger.error("Unexpected error while processing %s: %s", title, e)
            result.errors += 1

    return result


if __name__ == "__main__":
    _logger = logging.getLogger(__name__)
    logging.basicConfig(level=logging.INFO)
    run_result = run_fgv_scheduler(_logger, set())
    _logger.info(run_result.summary())