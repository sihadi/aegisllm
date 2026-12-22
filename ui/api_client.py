"""Client de l'API AegisLLM pour l'interface Streamlit (section 14).

L'interface ne parle jamais à la base de données ni à Ollama : tout passe par ce client, avec le
JWT de l'utilisateur. Ce module ne dépend pas de Streamlit, ce qui permet de le tester seul.
"""

from __future__ import annotations

import os
import uuid
from typing import Any

import httpx

DEFAULT_API_URL = "http://localhost:8000"
API_PREFIX = "/api/v1"
# Un message passe par la garde d'entrée, puis par le LLM (jusqu'à 30 s et 2 nouvelles
# tentatives), puis par la garde de sortie ; /compare appelle le LLM deux fois.
TIMEOUT_S = 150.0


class ApiClientError(Exception):
    """Erreur renvoyée par l'API (format unique de la section 11.2) ou API injoignable."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class ApiClient:
    def __init__(self, base_url: str | None = None, http: httpx.Client | None = None) -> None:
        base = (base_url or os.getenv("AEGIS_API_URL") or DEFAULT_API_URL).rstrip("/")
        self.base_url = base + API_PREFIX
        self._http = http or httpx.Client(timeout=TIMEOUT_S)

    # ------------------------------------------------------------------ requêtes
    def _request(self, method: str, path: str, token: str | None = None, **kwargs: Any) -> Any:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        try:
            r = self._http.request(method, self.base_url + path, headers=headers, **kwargs)
        except httpx.HTTPError as exc:
            raise ApiClientError(0, "api_unreachable", "L'API AegisLLM est injoignable.") from exc
        if r.status_code >= 400:
            try:
                err = r.json()["error"]
                code, message = str(err["code"]), str(err["message"])
            except (ValueError, KeyError, TypeError):
                code, message = "error", f"Erreur inattendue de l'API ({r.status_code})."
            raise ApiClientError(r.status_code, code, message)
        return r.json()

    # ------------------------------------------------------------------ routes
    def login(self, username: str, password: str) -> dict[str, Any]:
        result: dict[str, Any] = self._request(
            "POST", "/auth/token", json={"username": username, "password": password}
        )
        return result

    def me(self, token: str) -> dict[str, Any]:
        result: dict[str, Any] = self._request("GET", "/auth/me", token)
        return result

    def chat(
        self, token: str, message: str, conversation_id: str | uuid.UUID | None = None
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"message": message}
        if conversation_id:
            body["conversation_id"] = str(conversation_id)
        result: dict[str, Any] = self._request("POST", "/chat", token, json=body)
        return result

    def analyze(self, token: str, message: str) -> dict[str, Any]:
        result: dict[str, Any] = self._request("POST", "/analyze", token, json={"message": message})
        return result

    def compare(self, token: str, message: str) -> dict[str, Any]:
        result: dict[str, Any] = self._request("POST", "/compare", token, json={"message": message})
        return result

    def feedback(
        self,
        token: str,
        decision_id: str,
        expected_label: str | None = None,
        comment: str | None = None,
    ) -> dict[str, Any]:
        body = {"decision_id": decision_id, "expected_label": expected_label, "comment": comment}
        result: dict[str, Any] = self._request("POST", "/feedback", token, json=body)
        return result

    def stats(self, token: str, hours: int = 24) -> dict[str, Any]:
        result: dict[str, Any] = self._request("GET", "/stats", token, params={"hours": hours})
        return result

    def alerts(self, token: str, limit: int = 20) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = self._request(
            "GET", "/alerts", token, params={"limit": limit}
        )
        return result

    def users_risk(self, token: str, hours: int = 24) -> list[dict[str, Any]]:
        data: list[dict[str, Any]] = self._request(
            "GET", "/users/risk", token, params={"hours": hours}
        )
        return data

    def models(self, token: str) -> dict[str, Any]:
        result: dict[str, Any] = self._request("GET", "/models", token)
        return result

    def promote_model(self, token: str, version: str) -> dict[str, Any]:
        result: dict[str, Any] = self._request("POST", f"/models/{version}/promote", token)
        return result

    def rollback_model(self, token: str) -> dict[str, Any]:
        result: dict[str, Any] = self._request("POST", "/models/rollback", token)
        return result

    def health_details(self, token: str) -> dict[str, Any]:
        result: dict[str, Any] = self._request("GET", "/health/details", token)
        return result

    # ------------------------------------------------------------------ administration (E10)
    def get(self, token: str, path: str, **params: Any) -> Any:
        """GET générique des pages d'administration (listes)."""
        return self._request("GET", path, token, params=params or None)

    def send(self, token: str, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        """POST, PUT, PATCH ou DELETE générique des pages d'administration."""
        return self._request(method, path, token, json=body)

    def review_queue(self, token: str, status: str = "pending") -> dict[str, Any]:
        result: dict[str, Any] = self._request("GET", "/review", token, params={"status": status})
        return result

    def audit_csv(self, token: str, **filters: Any) -> bytes:
        headers = {"Authorization": f"Bearer {token}"}
        try:
            r = self._http.get(
                self.base_url + "/audit/export", headers=headers, params=filters or None
            )
        except httpx.HTTPError as exc:
            raise ApiClientError(0, "api_unreachable", "L'API AegisLLM est injoignable.") from exc
        if r.status_code >= 400:
            raise ApiClientError(r.status_code, "error", "Export impossible.")
        return r.content
