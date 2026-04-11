import logging
import pandas as pd
from src.bcb.bcb_sched import bcb_calendar
from src.bcb.bcb import get_bc_serie
from src.bcb.tweet import (
    text_fiscais, text_pct, text_cambio, create_tweet, text_credito,
    text_juros, text_credito_livredir, text_correntes, text_m2
)
from src.bcb.gen_viz import (
    viz_fiscais, viz_pct, viz_cambio, viz_externo, viz_credito,
    viz_juros, viz_credito_livredir, viz_correntes, viz_m2
)
from src.models import RunResult
from utils.firestore_logs import mark_as_posted


_VIZ_FUNCTIONS = {
    "viz_fiscais": viz_fiscais,
    "viz_pct": viz_pct,
    "viz_cambio": viz_cambio,
    "viz_externo": viz_externo,
    "viz_credito": viz_credito,
    "viz_juros": viz_juros,
    "viz_credito_livredir": viz_credito_livredir,
    "viz_correntes": viz_correntes,
    "viz_m2": viz_m2,
}

_TXT_FUNCTIONS = {
    "text_fiscais": text_fiscais,
    "text_pct": text_pct,
    "text_cambio": text_cambio,
    "text_credito": text_credito,
    "text_juros": text_juros,
    "text_credito_livredir": text_credito_livredir,
    "text_correntes": text_correntes,
    "text_m2": text_m2,
}


def run_bcb(logger: logging.Logger, already_posted: set[str]) -> RunResult:
    """
    Run the BCB scheduler crawler: fetch, visualize, and post each indicator.

    Args:
        logger:         Configured logger.
        already_posted: Set of indicator names already posted today (from Firestore).

    Returns:
        RunResult with counts of processed, skipped, error, and no-data indicators.
    """
    logger.info("Starting BCB scheduler crawler")

    cat_bcb = pd.read_json('src/bcb/cat_bcb.json')

    try:
        calendar_df = bcb_calendar('mes', logger=logger)
        if calendar_df is not None:
            df = calendar_df.merge(cat_bcb, on='evento')
        else:
            logger.warning("BCB calendar returned None")
            df = pd.DataFrame()
    except Exception as e:
        logger.error("Error fetching or merging BCB calendar: %s", e)
        df = pd.DataFrame()

    if df.empty:
        logger.warning("BCB scheduler returned no data.")
        return RunResult(source="bcb", message="No BCB data to process")

    df = df.apply(lambda x: x.map(lambda y: y.isoformat() if isinstance(y, pd.Timestamp) else y))

    result = RunResult(source="bcb")

    for _, row in df.iterrows():
        name = row['category']
        if name in already_posted:
            logger.info("Indicator already tweeted: %s", name)
            result.skipped += 1
            continue

        reference = pd.to_datetime(row['descricao'])
        series = row['series']
        mult = row['multiplicador']
        colunas = row['colunas']
        raw = row['raw']
        chart_key = row['chart']
        text_key = row['text']
        subtitle = row['subtitle']

        logger.info("Running BCB crawler for %s", name)
        try:
            df_series = get_bc_serie(series, name, colunas, reference, raw, mult)
            logger.debug("BCB series for %s: %s", name, df_series)

            if df_series is None or not isinstance(df_series, pd.DataFrame) or df_series.empty or df_series.isna().all().all():
                logger.warning("No valid DataFrame returned for %s", name)
                result.no_data += 1
                continue

            gen_text = _TXT_FUNCTIONS.get(text_key)
            gen_viz_bcb = _VIZ_FUNCTIONS.get(chart_key)
            twt_text = gen_text(df_series, name)
            chart = gen_viz_bcb(df_series, name, subtitle)
            create_tweet(twt_text, image_path=f"{name}", image_buffer=chart)
            chart.close()

            logger.info("Tweet created and sent for %s", name)
            mark_as_posted("bcb", name)
            result.processed += 1
        except Exception as e:
            logger.error("Failed to process indicator %s: %s", name, e)
            result.errors += 1

    return result