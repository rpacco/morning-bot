import logging
from datetime import datetime
from dateutil.relativedelta import relativedelta
from src.anfavea.anfa_calendar import check_release_date
from src.anfavea.anfa import get_xls_link, read_excel
from src.anfavea.build_messages import twt_text
from utils.twitter_client import create_tweet
from src.anfavea.gen_viz import viz_anfavea
from src.models import RunResult
from utils.firestore_logs import mark_as_posted


def run_anfa(logger: logging.Logger, already_posted: set[str]) -> RunResult:
    """
    Run the ANFAVEA scheduler crawler: fetch, visualize, and post the indicator.

    Args:
        logger:         Configured logger.
        already_posted: Set of indicator names already posted today (from Firestore).

    Returns:
        RunResult with counts of processed, skipped, and error indicators.
    """
    logger.info("Starting ANFAVEA scheduler crawler")
    today = datetime.today().date()
    title = 'anfavea'

    if title in already_posted:
        logger.info("Indicator already tweeted: %s", title)
        return RunResult(source="anfavea", skipped=1)

    release_date = check_release_date()
    if release_date != today:
        logger.info("Today is not the ANFAVEA release date (expected %s).", release_date)
        return RunResult(source="anfavea", message="Not release date")

    try:
        link = get_xls_link()
        df = read_excel(link)
        last_db_date = df.index[-1].month
        last_release_date = (today - relativedelta(months=1)).month

        if last_db_date != last_release_date:
            logger.warning("ANFAVEA data not yet updated on source (expected month %s, got %s).",
                           last_release_date, last_db_date)
            return RunResult(source="anfavea", message="Source data not yet updated")

        text = twt_text(df)
        img_buff = viz_anfavea(df)
        create_tweet(text=text, image_path=f"{title}", image_buffer=img_buff)
        img_buff.close()

        logger.info("Tweet created and sent for %s", title)
        mark_as_posted("anfavea", title)
        return RunResult(source="anfavea", processed=1)

    except Exception as e:
        logger.error("Unexpected error while processing %s: %s", title, e)
        return RunResult(source="anfavea", errors=1)

if __name__ == '__main__':
    import argparse
    from unittest.mock import patch
    from datetime import datetime

    parser = argparse.ArgumentParser(description="Run ANFAVEA crawler manually.")
    parser.add_argument('--date', type=str, help="Target date in YYYY-MM-DD format (default: today)")
    parser.add_argument('--dry-run', action='store_true', help="Do not tweet or save to Firestore")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
    _logger = logging.getLogger("run_anfa_cli")

    target_date = datetime.strptime(args.date, "%Y-%m-%d") if args.date else datetime.today()
    _logger.info(f"Target date set to: {target_date.date()}")

    patchers = []
    
    if args.date:
        dt_patcher1 = patch('src.run_anfavea.datetime')
        mock_dt1 = dt_patcher1.start()
        mock_dt1.today.return_value = target_date
        patchers.append(dt_patcher1)
        
        dt_patcher2 = patch('src.anfavea.anfa_calendar.datetime')
        mock_dt2 = dt_patcher2.start()
        mock_dt2.today.return_value = target_date
        patchers.append(dt_patcher2)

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
        result = run_anfa(_logger, set())
        _logger.info(f"FINAL RESULT: {result.summary()}")
    finally:
        for p in patchers:
            p.stop()