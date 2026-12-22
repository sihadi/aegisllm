"""Client HTTP synchrone d'AegisLLM, authentifié par clé API (en-tête `X-API-Key`)."""

from __future__ import annotations

import os
import uuid
from typing import Any

import httpx

from aegis_client.errors import (
    AegisError,
    AuthenticationError,
    BlockedError,
    RateLimitError,
    ServiceUnavailableError,
)
from aegis_client.models import AnalyzeResult, ChatResult

API_PREFIX = "/api/v1"
ERRORS: dict[int, type[AegisError]] = {
    401: AuthenticationError,
    403: AuthenticationError,
    429: RateLimitError,
    503: ServiceUnavailableError,
}


class AegisClient:
    """Envoie des messages à travers le pare-feu AegisLLM.

    Args:
        url: adresse d'AegisLLM (ex. `https://localhost`) ; défaut : `AEGIS_URL`.
        api_key: clé de l'application (`ak_live_...`) ; défaut : `AEGIS_API_KEY`.
        verify: vérification TLS : True, False, ou chemin d'un certificat (le certificat
            auto-signé de la stack de démonstration) ; défaut : `AEGIS_CA_BUNDLE` sinon True.
        timeout: délai en secondes ; une réponse du LLM sur CPU peut prendre ~60 s.
    """

    def __init__(
        self,
        url: str | None = None,
        api_key: str | None = None,
        *,
        verify: bool | str | None = None,
        timeout: float = 120.0,
        http: httpx.Client | None = None,
    ) -> None:
        url = url or os.getenv("AEGIS_URL")
        api_key = api_key or os.getenv("AEGIS_API_KEY")
        if not url or not api_key:
            raise ValueError("url et api_key sont obligatoires (ou AEGIS_URL et AEGIS_API_KEY)")
        if verify is None:
            verify = os.getenv("AEGIS_CA_BUNDLE") or True
        self._http = http or httpx.Client(
            base_url=url.rstrip("/") + API_PREFIX, verify=verify, timeout=timeout
        )
        self._http.headers["X-API-Key"] = api_key
        self._http.headers["User-Agent"] = "aegis-client/1.0.0"

    # ---------------------------------------------------------------- appels de l'API
    def chat(
        self,
        message: str,
        conversation_id: uuid.UUID | str | None = None,
        *,
        raise_on_block: bool = False,
    ) -> ChatResult:
        """Envoie `message` à l'assistant protégé. Le résultat contient la réponse (ou le
        message de refus), le verdict et le score. `raise_on_block=True` lève BlockedError."""
        body: dict[str, Any] = {"message": message}
        if conversation_id is not None:
            body["conversation_id"] = str(conversation_id)
        result = ChatResult.from_json(self._post("/chat", body))
        if raise_on_block and result.blocked:
            raise BlockedError(result.response, result.category, result.risk)
        return result

    def analyze(self, message: str, history: list[str] | None = None) -> AnalyzeResult:
        """Analyse `message` sans appeler le LLM : verdict, score, catégorie, règles."""
        body: dict[str, Any] = {"message": message}
        if history:
            body["history"] = history
        return AnalyzeResult.from_json(self._post("/analyze", body))

    def health(self) -> dict[str, Any]:
        r = self._http.get("/health")
        self._raise_for(r)
        data: dict[str, Any] = r.json()
        return data

    # ---------------------------------------------------------------- outils
    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> AegisClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        r = self._http.post(path, json=body)
        self._raise_for(r)
        data: dict[str, Any] = r.json()
        return data

    @staticmethod
    def _raise_for(r: httpx.Response) -> None:
        if r.is_success:
            return
        try:
            err = r.json().get("error") or {}
        except ValueError:
            err = {}
        cls = ERRORS.get(r.status_code, AegisError)
        raise cls(
            err.get("message") or r.reason_phrase or "erreur",
            status=r.status_code,
            code=err.get("code"),
            request_id=err.get("request_id") or r.headers.get("X-Request-ID"),
        )
