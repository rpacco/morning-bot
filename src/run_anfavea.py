import logging
from datetime import datetime
from dateutil.relativedelta import relativedelta
from src.anfavea.anfa_calendar import check_release_date
from src.anfavea.anfa import get_xls_link, read_excel
from src.anfavea.tweet import twt_text, create_tweet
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