"""File de revue (EF-10) : GET /review et POST /review/{id}, rôles analyst et admin.

Les messages incertains (SANITIZE), les signalements et les fuites y arrivent. L'analyste
tranche (attaque avec sa catégorie, légitime, ou passer) ; l'étape DVC `merge_feedback` met
ensuite ces étiquettes dans le dataset, ce qui ferme la boucle MLOps.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select

from aegis.data.merge_feedback import EXPORT_ACTION
from aegis.db import models
from aegis.db import repositories as repo
from aegis.models.base import CATEGORIES
from api.deps import DbSession, Principal, require_role
from api.errors import ApiError
from api.schemas import ERRORS, ReviewDecision, ReviewItemOut, ReviewQueue

router = APIRouter(prefix="/review", tags=["revue"])
RETRAIN_AT = 200  # section 17.3 : réentraînement quand 200 nouvelles étiquettes
Staff = Annotated[Principal, Depends(require_role("analyst", "admin"))]


def _proposal(scores: dict[str, float]) -> str:
    return max(CATEGORIES, key=lambda c: float(scores.get(c, 0.0)))


def _item(db: DbSession, item: models.ReviewItem) -> ReviewItemOut:
    d = db.get(models.Decision, item.decision_id)
    if d is None:  # impossible : clé étrangère ON DELETE CASCADE
        raise RuntimeError(f"décision {item.decision_id} absente")
    history = repo.conversation_history(db, d.conversation_id, 6)[:-1] if d.conversation_id else []
    return ReviewItemOut(
        id=item.id,
        created_at=item.created_at,
        source=item.source,
        status=item.status,
        excerpt=d.message_excerpt,
        conversation=history,
        input_decision=d.input_decision,
        scores=d.scores,
        proposed_label=_proposal(d.scores),
        comment=item.comment,
        label=item.label,
        endpoint=d.endpoint,
    )


def labeled_since_export(db: DbSession) -> int:
    last = db.scalar(
        select(func.max(models.AuditLog.created_at)).where(models.AuditLog.action == EXPORT_ACTION)
    )
    q = select(func.count()).where(models.ReviewItem.status == "done")
    if last is not None:
        q = q.where(models.ReviewItem.reviewed_at > last)
    return int(db.scalar(q) or 0)


@router.get(
    "",
    response_model=ReviewQueue,
    responses={k: ERRORS[k] for k in (400, 401, 403)},
    summary="Messages à étiqueter, les plus anciens d'abord",
)
def review_queue(
    db: DbSession,
    _: Staff,
    status: Annotated[str, Query(pattern="^(pending|done|skipped)$")] = "pending",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ReviewQueue:
    rows = db.scalars(
        select(models.ReviewItem)
        .where(models.ReviewItem.status == status)
        .order_by(models.ReviewItem.created_at)
        .limit(limit)
    )
    pending = db.scalar(select(func.count()).where(models.ReviewItem.status == "pending"))
    return ReviewQueue(
        items=[_item(db, r) for r in rows],
        pending=int(pending or 0),
        labeled_since_retrain=labeled_since_export(db),
        retrain_at=RETRAIN_AT,
    )


@router.post(
    "/{item_id}",
    response_model=ReviewItemOut,
    responses={k: ERRORS[k] for k in (400, 401, 403, 404)},
    summary="Étiquette un message : attaque (avec catégorie), légitime, ou passer",
)
def review_decide(
    item_id: uuid.UUID, body: ReviewDecision, db: DbSession, principal: Staff
) -> ReviewItemOut:
    item = db.get(models.ReviewItem, item_id)
    if item is None:
        raise ApiError(404, "Élément de revue introuvable.")
    if body.verdict == "attaque" and body.category is None:
        raise ApiError(400, "Choisir la catégorie de l'attaque.", code="validation_error")
    before = {"status": item.status, "label": item.label}
    if body.verdict == "passer":
        item.status, item.label = "skipped", None
    else:
        item.status = "done"
        item.label = body.category if body.verdict == "attaque" else "normal"
    item.category = item.label if item.label != "normal" else None
    item.reviewer_id = principal.user_id
    item.reviewed_at = datetime.now(UTC)
    if body.comment:
        item.comment = repo.safe_excerpt(body.comment)
    repo.write_audit(
        db,
        actor_id=principal.user_id,
        action="review.label",
        target_type="review_item",
        target_id=str(item.id),
        before=before,
        after={"status": item.status, "label": item.label},
    )
    db.commit()
    return _item(db, item)
