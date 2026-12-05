import logging
import uuid

from google.cloud.logging.handlers import CloudLoggingHandler, StructuredLogHandler

from utils.logging_config import setup_cloud_logging


def _fresh_name() -> str:
    return f"test-logger-{uuid.uuid4().hex}"


def test_on_cloud_run_logs_go_to_stdout_without_grpc(monkeypatch):
    # CloudLoggingHandler opened a gRPC channel before the server forked its
    # worker, which crashed the worker at random (HTTP 503).
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "demo-project")
    logger = setup_cloud_logging(_fresh_name())

    assert [type(h) for h in logger.handlers] == [StructuredLogHandler]
    assert not any(isinstance(h, CloudLoggingHandler) for h in logger.handlers)


def test_locally_logs_go_to_stderr(monkeypatch):
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    monkeypatch.delenv("GCP_PROJECT", raising=False)
    logger = setup_cloud_logging(_fresh_name())

    assert [type(h) for h in logger.handlers] == [logging.StreamHandler]
