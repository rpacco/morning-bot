import logging
import pandas as pd
from src.ibge.ibge import get_ibge_index
from src.ibge.ibge_sched import run_crawler
from src.ibge.gen_viz import wrangle, gen_chart
from src.ibge.build_messages import gen_text
from utils.delivery import deliver_draft
from src.models import RunResult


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
            logger.info("Indicator already handled today: %s", name)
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
            if df_raw is None:
                # SIDRA's latest period is not the release's reference period:
                # usually SIDRA has not been updated yet on the release day
                logger.warning("SIDRA latest period is not the release reference for %s (%s)", name, reference.date())
                result.no_data += 1
                continue

            df_clean = wrangle(df_raw)

            if df_clean.empty:
                logger.warning("No data returned for cleaning for %s", name)
                result.no_data += 1
                continue

            twt_text = gen_text(df_clean, f"{name}")
            chart = gen_chart(df_clean, name, subtitle)
            deliver_draft("ibge", name, twt_text, chart)
            chart.close()

            logger.info("Draft delivered for approval: %s", name)
            result.processed += 1
        except Exception as e:
            logger.error("Failed to process indicator %s: %s", name, e, exc_info=True)
            result.errors += 1

    return result

if __name__ == '__main__':
    import argparse
    from unittest.mock import patch
    from datetime import datetime

    parser = argparse.ArgumentParser(description="Run IBGE crawler manually.")
    parser.add_argument('--date', type=str, help="Target date in YYYY-MM-DD format (default: today)")
    parser.add_argument('--dry-run', action='store_true', help="Do not send to Telegram or save to Firestore")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
    _logger = logging.getLogger("run_ibge_cli")

    target_date = datetime.strptime(args.date, "%Y-%m-%d") if args.date else datetime.today()
    _logger.info(f"Target date set to: {target_date.date()}")

    patchers = []
    
    if args.date:
        dt_patcher = patch('src.ibge.ibge_sched.datetime')
        mock_dt = dt_patcher.start()
        mock_dt.today.return_value = target_date
        patchers.append(dt_patcher)

    if args.dry_run:
        from utils.post_review import review_post_text
        _logger.info("DRY RUN ENABLED - Telegram delivery and DB updates are disabled.")
        delivery_patcher = patch('__main__.deliver_draft')
        mock_delivery = delivery_patcher.start()
        def fake_deliver(source, indicator, text, image_buffer):
            review = review_post_text(text)
            _logger.info(f"WOULD DELIVER [{source}] {indicator}:\n{text}\nREVIEW: errors={review.errors} warnings={review.warnings}")
            return review
        mock_delivery.side_effect = fake_deliver
        patchers.append(delivery_patcher)

    try:
        result = run_ibge(_logger, set())
        _logger.info(f"FINAL RESULT: {result.summary()}")
    finally:
        for p in patchers:
            p.stop()