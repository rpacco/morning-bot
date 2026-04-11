import logging
import pandas as pd
from src.ibge.ibge import get_ibge_index
from src.ibge.ibge_sched import run_crawler
from src.ibge.gen_viz import wrangle, gen_chart
from src.ibge.tweet import gen_text, create_tweet
from src.models import RunResult
from utils.firestore_logs import mark_as_posted


def run_ibge(logger: logging.Logger, already_posted: set[str]) -> RunResult:
    """
    Run the IBGE scheduler crawler: fetch, visualize, and post each indicator.

    Args:
        logger:         Configured logger.
        already_posted: Set of indicator names already posted today (from Firestore).

    Returns:
        RunResult with counts of processed, skipped, error, and no-data indicators.
    """
    logger.info("Starting IBGE scheduler crawler")

    df = run_crawler(logger=logger)

    if df is None or df.empty:
        logger.warning("IBGE scheduler returned no data.")
        return RunResult(source="ibge", message="No IBGE data to process")

    df = df.apply(lambda x: x.map(lambda y: y.isoformat() if isinstance(y, pd.Timestamp) else y))

    result = RunResult(source="ibge")

    for _, row in df.iterrows():
        name = row['name']
        if name in already_posted:
            logger.info("Indicator already tweeted: %s", name)
            result.skipped += 1
            continue

        title = row['title']
        reference = pd.to_datetime(row['referencia'])
        table = row['table']
        v = row['v']
        d = row['d']
        subtitle = row['subtitle']

        logger.info("Running IBGE crawler for %s", name)
        try:
            df_raw = get_ibge_index(title, reference, table, v, d, name)
            df_clean = wrangle(df_raw)

            if df_clean.empty:
                logger.warning("No data returned for cleaning for %s", name)
                result.no_data += 1
                continue

            twt_text = gen_text(df_clean, f"{name}")
            chart = gen_chart(df_clean, name, subtitle)
            create_tweet(twt_text, image_path=f"{name}", image_buffer=chart)
            chart.close()

            logger.info("Tweet created and sent for %s", name)
            mark_as_posted("ibge", name)
            result.processed += 1
        except Exception as e:
            logger.error("Failed to process indicator %s: %s", name, e)
            result.errors += 1

    return result