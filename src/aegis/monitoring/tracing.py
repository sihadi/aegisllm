"""Traces des appels au LLM dans Langfuse (sections 13.2 et 15.5).

L'envoi passe par l'API publique d'ingestion de Langfuse (`POST /api/public/ingestion`), sans
SDK : une seule requête HTTP par appel, dans un fil d'exécution à part, pour ne jamais ralentir
ni faire échouer une réponse (ADR 0006). Sans clés configurées, le traceur ne fait rien.

Chaque trace contient le prompt sans le canary token ni le secret, la réponse, la durée, le
modèle, et elle est reliée à la décision (`decision_id`).
"""

from __future__ import annotations

import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

import httpx

from aegis.llm.ollama_client import Message
from aegis.monitoring.logging import get_logger

log = get_logger("aegis.monitoring.tracing")


class Tracer(Protocol):
    def trace_llm(
        self,
        *,
        name: str,
        messages: list[Message],
        output: str,
        model: str,
        latency_ms: float,
        decision_id: str | None,
        metadata: dict[str, Any] | None = None,
    ) -> object: ...


class NoopTracer:
    def trace_llm(self, **_: Any) -> None:
        return None


def _iso(dt: datetime) -> str:
    return dt.isoformat().replace("+00:00", "Z")


def build_batch(
    *,
    name: str,
    messages: list[Message],
    output: str,
    model: str,
    latency_ms: float,
    decision_id: str | None,
    metadata: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Lot d'ingestion : une trace (reliée à la décision) et sa génération (l'appel Ollama)."""
    end = now or datetime.now(UTC)
    start = end - timedelta(milliseconds=latency_ms)
    trace_id = decision_id or uuid.uuid4().hex
    meta = {"decision_id": decision_id, **(metadata or {})}
    return {
        "batch": [
            {
                "id": uuid.uuid4().hex,
                "timestamp": _iso(end),
                "type": "trace-create",
                "body": {
                    "id": trace_id,
                    "name": name,
                    "timestamp": _iso(start),
                    "input": messages[-1]["content"] if messages else "",
                    "output": output,
                    "metadata": meta,
                    "tags": ["aegisllm", name],
                },
            },
            {
                "id": uuid.uuid4().hex,
                "timestamp": _iso(end),
                "type": "generation-create",
                "body": {
                    "id": uuid.uuid4().hex,
                    "traceId": trace_id,
                    "name": "ollama.chat",
                    "model": model,
                    "startTime": _iso(start),
                    "endTime": _iso(end),
                    "input": messages,
                    "output": output,
                    "metadata": meta,
                },
            },
        ]
    }


class LangfuseTracer:
    def __init__(
        self,
        host: str,
        public_key: str,
        secret_key: str,
        transport: httpx.BaseTransport | None = None,
        background: bool = True,
    ) -> None:
        self.url = host.rstrip("/") + "/api/public/ingestion"
        self._http = httpx.Client(auth=(public_key, secret_key), timeout=5.0, transport=transport)
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="langfuse")
        self.background = background

    def _send(self, batch: dict[str, Any]) -> None:
        try:
            r = self._http.post(self.url, json=batch)
            if r.status_code >= 300 and r.status_code != 207:
                log.warning("trace Langfuse refusée", status=r.status_code)
        except httpx.HTTPError as exc:  # une trace perdue ne doit jamais casser une réponse
            log.warning("Langfuse injoignable", error=type(exc).__name__)

    def trace_llm(self, **kwargs: Any) -> Future[None] | None:
        batch = build_batch(**kwargs)
        if not self.background:
            self._send(batch)
            return None
        return self._pool.submit(self._send, batch)


def make_tracer(host: str, public_key: str, secret_key: str) -> Tracer:
    if public_key and secret_key:
        return LangfuseTracer(host, public_key, secret_key)
    return NoopTracer()
