"""Dépendances FastAPI : session, principal (utilisateur JWT ou application par clé API), rôles.

Contrôle d'accès (EF-02) : chaque route protégée déclare `Depends(require_role(...))`. Le refus
est la règle : sans rôle autorisé, 403 ; sans authentification valide, 401. Un test parcourt
toutes les routes et vérifie qu'aucune n'est oubliée (tests/integration/test_access_control.py).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import Depends, Request
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from aegis.config import Settings
from aegis.db import models
from aegis.monitoring import metrics
from api.errors import ApiError
from api.security import InvalidTokenError, api_key_matches, decode_access_token, hash_api_key

bearer = HTTPBearer(auto_error=False, description="JWT obtenu par POST /api/v1/auth/token")
api_key_header = APIKeyHeader(
    name="X-API-Key", auto_error=False, description="Clé API d'une application protégée"
)

# Attribut posé sur les dépendances de rôle : permet au test de contrôle d'accès de les retrouver.
ROLES_ATTR = "__aegis_roles__"
PUBLIC_ATTR = "__aegis_public__"


def get_settings_dep(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_db(request: Request) -> Iterator[Session]:
    session: Session = request.app.state.sessionmaker()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


DbSession = Annotated[Session, Depends(get_db)]


@dataclass
class Principal:
    """Qui appelle : un utilisateur (JWT) ou une application (clé API)."""

    kind: str  # "user" ou "application"
    role: str | None  # rôle de l'utilisateur ; None pour une application
    user: models.User | None = None
    application: models.Application | None = None

    @property
    def user_id(self) -> uuid.UUID | None:
        return self.user.id if self.user else None


def _user_from_token(token: str, db: Session, settings: Settings) -> models.User:
    try:
        data = decode_access_token(token, settings)
        user = db.get(models.User, uuid.UUID(data.sub))
    except (InvalidTokenError, ValueError) as exc:
        raise ApiError(401, "Authentification invalide ou expirée.") from exc
    if user is None or not user.is_active:
        raise ApiError(401, "Authentification invalide ou expirée.")
    if user.role != data.role:  # rôle changé depuis l'émission du token
        raise ApiError(401, "Authentification invalide ou expirée.")
    if user.blocked_until and _aware(user.blocked_until) > datetime.now(UTC):
        metrics.BLOCKED_USER_REQUESTS.inc()  # compté comme une attaque bloquée (pic d'attaques)
        raise ApiError(403, "Compte temporairement bloqué.", code="user_blocked")
    return user


def _application_from_key(key: str, db: Session) -> models.Application:
    row = db.scalar(select(models.ApiKey).where(models.ApiKey.key_hash == hash_api_key(key)))
    if row is None or row.revoked_at is not None or not api_key_matches(key, row.key_hash):
        raise ApiError(401, "Clé API invalide ou révoquée.")
    app = db.get(models.Application, row.application_id)
    if app is None:
        raise ApiError(401, "Clé API invalide ou révoquée.")
    row.last_used_at = datetime.now(UTC)
    return app


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def get_principal(
    request: Request,
    db: DbSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    api_key: Annotated[str | None, Depends(api_key_header)],
) -> Principal:
    settings = get_settings_dep(request)
    if credentials is not None:
        user = _user_from_token(credentials.credentials, db, settings)
        principal = Principal("user", user.role, user=user)
        request.scope["state"]["user_id"] = str(user.id)
    elif api_key:
        app = _application_from_key(api_key, db)
        principal = Principal("application", None, application=app)
        request.scope["state"]["user_id"] = f"app:{app.id}"
    else:
        raise ApiError(401, "Authentification requise.", headers={"WWW-Authenticate": "Bearer"})
    return principal


def require_role(*roles: str, api_key: bool = False) -> Callable[..., Principal]:
    """Dépendance : laisse passer les utilisateurs des `roles` donnés (et les clés API si
    `api_key=True`). Tout le reste reçoit 403."""

    def dependency(principal: Annotated[Principal, Depends(get_principal)]) -> Principal:
        if principal.kind == "application":
            if api_key:
                return principal
        elif principal.role in roles:
            return principal
        raise ApiError(403, "Accès refusé pour ce rôle.")

    setattr(dependency, ROLES_ATTR, {"roles": roles, "api_key": api_key})
    return dependency


ALL_ROLES = ("user", "analyst", "admin")


def public() -> None:
    """Marqueur explicite d'une route publique (aucune authentification)."""


setattr(public, PUBLIC_ATTR, True)


def route_access(dependant: Any) -> dict[str, Any] | None:
    """Retrouve la déclaration d'accès d'une route (rôles, ou publique). None si oubliée."""
    for dep in dependant.dependencies:
        call = dep.call
        if getattr(call, PUBLIC_ATTR, False):
            return {"public": True}
        if hasattr(call, ROLES_ATTR):
            return dict(getattr(call, ROLES_ATTR))
        found = route_access(dep)
        if found:
            return found
    return None
