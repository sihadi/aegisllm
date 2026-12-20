"""Format d'erreur unique (section 11.2) :

    {"error": {"code": "...", "message": "...", "request_id": "..."}}

Codes : 400 entrée invalide, 401, 403, 404, 413 message trop long, 429, 503. Aucune trace Python
n'est jamais renvoyée : une erreur inattendue devient un 500 générique, journalisé côté serveur.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from starlette.exceptions import HTTPException as StarletteHTTPException

from aegis.monitoring.logging import get_logger

log = get_logger("aegis.api.errors")

CODES = {
    400: "invalid_input",
    401: "unauthenticated",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    429: "rate_limited",
    500: "internal_error",
    503: "service_unavailable",
}


class ApiError(Exception):
    """Erreur métier levée par les routes : statut, code et message lisible."""

    def __init__(
        self,
        status: int,
        message: str,
        code: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code or CODES.get(status, "error")
        self.message = message
        self.headers = headers


def error_body(
    request: Request, status: int, message: str, code: str | None = None
) -> dict[str, Any]:
    return {
        "error": {
            "code": code or CODES.get(status, "error"),
            "message": message,
            "request_id": getattr(request.state, "request_id", None),
        }
    }


def _response(
    request: Request,
    status: int,
    message: str,
    code: str | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        error_body(request, status, message, code), status_code=status, headers=headers
    )


def _is_too_long(err: dict[str, Any]) -> bool:
    return err.get("type") == "string_too_long" and "message" in err.get("loc", ())


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError) -> JSONResponse:
        return _response(request, exc.status, exc.message, exc.code, exc.headers)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        message = (
            exc.detail if isinstance(exc.detail, str) else CODES.get(exc.status_code, "erreur")
        )
        headers = getattr(exc, "headers", None)
        return _response(request, exc.status_code, message, headers=headers)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = exc.errors()
        if any(_is_too_long(e) for e in errors):
            return _response(request, 413, "Message trop long (4 000 caractères au maximum).")
        fields = sorted({".".join(str(p) for p in e.get("loc", ()) if p != "body") for e in errors})
        return _response(request, 400, f"Entrée invalide : {', '.join(f for f in fields if f)}")

    @app.exception_handler(RateLimitExceeded)
    async def _rate_limited(request: Request, exc: RateLimitExceeded) -> JSONResponse:
        return _response(
            request,
            429,
            "Trop de requêtes : réessayez dans une minute.",
            headers={"Retry-After": "60"},
        )

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception) -> JSONResponse:
        log.error("erreur inattendue", error_type=type(exc).__name__, exc_info=exc)
        # Ce gestionnaire s'exécute hors du middleware de contexte : l'en-tête est ajouté ici.
        request_id = getattr(request.state, "request_id", None)
        return _response(
            request,
            500,
            "Erreur interne. Utilisez le request_id pour le support.",
            headers={"X-Request-ID": request_id} if request_id else None,
        )
