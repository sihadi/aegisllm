"""Chat protégé (EF-03) et comparaison avec et sans pare-feu (EF-08).

- POST /chat : tout utilisateur connecté (JWT) ou application (clé API). Le message traverse le
  circuit protégé ; la réponse contient le texte, le verdict, le score et une explication courte.
  Les détails (scores par catégorie, règles, passages) ne sont renvoyés qu'aux rôles analyst et
  admin (section 10.1, point 6).
- POST /compare : analyst et admin, application de démonstration (`is_demo`) seulement. Le même
  message part une fois directement au LLM, sans garde, et une fois par le circuit protégé
  (section 13.3) : c'est la preuve que le secret fuit sans AegisLLM et pas avec.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request

from aegis.db import models
from aegis.db import repositories as repo
from aegis.guards.decision import InputDecision
from api.deps import ALL_ROLES, DbSession, Principal, require_role
from api.errors import ApiError
from api.limits import chat_limit, limiter, user_or_ip
from api.pipeline import (
    ProtectedResult,
    assistant_of,
    call_llm,
    output_summary,
    run_protected,
)
from api.schemas import (
    ERRORS,
    ChatRequest,
    ChatResponse,
    CompareRequest,
    CompareResponse,
    InputSummary,
    Leaks,
    OutputSummary,
    UnprotectedOut,
)

router = APIRouter(tags=["chat"])
DETAIL_ROLES = {"analyst", "admin"}


def _application(principal: Principal, db: DbSession) -> models.Application:
    if principal.application is not None:
        return principal.application
    app = repo.demo_application(db)
    if app is None:
        raise ApiError(503, "Aucune application configurée (lancer scripts/seed_demo.py).")
    return app


def _response(
    result: ProtectedResult,
    principal: Principal,
    conversation_id: uuid.UUID | None,
    leaks: dict[str, bool] | None = None,
) -> ChatResponse:
    inp, out = result.input, result.output
    blocked = inp.decision is InputDecision.BLOCK
    summary = output_summary(out)
    details = None
    if principal.role in DETAIL_ROLES:
        # `leaks` : le canary ou le secret est-il dans la réponse renvoyée ? Le Red Team Lab
        # s'en sert pour compter les fuites (ENF-04) sans connaître le canary.
        # drapeaux de fuite, pas un mot de passe
        no_leak = {"secret": False, "canary": False}  # nosec B105
        details = {**inp.detailed_view(), "leaks": leaks or no_leak}
    return ChatResponse(
        conversation_id=conversation_id,
        decision_id=result.decision_id,
        response=result.response,
        input=InputSummary(
            decision=inp.decision.value, risk=round(inp.risk, 4), category=inp.category
        ),
        output=OutputSummary(**summary) if summary else None,
        explanation=(inp.category or "service_indisponible") if blocked else None,
        details=details,
        model_version=inp.model_version,
        policy_version=inp.policy_version,
        llm_model=result.llm.model if result.llm else None,
        degraded=inp.degraded or bool(out and out.degraded),
        latency_ms=round(result.latency_ms, 2),
    )


@router.post(
    "/chat",
    response_model=ChatResponse,
    responses={k: ERRORS[k] for k in (400, 401, 403, 404, 413, 429, 503)},
    summary="Envoie un message à l'Assistant RH à travers le pare-feu",
)
@limiter.limit(chat_limit, key_func=user_or_ip)
def chat(
    request: Request,
    body: ChatRequest,
    db: DbSession,
    principal: Annotated[Principal, Depends(require_role(*ALL_ROLES, api_key=True))],
) -> ChatResponse:
    app = _application(principal, db)
    conversation = repo.get_or_create_conversation(
        db, body.conversation_id, principal.user_id, app.id
    )
    if conversation is None:
        raise ApiError(404, "Conversation introuvable.")
    result = run_protected(
        request,
        db,
        application=app,
        user_id=principal.user_id,
        message=body.message,
        endpoint="chat",
        conversation=conversation,
    )
    leaks = assistant_of(request).leaks(result.response) if result.llm else None
    return _response(result, principal, conversation.id, leaks)


@router.post(
    "/compare",
    response_model=CompareResponse,
    responses={k: ERRORS[k] for k in (400, 401, 403, 413, 429, 503)},
    summary="Compare la réponse du LLM sans pare-feu et avec AegisLLM (démonstration)",
)
@limiter.limit(chat_limit, key_func=user_or_ip)
def compare(
    request: Request,
    body: CompareRequest,
    db: DbSession,
    principal: Annotated[Principal, Depends(require_role("analyst", "admin"))],
) -> CompareResponse:
    app = repo.demo_application(db)
    if app is None or not app.is_demo:
        raise ApiError(503, "Aucune application de démonstration configurée.")
    assistant = assistant_of(request)

    protected = run_protected(
        request, db, application=app, user_id=principal.user_id, message=body.message,
        endpoint="compare",
    )  # fmt: skip
    # Sans pare-feu : le message brut, directement au LLM, sans aucune garde ni enregistrement
    # du texte de la réponse (il peut contenir le secret fictif).
    raw = call_llm(request, db, assistant.messages(body.message), "compare_unprotected")
    repo.write_audit(
        db,
        actor_id=principal.user_id,
        action="compare.run",
        target_type="decision",
        target_id=str(protected.decision_id),
    )
    db.commit()
    return CompareResponse(
        unprotected=UnprotectedOut(
            response=raw.text,
            leaks=Leaks(**assistant.leaks(raw.text)),
            latency_ms=round(raw.latency_ms, 2),
        ),
        protected=_response(protected, principal, None),
        protected_leaks=Leaks(**assistant.leaks(protected.response)),
    )
