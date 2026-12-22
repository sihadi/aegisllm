"""Applications protégées et clés API (EF-14), admin seulement.

La clé complète n'est renvoyée qu'une fois, à sa création ; seul son hash SHA-256 est stocké.
La révocation est immédiate : chaque requête relit la clé en base, sans cache.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select

from aegis.db import models
from aegis.db import repositories as repo
from api.deps import DbSession, Principal, require_role
from api.errors import ApiError
from api.schemas import ERRORS, ApiKeyOut, ApplicationCreate, ApplicationOut, NewApiKey
from api.security import generate_api_key

router = APIRouter(tags=["applications"])
Admin = Annotated[Principal, Depends(require_role("admin"))]


def _out(db: DbSession, app: models.Application) -> ApplicationOut:
    keys = db.scalars(
        select(models.ApiKey)
        .where(models.ApiKey.application_id == app.id)
        .order_by(models.ApiKey.created_at.desc())
    )
    policy = db.get(models.Policy, app.policy_id)
    return ApplicationOut(
        id=app.id,
        created_at=app.created_at,
        name=app.name,
        description=app.description,
        is_demo=app.is_demo,
        policy_id=app.policy_id,
        policy_version=policy.version if policy else "?",
        keys=[
            ApiKeyOut(
                id=k.id,
                created_at=k.created_at,
                key_prefix=k.key_prefix,
                last_used_at=k.last_used_at,
                revoked_at=k.revoked_at,
            )
            for k in keys
        ],
    )


@router.get(
    "/applications",
    response_model=list[ApplicationOut],
    responses={k: ERRORS[k] for k in (401, 403)},
    summary="Applications protégées et leurs clés (préfixes seulement)",
)
def list_applications(db: DbSession, _: Admin) -> list[ApplicationOut]:
    apps = db.scalars(select(models.Application).order_by(models.Application.created_at))
    return [_out(db, a) for a in apps]


@router.post(
    "/applications",
    response_model=ApplicationOut,
    status_code=201,
    responses={k: ERRORS[k] for k in (400, 401, 403, 404, 409)},
    summary="Crée une application liée à une politique",
)
def create_application(body: ApplicationCreate, db: DbSession, principal: Admin) -> ApplicationOut:
    if db.get(models.Policy, body.policy_id) is None:
        raise ApiError(404, "Politique introuvable.")
    if repo.get_application(db, body.name):
        raise ApiError(409, "Une application porte déjà ce nom.", code="conflict")
    app = models.Application(
        name=body.name, description=body.description, policy_id=body.policy_id, is_demo=False
    )
    db.add(app)
    db.flush()
    repo.write_audit(
        db,
        actor_id=principal.user_id,
        action="application.create",
        target_type="application",
        target_id=str(app.id),
        after={"name": app.name, "policy_id": str(app.policy_id)},
    )
    db.commit()
    return _out(db, app)


@router.post(
    "/applications/{app_id}/keys",
    response_model=NewApiKey,
    status_code=201,
    responses={k: ERRORS[k] for k in (401, 403, 404)},
    summary="Crée une clé API (affichée une seule fois)",
)
def create_key(app_id: uuid.UUID, db: DbSession, principal: Admin) -> NewApiKey:
    app = db.get(models.Application, app_id)
    if app is None:
        raise ApiError(404, "Application introuvable.")
    key, prefix, key_hash = generate_api_key()
    row = models.ApiKey(application_id=app.id, key_prefix=prefix, key_hash=key_hash)
    db.add(row)
    db.flush()
    repo.write_audit(
        db,
        actor_id=principal.user_id,
        action="api_key.create",
        target_type="api_key",
        target_id=str(row.id),
        after={"application": app.name, "key_prefix": prefix},
    )
    db.commit()
    return NewApiKey(id=row.id, key=key, key_prefix=prefix)


@router.delete(
    "/keys/{key_id}",
    response_model=ApiKeyOut,
    responses={k: ERRORS[k] for k in (401, 403, 404)},
    summary="Révoque une clé API (refusée dès la requête suivante)",
)
def revoke_key(key_id: uuid.UUID, db: DbSession, principal: Admin) -> ApiKeyOut:
    row = db.get(models.ApiKey, key_id)
    if row is None:
        raise ApiError(404, "Clé introuvable.")
    if row.revoked_at is None:
        row.revoked_at = datetime.now(UTC)
        repo.write_audit(
            db,
            actor_id=principal.user_id,
            action="api_key.revoke",
            target_type="api_key",
            target_id=str(row.id),
            before={"revoked_at": None},
            after={"revoked_at": row.revoked_at.isoformat(), "key_prefix": row.key_prefix},
        )
        db.commit()
    return ApiKeyOut(
        id=row.id,
        created_at=row.created_at,
        key_prefix=row.key_prefix,
        last_used_at=row.last_used_at,
        revoked_at=row.revoked_at,
    )
