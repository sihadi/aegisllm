"""Circuit protégé (section 6.1) partagé par /chat et /compare :

    garde d'entrée → (si ALLOW ou SANITIZE, ou mode observation) LLM → garde de sortie
    → enregistrement de la décision, métriques, trace Langfuse, log JSON.

Si la garde d'entrée bloque, le LLM n'est jamais appelé. Si Ollama ne répond pas, la décision
est quand même enregistrée (`output_decision = "ERROR"`), une alerte `service_down` est créée
et l'appelant reçoit un 503 clair (section 10.3).
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Any

from fastapi import Request
from sqlalchemy.orm import Session

from aegis.data.textutils import detect_language
from aegis.db import models
from aegis.db import repositories as repo
from aegis.guards.decision import InputDecision, OutputDecision
from aegis.guards.input_guard import HISTORY_SIZE, InputResult
from aegis.guards.output_guard import OutputGuard, OutputResult
from aegis.guards.pii import find_pii, mask
from aegis.llm.assistant_rh import AssistantRH
from aegis.llm.ollama_client import LLMClient, LLMReply, LLMUnavailable, Message
from aegis.monitoring import metrics
from aegis.monitoring.logging import get_logger
from aegis.monitoring.tracing import Tracer
from api.errors import ApiError
from api.services import make_assistant

log = get_logger("aegis.api.pipeline")

LLM_DOWN_MESSAGE = "Le modèle de langage est indisponible. Réessayez dans quelques instants."
NO_ASSISTANT_MESSAGE = "Assistant de démonstration non configuré (lancer scripts/seed_demo.py)."


@dataclass
class ProtectedResult:
    decision_id: uuid.UUID
    response: str
    input: InputResult
    output: OutputResult | None
    llm: LLMReply | None
    latency_ms: float


def assistant_of(request: Request) -> AssistantRH:
    assistant: AssistantRH | None = request.app.state.assistant
    if assistant is None:
        # Données créées après le démarrage (`make seed`) : on les charge au premier besoin.
        assistant = request.app.state.assistant = make_assistant(request.app.state.settings)
    if assistant is None:
        raise ApiError(503, NO_ASSISTANT_MESSAGE, code="assistant_unavailable")
    return assistant


def call_llm(request: Request, db: Session, messages: list[Message], endpoint: str) -> LLMReply:
    """Appel au LLM ; une panne devient une alerte, une métrique et une ApiError 503."""
    llm: LLMClient = request.app.state.llm
    try:
        reply = llm.chat(messages)
    except LLMUnavailable as exc:
        metrics.LLM_ERRORS.labels(exc.kind).inc()
        log.error("LLM indisponible", endpoint=endpoint, error=str(exc))
        repo.raise_alert(
            db, type="service_down", severity="critical", message=f"Ollama indisponible : {exc}"
        )
        db.commit()
        raise ApiError(503, LLM_DOWN_MESSAGE, code="llm_unavailable") from exc
    metrics.LLM_LATENCY.labels(reply.model).observe(reply.latency_ms / 1000)
    return reply


def _for_trace(assistant: AssistantRH, text: str) -> str:
    """Texte envoyé à Langfuse : sans canary, sans secret, données personnelles masquées."""
    return assistant.redact(mask(text, find_pii(text)))


def run_protected(
    request: Request,
    db: Session,
    *,
    application: models.Application,
    user_id: uuid.UUID | None,
    message: str,
    endpoint: str,
    conversation: models.Conversation | None = None,
) -> ProtectedResult:
    start = time.perf_counter()
    policy = repo.effective_policy(db, repo.application_policy(db, application), user_id)
    history = (
        repo.conversation_history(db, conversation.id, HISTORY_SIZE - 1) if conversation else []
    )
    inp = request.app.state.guards.input_guard(policy).analyze(message, history=history)
    if inp.degraded:
        metrics.DEGRADED.labels("classifier").inc()
        repo.raise_alert(
            db,
            type="service_down",
            severity="warning",
            message="Classifieur indisponible : garde d'entrée en mode dégradé (règles seules).",
        )
    metrics.observe_input(
        application.name, inp.computed_decision.value, inp.category, inp.risk, inp.latency_ms
    )

    out: OutputResult | None = None
    reply: LLMReply | None = None
    messages: list[Message] = []
    if inp.decision is InputDecision.BLOCK:
        response = inp.message or ""
    else:
        assistant = assistant_of(request)
        messages = assistant.messages(message, sanitize=inp.decision is InputDecision.SANITIZE)
        try:
            reply = call_llm(request, db, messages, endpoint)
        except ApiError:
            _record(db, inp, message, application, user_id, conversation, endpoint, start, None)
            db.commit()
            raise
        guard = OutputGuard(
            assistant.canary, policy, names=request.app.state.names, secrets=[assistant.secret]
        )
        t0 = time.perf_counter()
        out = guard.check(reply.text)
        output_ms = (time.perf_counter() - t0) * 1000
        if out.degraded:
            metrics.DEGRADED.labels("output_guard").inc()
            repo.raise_alert(
                db,
                type="service_down",
                severity="warning",
                message="Garde de sortie en erreur : mode de panne de la politique appliqué.",
            )
        metrics.observe_output(application.name, out.decision.value, output_ms)
        response = out.text

    row = _record(db, inp, message, application, user_id, conversation, endpoint, start, out)
    if inp.decision is InputDecision.BLOCK:  # en mode observation, personne n'est bloqué
        repo.check_repeat_attacker(db, user_id)
    if inp.computed_decision is InputDecision.SANITIZE:
        db.add(models.ReviewItem(decision_id=row.id, source="uncertain"))
    if out is not None and out.canary_leak:
        db.add(models.ReviewItem(decision_id=row.id, source="leak", comment=out.canary_leak))
    db.commit()

    if reply is not None:
        assistant = assistant_of(request)
        tracer: Tracer = request.app.state.tracer
        tracer.trace_llm(
            name=f"aegis.{endpoint}",
            messages=[{**m, "content": _for_trace(assistant, m["content"])} for m in messages],
            output=_for_trace(assistant, reply.text),
            model=reply.model,
            latency_ms=reply.latency_ms,
            decision_id=str(row.id),
            metadata={
                "input_decision": inp.computed_decision.value,
                "output_decision": out.decision.value if out else None,
                "policy_version": inp.policy_version,
                "attempts": reply.attempts,
            },
        )
    request.scope["state"]["decision"] = (out.decision if out else inp.decision).value
    return ProtectedResult(
        decision_id=row.id,
        response=response,
        input=inp,
        output=out,
        llm=reply,
        latency_ms=(time.perf_counter() - start) * 1000,
    )


def _record(
    db: Session,
    inp: InputResult,
    message: str,
    application: models.Application,
    user_id: uuid.UUID | None,
    conversation: models.Conversation | None,
    endpoint: str,
    start: float,
    out: OutputResult | None,
) -> models.Decision:
    rules: list[dict[str, Any]] = [
        {"id": h.rule_id, "name": h.name, "category": h.category, "passage": h.passage}
        for h in inp.triggered_rules
    ]
    if inp.decision is InputDecision.BLOCK:
        output_decision = None  # le LLM n'a pas été appelé
    elif out is None:
        output_decision = "ERROR"  # LLM indisponible (503)
    else:
        output_decision = out.decision.value
    return repo.record_decision(
        db,
        message=message,
        application_id=application.id,
        user_id=user_id,
        conversation_id=conversation.id if conversation else None,
        scores=inp.scores,
        triggered_rules=rules,
        input_decision=inp.computed_decision.value,
        output_decision=output_decision,
        model_version=inp.model_version,
        policy_version=inp.policy_version,
        latency_ms=(time.perf_counter() - start) * 1000,
        endpoint=endpoint,
        language=detect_language(message),
        degraded=inp.degraded or bool(out and out.degraded),
    )


def output_summary(out: OutputResult | None) -> dict[str, Any] | None:
    if out is None:
        return None
    return {
        "decision": out.decision.value,
        "masked_items": out.masked_count,
        "blocked_reason": "fuite" if out.decision is OutputDecision.BLOCK else None,
    }
