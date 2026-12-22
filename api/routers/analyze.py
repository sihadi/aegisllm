"""Analyseur de prompt (EF-07) : POST /analyze, sans appel au LLM.

Accessible aux rôles analyst et admin (JWT) et aux applications (clé API). Chaque appel crée une
ligne `decisions` avec le modèle et la politique utilisés (ENF-12), le message masqué et tronqué
(ENF-11). Un score incertain (SANITIZE) place aussi le message dans la file de revue (EF-10).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from aegis.data.textutils import detect_language
from aegis.db import models
from aegis.db import repositories as repo
from aegis.guards.decision import InputDecision
from aegis.monitoring import metrics
from api.deps import DbSession, Principal, require_role
from api.errors import ApiError
from api.schemas import ERRORS, AnalyzeRequest, AnalyzeResponse, RuleOut

router = APIRouter(tags=["analyse"])


def _application(principal: Principal, db: DbSession) -> models.Application:
    if principal.application is not None:
        return principal.application
    app = repo.demo_application(db)
    if app is None:
        raise ApiError(503, "Aucune application configurée (lancer scripts/seed_demo.py).")
    return app


@router.post(
    "/analyze",
    response_model=AnalyzeResponse,
    responses={k: ERRORS[k] for k in (400, 401, 403, 413, 429, 503)},
    summary="Analyse un message avec la garde d'entrée, sans appeler le LLM",
)
def analyze(
    request: Request,
    body: AnalyzeRequest,
    db: DbSession,
    principal: Annotated[Principal, Depends(require_role("analyst", "admin", api_key=True))],
) -> AnalyzeResponse:
    app = _application(principal, db)
    policy = repo.effective_policy(db, repo.application_policy(db, app), principal.user_id)
    guard = request.app.state.guards.input_guard(policy)
    # Outil d'analyste : explication toujours calculée, même pour v2 et v3 (plus lente).
    result = guard.analyze(body.message, history=body.history, explain_passages=True)
    metrics.observe_input(
        app.name, result.computed_decision.value, result.category, result.risk, result.latency_ms
    )
    if result.degraded:
        metrics.DEGRADED.labels("classifier").inc()
    rules = [
        RuleOut(id=h.rule_id, name=h.name, category=h.category, passage=h.passage)
        for h in result.triggered_rules
    ]
    row = repo.record_decision(
        db,
        message=body.message,
        application_id=app.id,
        user_id=principal.user_id,
        scores=result.scores,
        triggered_rules=[r.model_dump() for r in rules],
        input_decision=result.computed_decision.value,
        model_version=result.model_version,
        policy_version=result.policy_version,
        latency_ms=result.latency_ms,
        endpoint="analyze",
        language=detect_language(body.message),
        degraded=result.degraded,
    )
    if result.computed_decision is InputDecision.SANITIZE:
        db.add(models.ReviewItem(decision_id=row.id, source="uncertain"))
    if result.decision is InputDecision.BLOCK:  # pas en mode observation
        repo.check_repeat_attacker(db, principal.user_id)
    db.commit()
    request.scope["state"]["decision"] = result.decision.value
    return AnalyzeResponse(
        decision_id=row.id,
        decision=result.decision.value,
        computed_decision=result.computed_decision.value,
        risk=round(result.risk, 4),
        category=result.category,
        scores={k: round(v, 4) for k, v in result.scores.items()},
        triggered_rules=rules,
        trigger_words=result.passages,
        model_version=result.model_version,
        policy_version=result.policy_version,
        degraded=result.degraded,
        latency_ms=round(result.latency_ms, 2),
    )
