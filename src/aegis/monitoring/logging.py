"""Logs JSON (section 15.5, ENF-16) : timestamp, level, request_id, user_id, endpoint, decision,
latency_ms. Jamais de mot de passe, de token, de clé API ni de message complet.

Le `request_id` et le `user_id` de la requête en cours sont gardés dans des variables de contexte
(structlog.contextvars) et ajoutés automatiquement à chaque ligne de log.
"""

from __future__ import annotations

import logging
import sys
from typing import Any

import structlog

# Clés jamais écrites, même si un appel de log les passe par erreur.
_FORBIDDEN = {"password", "token", "access_token", "api_key", "authorization", "message", "secret"}


def _drop_sensitive(_logger: Any, _name: str, event: dict[str, Any]) -> dict[str, Any]:
    for key in list(event):
        if key.lower() in _FORBIDDEN:
            event[key] = "[RETIRÉ]"
    return event


def configure_logging(level: int = logging.INFO, json: bool = True) -> None:
    processors: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True, key="timestamp"),
        _drop_sensitive,
        structlog.processors.format_exc_info,
    ]
    renderer: Any = (
        structlog.processors.JSONRenderer(ensure_ascii=False)
        if json
        else structlog.dev.ConsoleRenderer()
    )
    structlog.configure(
        processors=[*processors, renderer],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.PrintLoggerFactory(file=sys.stdout),
        cache_logger_on_first_use=False,
    )
    # Les bibliothèques (uvicorn, sqlalchemy…) passent par logging : même format JSON.
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        structlog.stdlib.ProcessorFormatter(
            processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta, renderer],
            foreign_pre_chain=processors,
        )
    )
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    for noisy in ("uvicorn.access", "httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def get_logger(name: str = "aegis") -> Any:
    return structlog.get_logger(name)
