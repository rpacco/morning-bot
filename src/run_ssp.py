import logging
from src.ssp.ssp import wrangle_data
from src.ssp.build_messages import generate_tweet_text
from utils.delivery import deliver_draft
from src.ssp.gen_viz import gen_viz
from src.models import RunResult
from datetime import date, datetime


def is_previous_month(last: date, today: date) -> bool:
    """Whether the last available data is of the month before today's (just published)."""
    return (today.year * 12 + today.month) - (last.year * 12 + last.month) == 1


def run_ssp(logger: logging.Logger, already_posted: set[str]) -> RunResult:
    """
    Run the SSP crawler: fetch, visualize, and post the latest stolen vehicle data.

    Args:
        logger:         Configured logger.
        already_posted: Set of indicator names already posted today (from Firestore).

    Returns:
        RunResult with counts of processed, skipped, error, and no-data indicators.
    """
    logger.info("Starting SSP crawler")
    title = 'roubos'

    if title in already_posted:
        logger.info(f"Indicator already handled today: {title}")
        return RunResult(source="ssp", skipped=1)
    
    today = datetime.today().date()
    
    try:
        df = wrangle_data()
        
        if df.empty:
            logger.warning("No data returned from SSP crawler")
            return RunResult(source="ssp", no_data=1)
            
        if is_previous_month(df.index[-1].date(), today):
            twt_txt = generate_tweet_text(df)
            chart = gen_viz(df)
            deliver_draft("ssp", title, twt_txt, chart)
            chart.close()

            logger.info(f"Draft delivered for approval: {title}")
            return RunResult(source="ssp", processed=1)
        else:
            logger.info("SSP data nao atualizado na fonte")
            return RunResult(source="ssp", message="Source data not yet updated")
            
    except Exception as e:
        logger.error(f"Failed to process SSP indicator {title}: {e}")
        return RunResult(source="ssp", errors=1)

if __name__ == '__main__':
    import argparse
    from unittest.mock import patch
    from datetime import datetime

    parser = argparse.ArgumentParser(description="Run SSP crawler manually.")
    parser.add_argument('--date', type=str, help="Target date in YYYY-MM-DD format (default: today)")
    parser.add_argument('--dry-run', action='store_true', help="Do not send to Telegram or save to Firestore")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
    _logger = logging.getLogger("run_ssp_cli")

    target_date = datetime.strptime(args.date, "%Y-%m-%d") if args.date else datetime.today()
    _logger.info(f"Target date set to: {target_date.date()}")

    patchers = []
    
    if args.date:
        dt_patcher = patch('src.run_ssp.datetime')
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
        result = run_ssp(_logger, set())
        _logger.info(f"FINAL RESULT: {result.summary()}")
    finally:
        for p in patchers:
            p.stop()
