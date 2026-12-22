"""
Morning Bot — Cloud Function entry points.

main_run:
    Orchestrates all economic data scrapers in parallel (ThreadPoolExecutor).
    Each chart + text is sent to Telegram for manual approval (nothing is
    posted on X automatically). Firestore is the post-log store and Cloud
    Logging is used for observability.
    Triggered by: Google Cloud Scheduler (HTTP trigger, authenticated).

telegram_webhook:
    Receives the "✅ Postei" / "🗑 Descartar" button presses from Telegram
    and records them in Firestore, and answers links to posts on X with
    reply suggestions (utils.reply_suggestions).
    Triggered by: Telegram (public HTTP trigger, protected by a secret token).
"""
import json
import logging
import matplotlib
from concurrent.futures import ThreadPoolExecutor, as_completed

# Must be set before any other matplotlib import to avoid display errors in
# a headless Cloud Function environment.
matplotlib.use('Agg')

from utils.logging_config import setup_cloud_logging, log_structured
from src.models import RunResult

logger = setup_cloud_logging("morning-bot")


def main_run(request):
    """
    Cloud Function HTTP handler.

    Loads today's already-posted indicators from Firestore (single read),
    then runs all scrapers concurrently with up to 3 parallel workers.
    Matplotlib chart generation is CPU-bound but short-lived; 3 workers
    keeps memory bounded while still cutting total wall-clock time.

    Args:
        request: Flask-compatible HTTP request object (unused — trigger only).

    Returns:
        JSON string summarising each scraper's result.
    """
    # Imported here so the telegram_webhook function, deployed from the same
    # source, does not load every scraper on cold start.
    from utils.firestore_logs import get_today_posts
    from src.run_fgv import run_fgv_scheduler
    from src.run_ibge import run_ibge
    from src.run_bcb import run_bcb
    from src.run_ppi import run_ppi
    from src.run_ssp import run_ssp
    from src.run_ssp_phones import run_ssp_phones

    logger.info("Starting morning-bot execution")

    already_posted: set[str] = get_today_posts()
    logger.info("Already posted today: %s", already_posted)

    # ---- Scraper task registry ------------------------------------------------
    # NOTE: matplotlib is NOT thread-safe for rendering. Each task creates its
    # own Figure, calls chart.close() immediately after saving to BytesIO, and
    # Agg backend is stateless per-thread, so concurrent rendering is safe.
    #
    # ANFAVEA is switched off (Dec 2026): the site redesign removed the Excel
    # downloads and the release date from the home page, and the new "Central
    # de Dados" only serves data through an internal endpoint. The code stays
    # in src/run_anfavea.py and src/anfavea/ for when a public source exists.
    tasks: dict[str, callable] = {
        "fgv":     lambda: run_fgv_scheduler(logger, already_posted),
        "ibge":    lambda: run_ibge(logger, already_posted),
        "bcb":     lambda: run_bcb(logger, already_posted),
        "abicom":  lambda: run_ppi(logger, already_posted),
        "ssp":     lambda: run_ssp(logger, already_posted),
    }

    results: dict[str, RunResult | str] = {}

    with ThreadPoolExecutor(max_workers=3) as executor:
        future_to_name = {executor.submit(fn): name for name, fn in tasks.items()}
        for future in as_completed(future_to_name):
            name = future_to_name[future]
            try:
                results[name] = future.result()
                log_structured(
                    logger, "INFO", f"Scraper finished: {name}",
                    **results[name].as_log_fields()
                )
            except Exception as exc:
                logger.error("Scraper '%s' raised an uncaught exception: %s", name, exc)
                results[name] = RunResult(source=name, errors=1, message=str(exc))

    # Runs alone, after the drafts above are out: when the SSP updates a
    # spreadsheet, reading it takes minutes of CPU and most of the memory.
    results["ssp_phones"] = run_ssp_phones(logger, already_posted)
    log_structured(logger, "INFO", "Scraper finished: ssp_phones", **results["ssp_phones"].as_log_fields())

    # ---- Summary log ----------------------------------------------------------
    summary = {name: r.summary() if isinstance(r, RunResult) else r for name, r in results.items()}
    log_structured(logger, "INFO", "Execution complete", results=summary)

    return json.dumps(summary, ensure_ascii=False)


def telegram_webhook(request):
    """
    Cloud Function HTTP handler for Telegram updates (button presses and
    post links).

    Always answers 200 to authenticated requests, even when handling fails, so
    Telegram does not keep re-sending the same update; the button stays in place
    and can simply be pressed again.
    """
    from utils.telegram_webhook import SECRET_HEADER, handle_update, verify_secret

    if not verify_secret(request.headers.get(SECRET_HEADER)):
        logger.warning("Rejected Telegram webhook call without a valid secret token.")
        return ("forbidden", 403)

    update = request.get_json(silent=True) or {}
    try:
        outcome = handle_update(update)
        log_structured(logger, "INFO", "Telegram update handled", outcome=outcome)
    except Exception as exc:
        logger.error("Failed to handle Telegram update: %s", exc)
    return ("ok", 200)


if __name__ == '__main__':
    main_run(None)
