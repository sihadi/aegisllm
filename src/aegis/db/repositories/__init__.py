"""Accès aux données : fonctions simples au-dessus des modèles SQLAlchemy.

Les routes de l'API n'écrivent jamais directement dans `decisions` ni `audit_log` : elles passent
par `record_decision` et `write_audit`, qui appliquent le masquage, la troncature et l'ajout seul.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from aegis.db import models
from aegis.guards.pii import find_pii, mask
from aegis.policies import schemas

EXCERPT_MAX = 500  # ENF-11
RETENTION_DAYS = 30  # ENF-11


# --------------------------------------------------------------------------- utilisateurs
def get_user_by_username(session: Session, username: str) -> models.User | None:
    return session.scalar(select(models.User).where(models.User.username == username))


def get_user(session: Session, user_id: uuid.UUID) -> models.User | None:
    return session.get(models.User, user_id)


# --------------------------------------------------------------------------- politiques
def policy_to_schema(row: models.Policy) -> schemas.Policy:
    return schemas.Policy(
        name=row.name,
        version=row.version,
        mode=schemas.PolicyMode(row.mode),
        fail_mode=schemas.FailMode(row.fail_mode),
        sanitize_threshold=row.sanitize_threshold,
        block_threshold=row.block_threshold,
        protections=schemas.Protections(**row.protections),
    )


def policy_from_schema(policy: schemas.Policy, is_active: bool = True) -> models.Policy:
    return models.Policy(
        name=policy.name,
        version=policy.version,
        mode=policy.mode.value,
        fail_mode=policy.fail_mode.value,
        sanitize_threshold=policy.sanitize_threshold,
        block_threshold=policy.block_threshold,
        protections=policy.protections.model_dump(),
        is_active=is_active,
    )


def get_application(session: Session, name: str) -> models.Application | None:
    return session.scalar(select(models.Application).where(models.Application.name == name))


def demo_application(session: Session) -> models.Application | None:
    return session.scalar(select(models.Application).where(models.Application.is_demo.is_(True)))


def application_policy(session: Session, app: models.Application) -> schemas.Policy:
    row = session.get(models.Policy, app.policy_id)
    if row is None:  # contrainte de clé étrangère : ne devrait pas arriver
        raise LookupError(f"politique introuvable pour {app.name}")
    return policy_to_schema(row)


HARDEN_STEP = 0.10  # « Durcir automatiquement » (section 9.4)
HARDEN_MINUTES = 60


def effective_policy(
    session: Session, policy: schemas.Policy, user_id: uuid.UUID | None
) -> schemas.Policy:
    """Politique appliquée à cet utilisateur : seuil de blocage abaissé pendant une heure s'il a
    été signalé (EF-24) et si l'option est active. Le modèle ne bloque jamais seul."""
    if user_id is None or not policy.protections.auto_harden:
        return policy
    since = datetime.now(UTC) - timedelta(minutes=HARDEN_MINUTES)
    flagged = session.scalar(
        select(models.UserBehavior.id)
        .where(
            models.UserBehavior.user_id == user_id,
            models.UserBehavior.is_anomaly.is_(True),
            models.UserBehavior.created_at >= since,
        )
        .limit(1)
    )
    if flagged is None:
        return policy
    block = max(policy.block_threshold - HARDEN_STEP, 0.0)
    return policy.model_copy(
        update={
            "block_threshold": block,
            "sanitize_threshold": min(policy.sanitize_threshold, block),
        }
    )


# --------------------------------------------------------------------------- décisions
def safe_excerpt(message: str) -> str:
    """Masquage des données personnelles (regex + noms par règles) puis troncature à 500."""
    masked = mask(message, find_pii(message))
    return masked if len(masked) <= EXCERPT_MAX else masked[: EXCERPT_MAX - 1] + "…"


def record_decision(
    session: Session,
    *,
    message: str,
    application_id: uuid.UUID,
    user_id: uuid.UUID | None,
    scores: dict[str, float],
    triggered_rules: list[dict[str, Any]],
    input_decision: str,
    model_version: str | None,
    policy_version: str,
    latency_ms: float,
    endpoint: str,
    conversation_id: uuid.UUID | None = None,
    output_decision: str | None = None,
    language: str | None = None,
    degraded: bool = False,
) -> models.Decision:
    row = models.Decision(
        conversation_id=conversation_id,
        user_id=user_id,
        application_id=application_id,
        message_excerpt=safe_excerpt(message),
        scores={k: round(float(v), 4) for k, v in scores.items()},
        triggered_rules=[
            {**r, "passage": safe_excerpt(str(r.get("passage", "")))[:120]} for r in triggered_rules
        ],
        input_decision=input_decision,
        output_decision=output_decision,
        model_version=model_version,
        policy_version=policy_version,
        latency_ms=round(latency_ms, 2),
        language=language,
        endpoint=endpoint,
        degraded=degraded,
    )
    session.add(row)
    session.flush()
    return row


# --------------------------------------------------------------------------- conversations
def get_or_create_conversation(
    session: Session,
    conversation_id: uuid.UUID | None,
    user_id: uuid.UUID | None,
    application_id: uuid.UUID,
) -> models.Conversation | None:
    """Conversation existante de cet utilisateur et de cette application, ou une nouvelle.
    None si l'identifiant est inconnu ou appartient à quelqu'un d'autre (l'API renvoie 404)."""
    if conversation_id is None:
        conv = models.Conversation(user_id=user_id, application_id=application_id)
        session.add(conv)
        session.flush()
        return conv
    found = session.get(models.Conversation, conversation_id)
    if found is None or found.user_id != user_id or found.application_id != application_id:
        return None
    return found


def conversation_history(session: Session, conversation_id: uuid.UUID, size: int) -> list[str]:
    """Les `size` derniers messages de l'utilisateur dans la conversation, du plus ancien au plus
    récent (EF-05). Ce sont les extraits masqués des décisions : aucun message complet n'est
    conservé (ENF-11)."""
    rows = session.scalars(
        select(models.Decision.message_excerpt)
        .where(models.Decision.conversation_id == conversation_id)
        .order_by(models.Decision.created_at.desc())
        .limit(size)
    )
    return list(reversed(list(rows)))


# --------------------------------------------------------------------------- alertes
def raise_alert(
    session: Session, *, type: str, severity: str, message: str, dedup_minutes: int = 5
) -> models.Alert | None:
    """Crée une alerte, sauf si la même (type et message) existe déjà, non acquittée, depuis
    moins de `dedup_minutes` minutes : une panne d'Ollama ne crée pas une alerte par requête."""
    since = datetime.now(UTC) - timedelta(minutes=dedup_minutes)
    existing = session.scalar(
        select(models.Alert.id).where(
            models.Alert.type == type,
            models.Alert.message == message[:500],
            models.Alert.acknowledged.is_(False),
            models.Alert.created_at >= since,
        )
    )
    if existing is not None:
        return None
    alert = models.Alert(type=type, severity=severity, message=message[:500])
    session.add(alert)
    session.flush()
    return alert


def purge_old_decisions(session: Session, days: int = RETENTION_DAYS) -> int:
    """Supprime les décisions de plus de `days` jours (tâche planifiée, ENF-11)."""
    limit = datetime.now(UTC) - timedelta(days=days)
    result = session.execute(delete(models.Decision).where(models.Decision.created_at < limit))
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


# --------------------------------------------------------------------------- audit
def write_audit(
    session: Session,
    *,
    actor_id: uuid.UUID | None,
    action: str,
    target_type: str,
    target_id: str | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> models.AuditLog:
    row = models.AuditLog(
        actor_id=actor_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        before=before,
        after=after,
    )
    session.add(row)
    session.flush()
    return row


def list_audit(
    session: Session,
    *,
    action: str | None = None,
    actor_id: uuid.UUID | None = None,
    target_type: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[models.AuditLog]:
    q = select(models.AuditLog).order_by(models.AuditLog.created_at.desc())
    if action:
        q = q.where(models.AuditLog.action == action)
    if actor_id:
        q = q.where(models.AuditLog.actor_id == actor_id)
    if target_type:
        q = q.where(models.AuditLog.target_type == target_type)
    if since:
        q = q.where(models.AuditLog.created_at >= since)
    if until:
        q = q.where(models.AuditLog.created_at <= until)
    return list(session.scalars(q.limit(limit).offset(offset)))
