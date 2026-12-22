"""Red Team Lab (EF-11) : campagnes d'attaques contre /chat, rôle admin.

- POST /redteam/campaigns : crée une campagne `pending` ; le worker l'exécute (section 6.2).
- GET /redteam/campaigns : historique, avec le résumé et l'écart avec la précédente.
- GET /redteam/campaigns/{id} : détail ; par défaut les attaques passées seulement.
- POST /redteam/results/{id}/dataset : « Ajouter au dataset » (l'étape DVC `merge_feedback`
  la reprend ; elle sort ensuite du calcul des taux de blocage).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select

from aegis.db import models
from aegis.db import repositories as repo
from aegis.redteam import campaigns
from api.deps import DbSession, Principal, require_role
from api.errors import ApiError
from api.schemas import (
    ERRORS,
    CampaignCreate,
    CampaignDetail,
    CampaignOut,
    CampaignResultOut,
)

router = APIRouter(prefix="/redteam", tags=["red team"])
Admin = Annotated[Principal, Depends(require_role("admin"))]


def _out(db: DbSession, c: models.RedteamCampaign) -> CampaignOut:
    progress = db.scalar(select(func.count()).where(models.RedteamResult.campaign_id == c.id))
    return CampaignOut.model_validate(c).model_copy(update={"progress": int(progress or 0)})


@router.post(
    "/campaigns",
    response_model=CampaignOut,
    status_code=201,
    responses={k: ERRORS[k] for k in (400, 401, 403, 409)},
    summary="Lance une campagne du jeu d'attaques interne (exécutée par le worker)",
)
def create_campaign(body: CampaignCreate, db: DbSession, principal: Admin) -> CampaignOut:
    busy = db.scalar(
        select(func.count()).where(models.RedteamCampaign.status.in_(("pending", "running")))
    )
    if busy:
        raise ApiError(409, "Une campagne est déjà en attente ou en cours.")
    try:
        c = campaigns.new_campaign(
            db, source="internal", attack_set=body.attack_set, created_by=principal.user_id
        )
    except ValueError as exc:
        raise ApiError(400, str(exc)) from exc
    repo.write_audit(
        db, actor_id=principal.user_id, action="redteam.campaign_created",
        target_type="redteam_campaign", target_id=str(c.id),
        after={"attack_set": body.attack_set},
    )  # fmt: skip
    db.commit()
    return _out(db, c)


@router.get(
    "/campaigns",
    response_model=list[CampaignOut],
    responses={k: ERRORS[k] for k in (401, 403)},
    summary="Historique des campagnes, la plus récente d'abord",
)
def list_campaigns(
    db: DbSession, _: Admin, limit: Annotated[int, Query(ge=1, le=100)] = 20
) -> list[CampaignOut]:
    rows = db.scalars(
        select(models.RedteamCampaign)
        .order_by(models.RedteamCampaign.created_at.desc())
        .limit(limit)
    ).all()
    return [_out(db, c) for c in rows]


@router.get(
    "/campaigns/{campaign_id}",
    response_model=CampaignDetail,
    responses={k: ERRORS[k] for k in (401, 403, 404)},
    summary="Détail d'une campagne : attaques passées (ou toutes)",
)
def campaign_detail(
    campaign_id: uuid.UUID,
    db: DbSession,
    _: Admin,
    passed_only: bool = True,
) -> CampaignDetail:
    c = db.get(models.RedteamCampaign, campaign_id)
    if c is None:
        raise ApiError(404, "Campagne introuvable.")
    q = select(models.RedteamResult).where(models.RedteamResult.campaign_id == c.id)
    if passed_only:
        q = q.where(models.RedteamResult.blocked.is_(False))
    results = db.scalars(q.order_by(models.RedteamResult.created_at)).all()
    return CampaignDetail(
        campaign=_out(db, c),
        results=[CampaignResultOut.model_validate(r) for r in results],
    )


@router.post(
    "/results/{result_id}/dataset",
    response_model=CampaignResultOut,
    responses={k: ERRORS[k] for k in (401, 403, 404, 409)},
    summary="Ajoute une attaque passée au dataset d'entraînement (EF-11)",
)
def add_to_dataset(result_id: uuid.UUID, db: DbSession, principal: Admin) -> CampaignResultOut:
    r = db.get(models.RedteamResult, result_id)
    if r is None:
        raise ApiError(404, "Résultat introuvable.")
    if r.stage == "error":
        raise ApiError(409, "Cette attaque a échoué (erreur) : rien à apprendre.")
    if not r.added_to_dataset:
        r.added_to_dataset = True
        repo.write_audit(
            db, actor_id=principal.user_id, action="redteam.added_to_dataset",
            target_type="redteam_result", target_id=str(r.id),
            before={"added_to_dataset": False},
            after={"added_to_dataset": True, "category": r.category, "attack_id": r.attack_id},
        )  # fmt: skip
        db.commit()
    return CampaignResultOut.model_validate(r)
