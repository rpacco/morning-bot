import logging
from src.ssp.ssp import wrangle_data
from src.ssp.build_messages import generate_tweet_text
from utils.twitter_client import create_tweet
from src.ssp.gen_viz import gen_viz
from src.models import RunResult
from utils.firestore_logs import mark_as_posted
from datetime import datetime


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
        logger.info(f"Indicator already tweeted: {title}")
        return RunResult(source="ssp", skipped=1)
    
    today = datetime.today().date()
    
    try:
        df = wrangle_data()
        
        if df.empty:
            logger.warning("No data returned from SSP crawler")
            return RunResult(source="ssp", no_data=1)
            
        # The SSP logic checks if the last available data matches exactly 1 month ago
        # (meaning the previous month's data was just published)
        if df.index[-1].date().month == (today.month + 12 - 1) % 12:
            twt_txt = generate_tweet_text(df)
            chart = gen_viz(df)
            create_tweet(text=twt_txt, image_path=title, image_buffer=chart)
            chart.close()

            logger.info(f"Tweet created and sent for {title}")
            mark_as_posted("ssp", title)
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
    parser.add_argument('--dry-run', action='store_true', help="Do not tweet or save to Firestore")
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
        _logger.info("DRY RUN ENABLED - Tweeting and DB updates are disabled.")
        tweet_patcher = patch('__main__.create_tweet')
        mock_tweet = tweet_patcher.start()
        def fake_tweet(text, image_path, image_buffer):
            _logger.info(f"WOULD TWEET:\n{text}\nIMAGE: {image_path}")
        mock_tweet.side_effect = fake_tweet
        patchers.append(tweet_patcher)

        db_patcher = patch('__main__.mark_as_posted')
        mock_db = db_patcher.start()
        def fake_db(provider, name):
            _logger.info(f"WOULD MARK DB: {provider} -> {name}")
        mock_db.side_effect = fake_db
        patchers.append(db_patcher)

    try:
        result = run_ssp(_logger, set())
        _logger.info(f"FINAL RESULT: {result.summary()}")
    finally:
        for p in patchers:
            p.stop()
