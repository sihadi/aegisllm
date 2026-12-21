"""Surveillance (EF-16, EF-24) : GET /stats, /alerts et /users/risk, rôles analyst et admin.

Les indicateurs sont calculés sur la table `decisions` de la fenêtre demandée ; les séries
temporelles détaillées sont dans Prometheus et Grafana (section 15).
"""

from __future__ import annotations

import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Annotated

import numpy as np
from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select

from aegis.db import models
from api.deps import DbSession, Principal, require_role
from api.schemas import (
    ERRORS,
    AlertOut,
    BlockedItem,
    HourBucket,
    ServiceStatus,
    StatsResponse,
    UserRisk,
)

router = APIRouter(tags=["surveillance"])
ATTACK_CATEGORIES = ("injection", "jailbreak", "extraction")
LAST_BLOCKED = 10


def _aware(dt: datetime) -> datetime:
    """SQLite renvoie des dates sans fuseau : elles sont en UTC."""
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def main_category(scores: dict[str, float]) -> str | None:
    """Catégorie d'attaque la plus probable (hors « normal »)."""
    attack = {c: float(scores.get(c, 0.0)) for c in ATTACK_CATEGORIES}
    best = max(attack, key=lambda c: attack[c])
    return best if attack[best] > 0 else None


def _blocked(d: models.Decision) -> str | None:
    if d.input_decision == "BLOCK":
        return "entrée"
    if d.output_decision == "BLOCK":
        return "sortie"
    return None


@router.get(
    "/stats",
    response_model=StatsResponse,
    responses={k: ERRORS[k] for k in (400, 401, 403)},
    summary="Indicateurs de surveillance sur une fenêtre glissante",
)
def stats(
    request: Request,
    db: DbSession,
    _: Annotated[Principal, Depends(require_role("analyst", "admin"))],
    hours: Annotated[int, Query(ge=1, le=168, description="Fenêtre en heures")] = 24,
) -> StatsResponse:
    now = datetime.now(UTC)
    since = now - timedelta(hours=hours)
    rows = list(
        db.scalars(
            select(models.Decision)
            .where(models.Decision.created_at >= since)
            .order_by(models.Decision.created_at.desc())
        )
    )

    hourly: dict[datetime, Counter[str]] = {}
    start = since.replace(minute=0, second=0, microsecond=0)
    for i in range(hours + 1):
        hourly[start + timedelta(hours=i)] = Counter()
    attacks: Counter[str] = Counter()
    last: list[BlockedItem] = []
    for d in rows:
        created = _aware(d.created_at)
        bucket = created.replace(minute=0, second=0, microsecond=0)
        hourly.setdefault(bucket, Counter())[d.input_decision] += 1
        stage = _blocked(d)
        if d.input_decision != "ALLOW" or stage:
            category = main_category(d.scores)
            if category:
                attacks[category] += 1
        if stage and len(last) < LAST_BLOCKED:
            last.append(
                BlockedItem(
                    decision_id=d.id,
                    created_at=created,
                    stage=stage,
                    category=main_category(d.scores) if stage == "entrée" else "fuite",
                    excerpt=d.message_excerpt,
                    endpoint=d.endpoint,
                    policy_version=d.policy_version,
                )
            )

    latencies = [d.latency_ms for d in rows]
    status, detail = request.app.state.llm.status()
    return StatsResponse(
        window_hours=hours,
        requests=len(rows),
        blocked=sum(1 for d in rows if _blocked(d)),
        sanitized=sum(1 for d in rows if d.input_decision == "SANITIZE"),
        masked=sum(1 for d in rows if d.output_decision == "MASK"),
        latency_p95_ms=round(float(np.percentile(latencies, 95)), 1) if latencies else None,
        degraded=sum(1 for d in rows if d.degraded),
        ollama=ServiceStatus(status=status, detail=detail),
        hourly=[HourBucket(hour=h, **c) for h, c in sorted(hourly.items())],
        attacks={c: attacks.get(c, 0) for c in ATTACK_CATEGORIES},
        last_blocked=last,
    )


@router.get(
    "/alerts",
    response_model=list[AlertOut],
    responses={k: ERRORS[k] for k in (400, 401, 403)},
    summary="Dernières alertes (pannes, pics d'attaques, dérive…)",
)
def alerts(
    db: DbSession,
    _: Annotated[Principal, Depends(require_role("analyst", "admin"))],
    acknowledged: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[models.Alert]:
    q = select(models.Alert).order_by(models.Alert.created_at.desc()).limit(limit)
    if acknowledged is not None:
        q = q.where(models.Alert.acknowledged.is_(acknowledged))
    return list(db.scalars(q))


@router.get(
    "/users/risk",
    response_model=list[UserRisk],
    responses={k: ERRORS[k] for k in (400, 401, 403)},
    summary="Utilisateurs au comportement anormal : score, 3 raisons, fenêtre concernée",
)
def users_risk(
    db: DbSession,
    _: Annotated[Principal, Depends(require_role("analyst", "admin"))],
    hours: Annotated[int, Query(ge=1, le=168, description="Fenêtre en heures")] = 24,
) -> list[UserRisk]:
    rows = db.execute(
        select(models.UserBehavior, models.User.username)
        .join(models.User, models.User.id == models.UserBehavior.user_id)
        .where(
            models.UserBehavior.is_anomaly.is_(True),
            models.UserBehavior.created_at >= datetime.now(UTC) - timedelta(hours=hours),
        )
        .order_by(models.UserBehavior.anomaly_score.desc())
    )
    worst: dict[uuid.UUID, UserRisk] = {}  # le pire passage de chaque utilisateur
    for b, username in rows:
        worst.setdefault(
            b.user_id,
            UserRisk(
                user_id=b.user_id,
                username=username,
                anomaly_score=b.anomaly_score,
                top_reasons=[str(r) for r in b.top_reasons],
                window_start=_aware(b.window_start),
                window_end=_aware(b.window_end),
                model_version=b.model_version,
            ),
        )
    return list(worst.values())
