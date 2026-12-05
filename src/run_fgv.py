import logging
import pandas as pd
from src.fgv_ibre.fgv_sched import run_crawler
from src.fgv_ibre.fgv_sgs import SGS_SERIES, describe_base, get_fgv_from_sgs
from src.fgv_ibre.gen_viz import chart_viz
from src.fgv_ibre.build_messages import gen_text
from utils.delivery import deliver_draft
from src.models import RunResult

# The SGS publishes monthly changes rounded to 2 decimals, so the 12-month
# change rebuilt from them can be off by a few hundredths (IGP-DI out/2026:
# 5.00% here, 5.03% in the FGV release).
SGS_ROUNDING_NOTE = (
    "Variação em 12 meses calculada a partir das taxas mensais arredondadas do SGS/BCB: "
    "pode diferir alguns centésimos do release do FGV. Confira antes de postar."
)


def _join(names: list[str]) -> str:
    """'A', 'A e B', 'A, B e C'."""
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} e {names[-1]}"


def run_fgv_scheduler(logger: logging.Logger, already_posted: set[str]) -> RunResult:
    """
    Run the FGV/IBRE scheduler: for each indicator released today, fetch the
    data, build the text and chart, and deliver the draft for approval.

    The FGV IBRE data portal now requires a captcha and multi-factor login,
    so the data comes from the BCB SGS copies listed in fgv_sgs.SGS_SERIES.
    Indicators without a public copy are logged and counted as no_data.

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
            logger.info("Indicator already handled today: %s", title)
            result.skipped += 1
            continue

        columns = SGS_SERIES.get(title)
        if not columns:
            logger.warning("No public source for FGV indicator %s (the FGV portal needs captcha + MFA)", title)
            result.no_data += 1
            continue

        ref_date = pd.to_datetime(row['reference']).date()
        name = row['name']
        emojis = row['emojis']

        # Some components have no verified SGS copy; describe only what is shown.
        shown = list(columns)
        complete = shown == list(row['meta'])
        text_title = title if complete else f"{name}: {_join(shown)}"
        subtitle = row['subtitle'] if complete else _join(shown)

        logger.info("Fetching %s from the BCB SGS", title)
        try:
            result_df = get_fgv_from_sgs(columns, ref_date, logger)

            if result_df is None or result_df.empty:
                result.no_data += 1
                continue

            twt_text = gen_text(result_df, text_title, emojis)
            img_buff = chart_viz(result_df, name, f"{subtitle} ({describe_base(result_df)})", logger)
            deliver_draft("fgv", title, twt_text, img_buff, notes=[SGS_ROUNDING_NOTE])
            img_buff.close()
            logger.info("Draft delivered for approval: %s", title)
            result.processed += 1
        except Exception as e:
            logger.error("Failed to process FGV indicator %s: %s", title, e)
            result.errors += 1

    return result


if __name__ == "__main__":
    _logger = logging.getLogger(__name__)
    logging.basicConfig(level=logging.INFO)
    run_result = run_fgv_scheduler(_logger, set())
    _logger.info(run_result.summary())
