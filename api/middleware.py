"""Middlewares ASGI : identifiant de requête, taille maximale, log JSON de chaque requête."""

from __future__ import annotations

import json
import re
import time
import uuid
from typing import Any

import structlog
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from aegis.monitoring import metrics
from aegis.monitoring.logging import get_logger

log = get_logger("aegis.api.access")
_VALID_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


def _error(status: int, code: str, message: str, request_id: str) -> tuple[Message, Message]:
    body = json.dumps(
        {"error": {"code": code, "message": message, "request_id": request_id}}, ensure_ascii=False
    ).encode()
    start: Message = {
        "type": "http.response.start",
        "status": status,
        "headers": [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
            (b"x-request-id", request_id.encode()),
        ],
    }
    return start, {"type": "http.response.body", "body": body}


class RequestContextMiddleware:
    """Pour chaque requête HTTP :

    - un `request_id` (repris de l'en-tête X-Request-ID s'il est valide, sinon généré), renvoyé dans
      l'en-tête X-Request-ID et ajouté à tous les logs ;
    - refus (413) d'un corps de plus de `max_bytes` octets, même sans en-tête Content-Length ;
    - une ligne de log JSON : endpoint, statut, latence, utilisateur, décision.
    """

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
        incoming = headers.get("x-request-id", "")
        request_id = incoming if _VALID_ID.match(incoming) else uuid.uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id, endpoint=scope["path"])
        start = time.perf_counter()
        status = {"code": 500}

        declared = headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > self.max_bytes:
            for msg in _error(413, "payload_too_large", "Requête trop volumineuse.", request_id):
                await send(msg)
            self._log(scope, 413, start)
            return

        # Le corps (64 Ko au plus) est lu en entier ici puis rejoué à l'application : un corps
        # trop gros est refusé avant d'atteindre FastAPI, même sans Content-Length.
        chunks: list[bytes] = []
        received = 0
        more = True
        while more:
            message = await receive()
            if message["type"] != "http.request":
                break
            chunk = message.get("body", b"")
            received += len(chunk)
            if received > self.max_bytes:
                for msg in _error(
                    413, "payload_too_large", "Requête trop volumineuse.", request_id
                ):
                    await send(msg)
                self._log(scope, 413, start)
                return
            chunks.append(chunk)
            more = message.get("more_body", False)
        body = b"".join(chunks)
        replayed = False

        async def replay_receive() -> Message:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
                message["headers"] = [
                    *[
                        (k, v)
                        for k, v in message.get("headers", [])
                        if k.lower() != b"x-request-id"
                    ],
                    (b"x-request-id", request_id.encode()),
                ]
            await send(message)

        try:
            await self.app(scope, replay_receive, send_with_id)
        finally:
            self._log(scope, status["code"], start)
            structlog.contextvars.clear_contextvars()

    @staticmethod
    def _log(scope: Scope, status: int, start: float) -> None:
        state: dict[str, Any] = scope.get("state", {})
        # Modèle de la route (« /models/{version} »), pas l'URL : nombre de séries borné.
        route = getattr(scope.get("route"), "path", None) or "inconnue"
        if scope.get("path") != "/metrics":
            metrics.REQUESTS.labels(route, str(status)).inc()
        log.info(
            "requête",
            method=scope.get("method"),
            status=status,
            latency_ms=round((time.perf_counter() - start) * 1000, 1),
            user_id=state.get("user_id"),
            decision=state.get("decision"),
        )
