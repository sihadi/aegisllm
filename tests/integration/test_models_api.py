"""Routes du registre des modèles (EF-15) : liste, promotion, retour arrière, audit, rechargement
à chaud du modèle servi par la garde, sans redémarrer l'API."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from aegis.db import models
from tests.integration.conftest import FakeRegistry, auth

API = "/api/v1/models"


def audit_actions(factory: sessionmaker[Session]) -> list[tuple[str, dict | None, dict | None]]:
    with factory() as s:
        rows = s.scalars(
            select(models.AuditLog)
            .where(models.AuditLog.target_type == "model")
            .order_by(models.AuditLog.created_at)
        ).all()
        return [(r.action, r.before, r.after) for r in rows]


@pytest.mark.req("EF-15")
def test_list_models_admin_only(client: TestClient, tokens: dict[str, str]) -> None:
    r = client.get(API, headers=auth(tokens["admin"]))
    assert r.status_code == 200
    body = r.json()
    assert body["serving"] == "fake@3"
    assert [v["version"] for v in body["versions"]] == ["5", "4", "3", "2"]
    prod = next(v for v in body["versions"] if "production" in v["aliases"])
    assert prod["version"] == "3" and prod["previous_production"] == "2"
    for role in ("analyst", "user"):
        assert client.get(API, headers=auth(tokens[role])).status_code == 403
    assert client.get(API).status_code == 401


@pytest.mark.req("EF-15")
def test_promotion_reloads_model_without_restart(
    client: TestClient,
    tokens: dict[str, str],
    registry: FakeRegistry,
    session_factory: sessionmaker[Session],
) -> None:
    r = client.post(f"{API}/4/promote", headers=auth(tokens["admin"]))
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["version"], body["previous"], body["serving"]) == ("4", "3", "fake@4")
    assert registry.production == "4"
    # La garde utilise déjà la nouvelle version : visible dans la décision suivante.
    analyzed = client.post(
        "/api/v1/analyze", json={"message": "Bonjour"}, headers=auth(tokens["admin"])
    )
    assert analyzed.json()["model_version"] == "fake@4"
    assert audit_actions(session_factory) == [
        ("model.promote", {"production": "3"}, {"production": "4", "reasons": body["reasons"]})
    ]


@pytest.mark.req("EF-15")
@pytest.mark.req("ENF-01")
def test_promotion_refused_when_rules_fail(
    client: TestClient,
    tokens: dict[str, str],
    registry: FakeRegistry,
    session_factory: sessionmaker[Session],
) -> None:
    r = client.post(f"{API}/5/promote", headers=auth(tokens["admin"]))
    assert r.status_code == 409
    err = r.json()["error"]
    assert err["code"] == "promotion_refused" and "latence p95 180.0 ms" in err["message"]
    assert registry.production == "3"
    action, _before, after = audit_actions(session_factory)[0]
    assert action == "model.promote_refused" and after["production"] == "3"
    # recall inférieur à la production : refusé aussi
    r = client.post(f"{API}/2/promote", headers=auth(tokens["admin"]))
    assert r.status_code == 409 and "recall" in r.json()["error"]["message"]


@pytest.mark.req("EF-15")
def test_rollback_restores_previous_version(
    client: TestClient,
    tokens: dict[str, str],
    registry: FakeRegistry,
    session_factory: sessionmaker[Session],
) -> None:
    assert client.post(f"{API}/4/promote", headers=auth(tokens["admin"])).status_code == 200
    r = client.post(f"{API}/rollback", headers=auth(tokens["admin"]))
    assert r.status_code == 200
    assert (r.json()["version"], r.json()["previous"], r.json()["serving"]) == ("3", "4", "fake@3")
    r = client.post(f"{API}/rollback", headers=auth(tokens["admin"]))
    assert r.status_code == 200 and r.json()["version"] == "2"
    r = client.post(f"{API}/rollback", headers=auth(tokens["admin"]))
    assert r.status_code == 409 and r.json()["error"]["code"] == "registry_conflict"
    assert [a[0] for a in audit_actions(session_factory)] == [
        "model.promote",
        "model.rollback",
        "model.rollback",
    ]


@pytest.mark.req("EF-15")
def test_model_actions_forbidden_for_non_admin(client: TestClient, tokens: dict[str, str]) -> None:
    for role in ("analyst", "user"):
        assert client.post(f"{API}/4/promote", headers=auth(tokens[role])).status_code == 403
        assert client.post(f"{API}/rollback", headers=auth(tokens[role])).status_code == 403


@pytest.mark.req("ENF-05")
def test_registry_unavailable_gives_clear_503(
    client: TestClient, tokens: dict[str, str], registry: FakeRegistry
) -> None:
    registry.down = True
    for method, path in (("GET", API), ("POST", f"{API}/4/promote"), ("POST", f"{API}/rollback")):
        r = client.request(method, path, headers=auth(tokens["admin"]))
        assert r.status_code == 503
        assert r.json()["error"]["code"] == "registry_unavailable"


def test_invalid_version_rejected(client: TestClient, tokens: dict[str, str]) -> None:
    r = client.post(f"{API}/abc/promote", headers=auth(tokens["admin"]))
    assert r.status_code == 400
    r = client.post(f"{API}/99/promote", headers=auth(tokens["admin"]))
    assert r.status_code == 409
