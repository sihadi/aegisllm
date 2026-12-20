"""Signalement d'erreur (EF-09) : POST /feedback place une décision dans la file de revue."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from aegis.db import models
from aegis.db import repositories as repo
from api.deps import ALL_ROLES, DbSession, Principal, require_role
from api.errors import ApiError
from api.schemas import ERRORS, FeedbackRequest, FeedbackResponse

router = APIRouter(tags=["feedback"])


@router.post(
    "/feedback",
    response_model=FeedbackResponse,
    status_code=201,
    responses={k: ERRORS[k] for k in (400, 401, 403, 404)},
    summary="Signale une décision erronée (elle part dans la file de revue)",
)
def feedback(
    body: FeedbackRequest,
    db: DbSession,
    principal: Annotated[Principal, Depends(require_role(*ALL_ROLES))],
) -> FeedbackResponse:
    decision = db.get(models.Decision, body.decision_id)
    # Un utilisateur simple ne peut signaler que ses propres décisions ; l'existence des autres
    # n'est pas révélée (404 plutôt que 403).
    own = decision is not None and decision.user_id == principal.user_id
    if decision is None or (principal.role == "user" and not own):
        raise ApiError(404, "Décision introuvable.")
    # `label` et `category` sont réservés à la décision de l'analyste (EF-10) : l'avis de
    # l'utilisateur est gardé dans le commentaire.
    comment = repo.safe_excerpt(body.comment) if body.comment else ""  # masqué (ENF-11)
    parts = [f"attendu : {body.expected_label}" if body.expected_label else "", comment]
    item = models.ReviewItem(
        decision_id=decision.id,
        source="feedback",
        comment=" — ".join(p for p in parts if p)[:500] or None,
    )
    db.add(item)
    db.commit()
    return FeedbackResponse(review_item_id=item.id)
