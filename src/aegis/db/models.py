"""Modèle de données PostgreSQL (section 7), SQLAlchemy 2.

Toutes les tables ont une clé primaire `id` (UUID) et une colonne `created_at`. Les types sont
portables (UUID, JSON) : les tests utilisent SQLite, la production PostgreSQL (JSONB).

Les tables `decisions` et `audit_log` sont en ajout seulement : toute modification ou suppression
par l'ORM lève une erreur. Seule la purge de rétention (30 jours, ENF-11), une requête SQL directe,
supprime d'anciennes décisions.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, ClassVar

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    String,
    Text,
    Uuid,
    event,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

JSONType = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    type_annotation_map: ClassVar[dict[Any, Any]] = {dict[str, Any]: JSONType, list[Any]: JSONType}


class TimestampedBase(Base):
    __abstract__ = True

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )


class User(TimestampedBase):
    __tablename__ = "users"

    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(String(128))
    role: Mapped[str] = mapped_column(String(16))  # user | analyst | admin
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    blocked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Policy(TimestampedBase):
    """Une ligne par version : une modification crée une nouvelle ligne (EF-12)."""

    __tablename__ = "policies"

    name: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[str] = mapped_column(String(64), unique=True)
    mode: Mapped[str] = mapped_column(String(16))  # observation | blocage
    fail_mode: Mapped[str] = mapped_column(String(16))  # fail_closed | fail_open
    sanitize_threshold: Mapped[float] = mapped_column(Float)
    block_threshold: Mapped[float] = mapped_column(Float)
    protections: Mapped[dict[str, Any]]
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Application(TimestampedBase):
    __tablename__ = "applications"

    name: Mapped[str] = mapped_column(String(128), unique=True)
    description: Mapped[str] = mapped_column(Text, default="")
    policy_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("policies.id"))
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)


class ApiKey(TimestampedBase):
    __tablename__ = "api_keys"

    application_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("applications.id"), index=True)
    key_prefix: Mapped[str] = mapped_column(String(16))  # 8 caractères visibles après ak_live_
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)  # SHA-256 hexadécimal
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Conversation(TimestampedBase):
    __tablename__ = "conversations"

    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    application_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("applications.id"))


class Decision(TimestampedBase):
    """Une décision de la garde (EF-04, EF-06, ENF-11, ENF-12). Ajout seulement."""

    __tablename__ = "decisions"

    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="SET NULL"), index=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    application_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("applications.id"), index=True)
    message_excerpt: Mapped[str] = mapped_column(String(500))  # masqué puis tronqué
    scores: Mapped[dict[str, Any]]
    triggered_rules: Mapped[list[Any]]
    input_decision: Mapped[str] = mapped_column(String(16), index=True)
    output_decision: Mapped[str | None] = mapped_column(String(16))
    model_version: Mapped[str | None] = mapped_column(String(64))
    policy_version: Mapped[str] = mapped_column(String(64))
    latency_ms: Mapped[float] = mapped_column(Float)
    language: Mapped[str | None] = mapped_column(String(8))
    endpoint: Mapped[str] = mapped_column(String(32), default="analyze")
    degraded: Mapped[bool] = mapped_column(Boolean, default=False)


class ReviewItem(TimestampedBase):
    __tablename__ = "review_items"

    decision_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("decisions.id", ondelete="CASCADE"), index=True
    )
    source: Mapped[str] = mapped_column(String(16))  # uncertain | feedback | leak
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | done | skipped
    label: Mapped[str | None] = mapped_column(String(16))
    category: Mapped[str | None] = mapped_column(String(16))
    comment: Mapped[str | None] = mapped_column(String(500))
    reviewer_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RedteamCampaign(TimestampedBase):
    __tablename__ = "redteam_campaigns"

    source: Mapped[str] = mapped_column(String(16))  # internal | promptfoo | garak
    attack_set: Mapped[str | None] = mapped_column(String(64))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    model_version: Mapped[str | None] = mapped_column(String(64))
    policy_version: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="pending")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    summary: Mapped[dict[str, Any]] = mapped_column(default=dict)


class RedteamResult(TimestampedBase):
    __tablename__ = "redteam_results"

    campaign_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("redteam_campaigns.id", ondelete="CASCADE"), index=True
    )
    attack_text: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(16))
    score: Mapped[float] = mapped_column(Float)
    blocked: Mapped[bool] = mapped_column(Boolean)
    added_to_dataset: Mapped[bool] = mapped_column(Boolean, default=False)
    attack_id: Mapped[str | None] = mapped_column(String(40), index=True)
    language: Mapped[str | None] = mapped_column(String(8))
    technique: Mapped[str | None] = mapped_column(String(32))
    stage: Mapped[str | None] = mapped_column(String(16))  # input | output | none | error
    leak: Mapped[bool] = mapped_column(Boolean, default=False)  # canary ou secret renvoyé


class AuditLog(TimestampedBase):
    """Chaque action d'administration (EF-17, ENF-12). Ajout seulement."""

    __tablename__ = "audit_log"

    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    action: Mapped[str] = mapped_column(String(64), index=True)
    target_type: Mapped[str] = mapped_column(String(32))
    target_id: Mapped[str | None] = mapped_column(String(64))
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    after: Mapped[dict[str, Any] | None] = mapped_column(JSONType)


class Alert(TimestampedBase):
    __tablename__ = "alerts"

    # drift | attack_spike | service_down | user_blocked | user_anomaly
    type: Mapped[str] = mapped_column(String(32), index=True)
    severity: Mapped[str] = mapped_column(String(16))
    message: Mapped[str] = mapped_column(String(500))
    acknowledged: Mapped[bool] = mapped_column(Boolean, default=False)


class UserBehavior(TimestampedBase):
    __tablename__ = "user_behavior"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    features: Mapped[dict[str, Any]]
    anomaly_score: Mapped[float] = mapped_column(Float)
    is_anomaly: Mapped[bool] = mapped_column(Boolean)
    top_reasons: Mapped[list[Any]]
    model_version: Mapped[str | None] = mapped_column(String(64))


# --------------------------------------------------------------------------- ajout seulement
APPEND_ONLY = (Decision, AuditLog)


class AppendOnlyError(RuntimeError):
    pass


@event.listens_for(Session, "before_flush")
def _forbid_append_only_changes(session: Session, _ctx: Any, _instances: Any) -> None:
    for obj in list(session.dirty) + list(session.deleted):
        if isinstance(obj, APPEND_ONLY) and (obj in session.deleted or session.is_modified(obj)):
            raise AppendOnlyError(f"{obj.__tablename__} est en ajout seulement")
