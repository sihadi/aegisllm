"""Authentification (EF-01) : POST /auth/token et GET /auth/me."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from aegis.db import repositories as repo
from api.deps import ALL_ROLES, DbSession, Principal, get_settings_dep, public, require_role
from api.errors import ApiError
from api.limits import limiter, login_limit
from api.schemas import ERRORS, MeResponse, TokenResponse
from api.security import create_access_token, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])
GENERIC_FAILURE = "Identifiant ou mot de passe incorrect."


class LoginRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            # exemple de la documentation OpenAPI, pas un mot de passe
            "examples": [{"username": "analyste", "password": "••••••••••"}]  # nosec B105
        },
    )

    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


@router.post(
    "/token",
    response_model=TokenResponse,
    responses={k: ERRORS[k] for k in (400, 401, 403, 429)},
    dependencies=[Depends(public)],
    summary="Connexion : renvoie un JWT valable 30 minutes",
)
@limiter.limit(login_limit)
def login(request: Request, body: LoginRequest, db: DbSession) -> TokenResponse:
    user = repo.get_user_by_username(db, body.username)
    valid = verify_password(body.password, user.password_hash if user else None)
    if not valid or user is None or not user.is_active:
        repo.write_audit(
            db,
            actor_id=user.id if user else None,
            action="auth.login_failed",
            target_type="user",
            target_id=str(user.id) if user else None,
        )
        db.commit()
        raise ApiError(401, GENERIC_FAILURE)
    blocked = user.blocked_until
    if blocked and (blocked if blocked.tzinfo else blocked.replace(tzinfo=UTC)) > datetime.now(UTC):
        raise ApiError(403, "Compte temporairement bloqué.", code="user_blocked")
    token, expires_in = create_access_token(user.id, user.role, get_settings_dep(request))
    repo.write_audit(
        db, actor_id=user.id, action="auth.login", target_type="user", target_id=str(user.id)
    )
    db.commit()
    request.scope["state"]["user_id"] = str(user.id)
    return TokenResponse(access_token=token, expires_in=expires_in, role=user.role)


@router.get(
    "/me",
    response_model=MeResponse,
    responses={k: ERRORS[k] for k in (401, 403)},
    summary="Utilisateur connecté et son rôle",
)
def me(principal: Annotated[Principal, Depends(require_role(*ALL_ROLES))]) -> MeResponse:
    if principal.user is None:  # require_role sans api_key : toujours un utilisateur
        raise RuntimeError("principal sans utilisateur")
    return MeResponse(
        id=principal.user.id, username=principal.user.username, role=principal.user.role
    )
