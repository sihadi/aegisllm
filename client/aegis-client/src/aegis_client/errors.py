"""Erreurs du client : une classe par cas qu'une application doit traiter différemment."""

from __future__ import annotations


class AegisError(Exception):
    """Erreur renvoyée par l'API AegisLLM (format `{"error": {"code", "message"}}`)."""

    def __init__(
        self, message: str, status: int | None = None, code: str | None = None,
        request_id: str | None = None,
    ) -> None:  # fmt: skip
        super().__init__(message)
        self.status = status
        self.code = code
        self.request_id = request_id


class AuthenticationError(AegisError):
    """Clé API absente, invalide ou révoquée (401, 403)."""


class RateLimitError(AegisError):
    """Trop de requêtes (429) : réessayer plus tard."""


class ServiceUnavailableError(AegisError):
    """LLM ou service indisponible (503)."""


class BlockedError(AegisError):
    """Levée par `chat(..., raise_on_block=True)` quand le pare-feu bloque le message."""

    def __init__(self, message: str, category: str | None, risk: float) -> None:
        super().__init__(message, status=200, code="blocked")
        self.category = category
        self.risk = risk
