"""Contrôle d'accès (EF-02, critère E4) : chaque route déclare ses rôles et renvoie 403 sinon.

Le test parcourt toutes les routes de l'API : une route sans déclaration (ni `public`, ni
`require_role`) fait échouer le test. Pour chaque route protégée, chaque rôle non autorisé doit
recevoir 403, et un appel sans authentification 401.
"""

from __future__ import annotations

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from api.deps import route_access
from api.main import API_PREFIX, ROUTERS
from tests.integration.conftest import auth

pytestmark = pytest.mark.req("EF-02")

# Corps minimal valide par route, pour que le contrôle d'accès soit bien la cause du refus.
BODIES = {
    "/api/v1/analyze": {"message": "bonjour"},
    "/api/v1/feedback": {"decision_id": "00000000-0000-0000-0000-000000000000"},
}


def api_routes(client: TestClient) -> list[APIRoute]:
    """Routes de tous les routeurs inclus, avec leur chemin complet (/api/v1/…)."""
    out = []
    for router in ROUTERS:
        for r in router.routes:
            assert isinstance(r, APIRoute)
            out.append(r)
    return out


def full_path(route: APIRoute) -> str:
    return API_PREFIX + route.path


def test_every_route_declares_its_access(client: TestClient) -> None:
    routes = api_routes(client)
    assert len(routes) >= 7
    missing = [
        f"{sorted(r.methods)} {full_path(r)}" for r in routes if route_access(r.dependant) is None
    ]
    assert missing == [], f"routes sans déclaration de rôles : {missing}"


def test_public_routes_are_only_login_and_health(client: TestClient) -> None:
    public = sorted(
        full_path(r) for r in api_routes(client) if route_access(r.dependant) == {"public": True}
    )
    assert public == ["/api/v1/auth/token", "/api/v1/health"]


def test_forbidden_roles_get_403_and_anonymous_get_401(
    client: TestClient, tokens: dict[str, str]
) -> None:
    checked = 0
    for route in api_routes(client):
        access = route_access(route.dependant)
        assert access is not None
        if access.get("public"):
            continue
        method = sorted(route.methods)[0]
        path = full_path(route)
        body = BODIES.get(path)
        anonymous = client.request(method, path, json=body)
        assert anonymous.status_code == 401, (path, anonymous.text)
        assert anonymous.json()["error"]["code"] == "unauthenticated"
        for role, token in tokens.items():
            r = client.request(method, path, json=body, headers=auth(token))
            if role in access["roles"]:
                assert r.status_code != 403, (path, role, r.text)
            else:
                assert r.status_code == 403, (path, role, r.text)
                assert r.json()["error"]["code"] == "forbidden"
                checked += 1
    assert checked >= 5
