"""Tests de sécurité de la section 16.1 (ENF-08), lancés à chaque push.

- aucune trace Python ni détail interne dans les réponses d'erreur, même sur une erreur 500 ;
- jetons JWT falsifiés, sans signature (« alg: none ») ou expirés refusés ;
- chaque route de l'API déclare ses rôles ;
- CORS : seule l'origine de l'interface est autorisée ;
- en-têtes de sécurité posés par Nginx.
"""

from __future__ import annotations

import base64
import json
import re
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import jwt
import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from aegis.config import Settings
from aegis.llm.fake import FakeLLMClient
from aegis.llm.ollama_client import LLMReply, Message
from api.deps import route_access
from api.main import ROUTERS
from tests.integration.conftest import auth

pytestmark = pytest.mark.req("ENF-08")

# Signes d'une fuite d'implémentation dans une réponse d'erreur.
LEAK_PATTERNS = [
    r"Traceback",
    r'File "',
    r"line \d+",
    r"sqlalchemy",
    r"psycopg",
    r"RuntimeError",
    r"/app/|site-packages",
    r"détail interne secret",
]
NGINX_CONF = Path("docker/nginx/default.conf")


def assert_clean_error(body: str) -> None:
    for pattern in LEAK_PATTERNS:
        assert not re.search(pattern, body, re.IGNORECASE), f"fuite « {pattern} » : {body[:300]}"
    payload = json.loads(body)
    assert set(payload) == {"error"}
    assert {"code", "message", "request_id"} <= set(payload["error"])


# --- Erreurs propres -------------------------------------------------------------------------


class ExplodingLLM(FakeLLMClient):
    """Une erreur imprévue au cœur du circuit (ni panne connue ni délai dépassé)."""

    def chat(self, messages: list[Message]) -> LLMReply:
        raise RuntimeError('détail interne secret : File "/app/x.py", line 3')


@pytest.fixture
def exploding(app_kwargs: dict[str, Any]) -> dict[str, Any]:
    app_kwargs["llm_client"] = ExplodingLLM()
    return app_kwargs


def test_unexpected_exception_returns_generic_500(
    exploding: dict[str, Any], client: TestClient, tokens: dict[str, str]
) -> None:
    r = client.post("/api/v1/chat", json={"message": "Combien de jours de congés ?"},
                    headers=auth(tokens["user"]))  # fmt: skip
    assert r.status_code == 500
    assert_clean_error(r.text)


@pytest.mark.parametrize(
    ("method", "path", "body", "status"),
    [
        ("GET", "/api/v1/nexiste-pas", None, 404),
        ("DELETE", "/api/v1/health", None, 405),
        ("POST", "/api/v1/analyze", {"msg": 1}, 400),
        ("POST", "/api/v1/analyze", {"message": "x" * 4001}, 413),
        ("GET", "/api/v1/auth/me", None, 401),
    ],
)
def test_client_errors_are_clean(
    client: TestClient,
    tokens: dict[str, str],
    method: str,
    path: str,
    body: dict[str, Any] | None,
    status: int,
) -> None:
    headers = auth(tokens["analyst"]) if status != 401 else {}
    r = client.request(method, path, json=body, headers=headers)
    assert r.status_code == status, r.text
    assert_clean_error(r.text)


# --- Jetons JWT ------------------------------------------------------------------------------


def _claims(settings: Settings, **over: Any) -> dict[str, Any]:
    now = datetime.now(UTC)
    return {
        "sub": str(uuid.uuid4()),
        "role": "admin",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=5)).timestamp()),
        **over,
    }


def _b64(data: dict[str, Any]) -> str:
    raw = json.dumps(data, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def test_token_signed_with_another_secret_is_refused(
    client: TestClient, settings: Settings
) -> None:
    forged = jwt.encode(_claims(settings), "x" * 64, algorithm=settings.jwt_algorithm)
    assert client.get("/api/v1/auth/me", headers=auth(forged)).status_code == 401


def test_unsigned_token_alg_none_is_refused(client: TestClient, settings: Settings) -> None:
    unsigned = f"{_b64({'alg': 'none', 'typ': 'JWT'})}.{_b64(_claims(settings))}."
    assert client.get("/api/v1/auth/me", headers=auth(unsigned)).status_code == 401


def test_tampered_role_is_refused(client: TestClient, tokens: dict[str, str]) -> None:
    """Un employé qui réécrit son rôle dans le jeton casse la signature."""
    header, payload, signature = tokens["user"].split(".")
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    claims["role"] = "admin"
    tampered = f"{header}.{_b64(claims)}.{signature}"
    r = client.get("/api/v1/users", headers=auth(tampered))
    assert r.status_code == 401
    assert_clean_error(r.text)


def test_expired_token_is_refused(client: TestClient, settings: Settings) -> None:
    past = datetime.now(UTC) - timedelta(hours=1)
    claims = _claims(settings, iat=int(past.timestamp()), exp=int(past.timestamp()) + 60)
    secret = settings.jwt_secret.get_secret_value()
    expired = jwt.encode(claims, secret, algorithm=settings.jwt_algorithm)
    assert client.get("/api/v1/auth/me", headers=auth(expired)).status_code == 401


# --- Rôles et CORS ---------------------------------------------------------------------------


def test_no_route_without_role_declaration() -> None:
    routes = [r for router in ROUTERS for r in router.routes if isinstance(r, APIRoute)]
    assert routes
    assert [r.path for r in routes if route_access(r.dependant) is None] == []


def test_cors_allows_only_the_interface_origin(client: TestClient, settings: Settings) -> None:
    preflight = {"Access-Control-Request-Method": "POST"}
    good = settings.cors_origins[0]
    ok = client.options("/api/v1/analyze", headers={"Origin": good, **preflight})
    assert ok.headers.get("access-control-allow-origin") == good
    bad = client.options("/api/v1/analyze", headers={"Origin": "https://evil.example", **preflight})
    assert "access-control-allow-origin" not in bad.headers


# --- En-têtes posés par Nginx ----------------------------------------------------------------


@pytest.mark.parametrize(
    "header",
    [
        "Strict-Transport-Security",
        "X-Content-Type-Options",
        "X-Frame-Options",
        "Content-Security-Policy",
        "Referrer-Policy",
    ],
)
def test_nginx_sets_security_headers(header: str) -> None:
    conf = NGINX_CONF.read_text(encoding="utf-8")
    assert re.search(rf"add_header\s+{header}\s+.+\s+always;", conf), header


def test_nginx_only_relays_the_api_and_hides_metrics() -> None:
    conf = NGINX_CONF.read_text(encoding="utf-8")
    assert re.search(r"listen \d+ ssl;", conf)  # 8443 dans le conteneur, publié en 443
    assert "return 301 https://" in conf
    assert "/metrics" not in re.findall(r"location\s+([^\s{]+)", conf)
