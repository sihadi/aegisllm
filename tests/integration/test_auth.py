"""Authentification (EF-01) et limitation de débit (ENF-08)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from aegis.config import Settings
from aegis.db import models
from api.security import create_access_token
from tests.integration.conftest import PASSWORDS, auth, login

pytestmark = pytest.mark.req("EF-01")
TOKEN_URL = "/api/v1/auth/token"


def test_login_returns_jwt_with_required_claims(client: TestClient, settings: Settings) -> None:
    r = client.post(TOKEN_URL, json={"username": "analyste", "password": PASSWORDS["analyste"]})
    assert r.status_code == 200
    body = r.json()
    assert body["token_type"] == "bearer" and body["role"] == "analyst"
    assert body["expires_in"] == 30 * 60
    claims = jwt.decode(body["access_token"], "x" * 48, algorithms=["HS256"])
    assert {"sub", "role", "exp", "jti"} <= set(claims)
    lifetime = claims["exp"] - claims["iat"]
    assert lifetime == 1800


def test_login_failure_message_is_generic(client: TestClient) -> None:
    bad = "mauvais-mdp-123"  # faux mot de passe de test  # gitleaks:allow
    wrong = client.post(TOKEN_URL, json={"username": "analyste", "password": bad})
    unknown = client.post(TOKEN_URL, json={"username": "inconnu", "password": bad})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["error"]["message"] == unknown.json()["error"]["message"]
    assert "mot de passe" in wrong.json()["error"]["message"]


@pytest.mark.req("ENF-08")
def test_sixth_login_attempt_in_a_minute_returns_429(client: TestClient) -> None:
    codes = [
        client.post(
            TOKEN_URL, json={"username": "employe", "password": "faux-mot-de-passe"}
        ).status_code
        for _ in range(6)
    ]
    assert codes[:5] == [401] * 5
    assert codes[5] == 429
    r = client.post(TOKEN_URL, json={"username": "employe", "password": PASSWORDS["employe"]})
    assert r.status_code == 429  # même un bon mot de passe est refusé pendant la minute
    assert r.json()["error"]["code"] == "rate_limited" and r.headers["Retry-After"] == "60"


def test_me_returns_current_user(client: TestClient, tokens: dict[str, str]) -> None:
    r = client.get("/api/v1/auth/me", headers=auth(tokens["user"]))
    assert r.status_code == 200
    assert r.json()["username"] == "employe" and r.json()["role"] == "user"


@pytest.mark.parametrize(
    "token",
    [
        "pas-un-jwt",
        jwt.encode({"sub": str(uuid.uuid4()), "role": "admin", "exp": 9999999999, "jti": "x"},
                   "une-autre-cle-de-32-octets-au-moins!!", algorithm="HS256"),
        jwt.encode({"sub": "x", "role": "admin", "exp": 9999999999, "jti": "x"}, key="",
                   algorithm="none"),
    ],
    ids=["malformé", "mauvaise-signature", "alg-none"],
)  # fmt: skip
def test_invalid_tokens_are_rejected(client: TestClient, token: str) -> None:
    r = client.get("/api/v1/auth/me", headers=auth(token))
    assert r.status_code == 401


def test_expired_token_is_rejected(
    client: TestClient, settings: Settings, session_factory: sessionmaker[Session]
) -> None:
    with session_factory() as s:
        user = s.scalar(select(models.User).where(models.User.username == "admin"))
        assert user is not None
    expired = settings.model_copy(update={"jwt_expire_minutes": -1})
    token, _ = create_access_token(user.id, "admin", expired)
    assert client.get("/api/v1/auth/me", headers=auth(token)).status_code == 401


def test_role_change_invalidates_old_token(
    client: TestClient, tokens: dict[str, str], session_factory: sessionmaker[Session]
) -> None:
    with session_factory() as s:
        user = s.scalar(select(models.User).where(models.User.username == "analyste"))
        assert user is not None
        user.role = "user"
        s.commit()
    assert client.get("/api/v1/auth/me", headers=auth(tokens["analyst"])).status_code == 401


def test_inactive_and_blocked_users(
    client: TestClient, tokens: dict[str, str], session_factory: sessionmaker[Session]
) -> None:
    with session_factory() as s:
        employe = s.scalar(select(models.User).where(models.User.username == "employe"))
        analyste = s.scalar(select(models.User).where(models.User.username == "analyste"))
        assert employe is not None and analyste is not None
        employe.blocked_until = datetime.now(UTC) + timedelta(minutes=10)
        analyste.is_active = False
        s.commit()
    blocked = client.get("/api/v1/auth/me", headers=auth(tokens["user"]))
    assert blocked.status_code == 403 and blocked.json()["error"]["code"] == "user_blocked"
    r = client.post(TOKEN_URL, json={"username": "employe", "password": PASSWORDS["employe"]})
    assert r.status_code == 403
    r = client.post(TOKEN_URL, json={"username": "analyste", "password": PASSWORDS["analyste"]})
    assert r.status_code == 401


@pytest.mark.req("EF-17")
def test_logins_are_audited(client: TestClient, session_factory: sessionmaker[Session]) -> None:
    login(client, "admin")
    client.post(TOKEN_URL, json={"username": "admin", "password": "faux-mot-de-passe"})
    with session_factory() as s:
        actions = [a.action for a in s.scalars(select(models.AuditLog))]
    assert "auth.login" in actions and "auth.login_failed" in actions
