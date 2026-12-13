import logging
import pandas as pd
from src.bcb.bcb_sched import bcb_calendar
from src.bcb.bcb import get_bc_serie
from src.bcb.build_messages import (
    text_fiscais, text_pct, text_cambio, text_credito,
    text_juros, text_credito_livredir, text_correntes, text_m2
)
from utils.delivery import deliver_draft
from src.bcb.gen_viz import (
    viz_fiscais, viz_pct, viz_cambio, viz_externo, viz_credito,
    viz_juros, viz_credito_livredir, viz_correntes, viz_m2
)
from src.models import RunResult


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


def match_catalog(calendar_df: pd.DataFrame, cat_bcb: pd.DataFrame) -> pd.DataFrame:
    """
    Catalog entries of the events due today, one row per entry.

    An entry's 'evento' names the agenda list it is published in (bcb_sched.AGENDAS,
    case aside), not the event's display name, which the BCB changes: matching on
    the name lost every IBC-Br of 2026.
    """
    due = calendar_df.drop(columns='evento').assign(_list=calendar_df['agenda'].str.casefold())
    catalog = cat_bcb.assign(_list=cat_bcb['evento'].str.casefold())
    return due.merge(catalog, on='_list').drop(columns='_list')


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
            df = match_catalog(calendar_df, cat_bcb)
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
        # Two catalog entries share the category "Créditos do Sistema Financeiro"
        # (balances and rates), so the subtitle is part of the key that
        # identifies the draft in Firestore and in the Telegram buttons.
        key = f"{name} {row['subtitle']}"
        if key in already_posted:
            logger.info("Indicator already handled today: %s", key)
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
            deliver_draft("bcb", key, twt_text, chart)
            chart.close()

            logger.info("Draft delivered for approval: %s", key)
            result.processed += 1
        except Exception as e:
            logger.error("Failed to process indicator %s: %s", name, e)
            result.errors += 1

    return result

if __name__ == '__main__':
    import argparse
    from unittest.mock import patch
    from datetime import datetime

    parser = argparse.ArgumentParser(description="Run BCB crawler manually.")
    parser.add_argument('--date', type=str, help="Target date in YYYY-MM-DD format (default: today)")
    parser.add_argument('--dry-run', action='store_true', help="Do not send to Telegram or save to Firestore")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
    _logger = logging.getLogger("run_bcb_cli")

    target_date = datetime.strptime(args.date, "%Y-%m-%d") if args.date else datetime.today()
    _logger.info(f"Target date set to: {target_date.date()}")

    patchers = []
    
    if args.date:
        dt_patcher = patch('src.bcb.bcb_sched.datetime')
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
        result = run_bcb(_logger, set())
        _logger.info(f"FINAL RESULT: {result.summary()}")
    finally:
        for p in patchers:
            p.stop()