"""
Centralized Cloud Logging setup and structured logging helpers.

Usage:
    from utils.logging_config import setup_cloud_logging, log_structured

    logger = setup_cloud_logging("morning-bot")
    log_structured(logger, "INFO", "Indicator processed",
                   source="bcb", indicator="IPCA", duration_ms=342)
"""
import json
import logging
import os

try:
    from google.cloud.logging.handlers import StructuredLogHandler
    _GCP_LOGGING_AVAILABLE = True
except ImportError:
    _GCP_LOGGING_AVAILABLE = False


def setup_cloud_logging(name: str = "morning-bot") -> logging.Logger:
    """
    Configure and return a logger that writes to Google Cloud Logging.

    On Cloud Run (GOOGLE_CLOUD_PROJECT set) it writes one JSON line per entry
    to stdout, which Cloud Run ships to Cloud Logging with its severity and
    fields. Falls back to a plain stderr handler when running locally.
    """
    logger = logging.getLogger(name)
    logger.setLevel(logging.INFO)

    if logger.handlers:
        # Already configured (e.g. called twice within the same process).
        return logger

    project = os.environ.get("GOOGLE_CLOUD_PROJECT") or os.environ.get("GCP_PROJECT")
    if _GCP_LOGGING_AVAILABLE and project:
        # Not CloudLoggingHandler: it opens a gRPC channel and a background
        # thread, and main.py is imported before the Functions Framework
        # server forks its worker. The worker then inherited a broken gRPC
        # state and crashed at random on its first Firestore call
        # ("Check failed: next_worker->state == KICKED", HTTP 503), losing
        # one or more scheduled runs a day. Writing to stdout needs neither.
        try:
            logger.addHandler(StructuredLogHandler(project_id=project))
            logger.info("Cloud Logging handler attached.")
            return logger
        except Exception:
            # Never let logging setup crash the bot.
            pass

    # Local / fallback: structured JSON to stderr so log lines are parseable.
    handler = logging.StreamHandler()
    handler.setFormatter(
        logging.Formatter(
            fmt='{"time": "%(asctime)s", "name": "%(name)s", '
                '"level": "%(levelname)s", "message": "%(message)s"}',
            datefmt="%Y-%m-%dT%H:%M:%SZ",
        )
    )
    logger.addHandler(handler)
    return logger


def log_structured(
    logger: logging.Logger,
    severity: str,
    message: str,
    **kwargs,
) -> None:
    """
    Emit a Cloud Logging-compatible structured log entry.

    Extra keyword arguments are included as additional fields in the JSON payload,
    which makes them queryable in Cloud Logging's log explorer.

    Args:
        logger:   Configured logger (from setup_cloud_logging).
        severity: "DEBUG" | "INFO" | "WARNING" | "ERROR" | "CRITICAL"
        message:  Human-readable log message.
        **kwargs: Arbitrary structured fields (source, indicator, duration_ms, etc.)
    """
    level = getattr(logging, severity.upper(), logging.INFO)
    entry = {"message": message, **kwargs}
    logger.log(level, json.dumps(entry, default=str, ensure_ascii=False))
