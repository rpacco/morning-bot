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
    import google.cloud.logging
    from google.cloud.logging.handlers import CloudLoggingHandler
    _GCP_LOGGING_AVAILABLE = True
except ImportError:
    _GCP_LOGGING_AVAILABLE = False


def setup_cloud_logging(name: str = "morning-bot") -> logging.Logger:
    """
    Configure and return a logger that writes to Google Cloud Logging.

    Falls back to standard stderr handler when running locally (no GCP credentials
    or the google-cloud-logging package is unavailable).
    """
    logger = logging.getLogger(name)
    logger.setLevel(logging.INFO)

    if logger.handlers:
        # Already configured (e.g. called twice within the same process).
        return logger

    if _GCP_LOGGING_AVAILABLE and os.environ.get("GOOGLE_CLOUD_PROJECT") or os.environ.get("GCP_PROJECT"):
        try:
            cloud_client = google.cloud.logging.Client()
            handler = CloudLoggingHandler(cloud_client, name=name)
            logger.addHandler(handler)
            logger.info("Cloud Logging handler attached.")
            return logger
        except Exception as exc:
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
