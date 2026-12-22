"""Simulateur de politique (EF-13) : rejoue les décisions des 7 derniers jours avec une autre
politique et chiffre l'écart.

Les scores enregistrés dans `decisions` sont ceux de la garde (modèle et règles combinés) : on
leur applique la même fonction de décision que la garde (`global_risk` puis `decide`). Le
résultat est donc exactement celui qu'aurait donné la politique simulée, pour tout ce qui dépend
des seuils, des catégories actives et du mode. Le décodage automatique et la conversation
changent les scores eux-mêmes : on ne peut pas les rejouer sans les messages complets, que l'on
ne garde pas (ENF-11) ; le résultat le signale.

Vérité terrain : les étiquettes posées dans la file de revue (EF-10). Une décision sans
étiquette compte dans les totaux, pas dans les attaques bloquées ni les faux blocages.
"""

from __future__ import annotations

import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from aegis.db import models
from aegis.guards.decision import InputDecision, decide, effective, global_risk
from aegis.policies.schemas import Policy

DAYS = 7


@dataclass
class Side:
    decisions: Counter[str] = field(default_factory=Counter)  # décisions appliquées
    blocked_attacks: int = 0
    false_blocks: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "ALLOW": self.decisions["ALLOW"],
            "SANITIZE": self.decisions["SANITIZE"],
            "BLOCK": self.decisions["BLOCK"],
            "blocked_attacks": self.blocked_attacks,
            "false_blocks": self.false_blocks,
        }


@dataclass
class Simulation:
    days: int
    total: int
    labeled_attacks: int
    labeled_legit: int
    changed: int
    current: Side
    simulated: Side
    not_replayable: list[str]

    def as_dict(self) -> dict[str, Any]:
        return {
            "days": self.days,
            "total": self.total,
            "labeled_attacks": self.labeled_attacks,
            "labeled_legit": self.labeled_legit,
            "changed": self.changed,
            "current": self.current.as_dict(),
            "simulated": self.simulated.as_dict(),
            "delta_blocked_attacks": self.simulated.blocked_attacks - self.current.blocked_attacks,
            "delta_false_blocks": self.simulated.false_blocks - self.current.false_blocks,
            "not_replayable": self.not_replayable,
        }


def replay(scores: dict[str, float], policy: Policy) -> InputDecision:
    """Décision appliquée par `policy` pour ces scores (mode observation compris)."""
    risk, _ = global_risk(scores, policy)
    return effective(decide(risk, policy), policy)


def labels(session: Session, ids: list[uuid.UUID]) -> dict[uuid.UUID, bool]:
    """decision_id → True si l'analyste a dit « attaque », False si « légitime »."""
    if not ids:
        return {}
    rows = session.execute(
        select(models.ReviewItem.decision_id, models.ReviewItem.label).where(
            models.ReviewItem.status == "done",
            models.ReviewItem.label.is_not(None),
            models.ReviewItem.decision_id.in_(ids),
        )
    )
    return {d: label != "normal" for d, label in rows}


def not_replayable(current: Policy, candidate: Policy) -> list[str]:
    out = []
    for name, label in (("auto_decode", "décodage automatique"), ("conversation", "conversation")):
        if getattr(current.protections, name) != getattr(candidate.protections, name):
            out.append(label)
    return out


def simulate(
    session: Session,
    application_id: uuid.UUID,
    current: Policy,
    candidate: Policy,
    now: datetime | None = None,
    days: int = DAYS,
) -> Simulation:
    since = (now or datetime.now(UTC)) - timedelta(days=days)
    rows = list(
        session.execute(
            select(models.Decision.id, models.Decision.scores).where(
                models.Decision.application_id == application_id,
                models.Decision.created_at >= since,
            )
        )
    )
    truth = labels(session, [r[0] for r in rows])
    cur, sim = Side(), Side()
    changed = 0
    for decision_id, scores in rows:
        a, b = replay(scores, current), replay(scores, candidate)
        changed += a is not b
        for side, d in ((cur, a), (sim, b)):
            side.decisions[d.value] += 1
            if d is InputDecision.BLOCK and decision_id in truth:
                if truth[decision_id]:
                    side.blocked_attacks += 1
                else:
                    side.false_blocks += 1
    return Simulation(
        days=days,
        total=len(rows),
        labeled_attacks=sum(truth.values()),
        labeled_legit=sum(not v for v in truth.values()),
        changed=changed,
        current=cur,
        simulated=sim,
        not_replayable=not_replayable(current, candidate),
    )
