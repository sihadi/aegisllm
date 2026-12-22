"""Politiques (EF-12, EF-13) : lecture (analyst, admin), création, nouvelle version, simulation et
application (admin). Chaque version est conservée et chaque action est journalisée."""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from aegis.db import models
from aegis.db import repositories as repo
from aegis.policies import service, simulator
from aegis.policies.schemas import Policy
from api.deps import DbSession, Principal, require_role
from api.errors import ApiError
from api.schemas import ERRORS, ApplyRequest, PolicyOut, SimulateRequest

router = APIRouter(prefix="/policies", tags=["politiques"])
Admin = Annotated[Principal, Depends(require_role("admin"))]


def _out(db: DbSession, row: models.Policy) -> PolicyOut:
    apps = db.scalars(select(models.Application.name).where(models.Application.policy_id == row.id))
    return PolicyOut(
        id=row.id,
        created_at=row.created_at,
        name=row.name,
        version=row.version,
        mode=row.mode,
        fail_mode=row.fail_mode,
        sanitize_threshold=row.sanitize_threshold,
        block_threshold=row.block_threshold,
        protections=row.protections,
        applications=list(apps),
    )


def _get(db: DbSession, policy_id: uuid.UUID) -> models.Policy:
    row = db.get(models.Policy, policy_id)
    if row is None:
        raise ApiError(404, "Politique introuvable.")
    return row


def _application(db: DbSession, app_id: uuid.UUID | None) -> models.Application:
    app = db.get(models.Application, app_id) if app_id else repo.demo_application(db)
    if app is None:
        raise ApiError(404, "Application introuvable.")
    return app


@router.get(
    "",
    response_model=list[PolicyOut],
    responses={k: ERRORS[k] for k in (400, 401, 403)},
    summary="Politiques : dernière version de chacune, ou toutes les versions",
)
def list_policies(
    db: DbSession,
    _: Annotated[Principal, Depends(require_role("analyst", "admin"))],
    all_versions: Annotated[bool, Query(alias="all")] = False,
) -> list[PolicyOut]:
    if all_versions:
        rows = list(db.scalars(select(models.Policy).order_by(models.Policy.created_at.desc())))
    else:
        rows = service.latest_versions(db)
    return [_out(db, r) for r in rows]


@router.post(
    "",
    response_model=PolicyOut,
    status_code=201,
    responses={k: ERRORS[k] for k in (400, 401, 403, 409)},
    summary="Crée une politique (version 1)",
)
def create_policy(body: Policy, db: DbSession, principal: Admin) -> PolicyOut:
    try:
        row = service.create(db, body, principal.user_id)
    except service.PolicyError as exc:
        raise ApiError(409, str(exc), code="conflict") from exc
    db.commit()
    return _out(db, row)


@router.put(
    "/{policy_id}",
    response_model=PolicyOut,
    responses={k: ERRORS[k] for k in (400, 401, 403, 404, 409)},
    summary="Enregistre une nouvelle version (l'ancienne est conservée)",
)
def update_policy(policy_id: uuid.UUID, body: Policy, db: DbSession, principal: Admin) -> PolicyOut:
    try:
        row = service.new_version(db, _get(db, policy_id), body, principal.user_id)
    except service.PolicyError as exc:
        raise ApiError(409, str(exc), code="conflict") from exc
    db.commit()
    return _out(db, row)


@router.post(
    "/{policy_id}/simulate",
    responses={k: ERRORS[k] for k in (400, 401, 403, 404)},
    summary="Rejoue les décisions des 7 derniers jours avec cette politique",
)
def simulate_policy(
    policy_id: uuid.UUID, body: SimulateRequest, db: DbSession, _: Admin
) -> dict[str, Any]:
    candidate = repo.policy_to_schema(_get(db, policy_id))
    app = _application(db, body.application_id)
    current = repo.application_policy(db, app)
    result = simulator.simulate(db, app.id, current, candidate, days=body.days)
    return {
        "application": app.name,
        "current_version": current.version,
        "simulated_version": candidate.version,
        **result.as_dict(),
    }


@router.post(
    "/{policy_id}/apply",
    response_model=PolicyOut,
    responses={k: ERRORS[k] for k in (400, 401, 403, 404)},
    summary="Fait protéger une application par cette version (effet immédiat)",
)
def apply_policy(
    policy_id: uuid.UUID, body: ApplyRequest, db: DbSession, principal: Admin
) -> PolicyOut:
    row = _get(db, policy_id)
    service.apply(db, _application(db, body.application_id), row, principal.user_id)
    db.commit()
    return _out(db, row)
