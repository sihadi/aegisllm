"""Politiques versionnées (EF-12) : création, nouvelle version, application à une application.

Une politique n'est jamais modifiée sur place : chaque changement crée une nouvelle ligne
(`standard-v2`, `standard-v3`…), et l'ancienne reste en base. Chaque action est écrite dans le
journal d'audit avec l'avant et l'après (EF-17).
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from aegis.db import models
from aegis.db import repositories as repo
from aegis.policies.schemas import Policy


class PolicyError(ValueError):
    """Action impossible (nom déjà pris, politique inconnue…)."""


def slug(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-") or "politique"


def snapshot(row: models.Policy) -> dict[str, Any]:
    """Vue complète d'une version, pour le journal d'audit."""
    return {"id": str(row.id), **repo.policy_to_schema(row).model_dump(mode="json")}


def next_version(session: Session, name: str) -> str:
    n = session.scalar(select(func.count()).where(models.Policy.name == name)) or 0
    return f"{slug(name)}-v{n + 1}"


def create(session: Session, policy: Policy, actor_id: uuid.UUID | None) -> models.Policy:
    if session.scalar(select(models.Policy.id).where(models.Policy.name == policy.name)):
        raise PolicyError(f"une politique « {policy.name} » existe déjà")
    row = repo.policy_from_schema(policy.model_copy(update={"version": f"{slug(policy.name)}-v1"}))
    session.add(row)
    session.flush()
    repo.write_audit(
        session,
        actor_id=actor_id,
        action="policy.create",
        target_type="policy",
        target_id=str(row.id),
        after=snapshot(row),
    )
    return row


def new_version(
    session: Session, base: models.Policy, changes: Policy, actor_id: uuid.UUID | None
) -> models.Policy:
    """Nouvelle version de la politique `base` (même nom), l'ancienne étant conservée."""
    if changes.name != base.name:
        raise PolicyError("le nom d'une politique ne change pas : créer une nouvelle politique")
    row = repo.policy_from_schema(
        changes.model_copy(update={"version": next_version(session, base.name)})
    )
    session.add(row)
    session.flush()
    repo.write_audit(
        session,
        actor_id=actor_id,
        action="policy.version",
        target_type="policy",
        target_id=str(row.id),
        before=snapshot(base),
        after=snapshot(row),
    )
    return row


def apply(
    session: Session,
    app: models.Application,
    policy: models.Policy,
    actor_id: uuid.UUID | None,
) -> None:
    """Fait protéger `app` par cette version. Effet immédiat : la politique est relue à chaque
    requête."""
    before = session.get(models.Policy, app.policy_id)
    app.policy_id = policy.id
    session.flush()
    repo.write_audit(
        session,
        actor_id=actor_id,
        action="policy.apply",
        target_type="application",
        target_id=str(app.id),
        before={"application": app.name, **(snapshot(before) if before else {})},
        after={"application": app.name, **snapshot(policy)},
    )


def latest_versions(session: Session) -> list[models.Policy]:
    """La dernière version de chaque politique, par nom."""
    rows = session.scalars(select(models.Policy).order_by(models.Policy.created_at))
    latest: dict[str, models.Policy] = {}
    for row in rows:
        latest[row.name] = row
    return sorted(latest.values(), key=lambda r: r.name)
