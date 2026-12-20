"""Logs JSON (ENF-16) : champs attendus, jamais de secret ni de message complet."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator

import pytest
import structlog

from aegis.monitoring.logging import configure_logging, get_logger


@pytest.fixture(autouse=True)
def _restore_logging() -> Iterator[None]:
    """configure_logging écrit sur la sortie capturée par pytest : tout est rétabli après."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    structlog.reset_defaults()
    root.handlers, root.level = handlers, level


@pytest.mark.req("ENF-16")
def test_json_logs_with_request_id_and_no_secrets(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging()
    structlog.contextvars.bind_contextvars(request_id="abc123", endpoint="/api/v1/analyze")
    get_logger("test").info(
        "requête", user_id="u1", decision="BLOCK", latency_ms=12.5, password="secret!", message="x"
    )
    structlog.contextvars.clear_contextvars()
    line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert line["request_id"] == "abc123" and line["endpoint"] == "/api/v1/analyze"
    assert line["decision"] == "BLOCK" and line["latency_ms"] == 12.5
    assert {"timestamp", "level", "user_id"} <= set(line)
    assert line["password"] == "[RETIRÉ]" and line["message"] == "[RETIRÉ]"
    assert "secret!" not in json.dumps(line)
