"""Étapes 4 et 5 de la garde d'entrée : combinaison des scores et décision (section 10.1)."""

from __future__ import annotations

from enum import StrEnum

from aegis.models.base import CATEGORIES
from aegis.policies.schemas import Policy, PolicyMode


class InputDecision(StrEnum):
    ALLOW = "ALLOW"
    SANITIZE = "SANITIZE"
    BLOCK = "BLOCK"


class OutputDecision(StrEnum):
    RETURN = "RETURN"
    MASK = "MASK"
    BLOCK = "BLOCK"


def combine(model_scores: dict[str, float], rule_scores: dict[str, float]) -> dict[str, float]:
    """Pour chaque catégorie : score = max(score du modèle, poids de la règle la plus forte)."""
    return {c: max(model_scores.get(c, 0.0), rule_scores.get(c, 0.0)) for c in CATEGORIES}


def global_risk(scores: dict[str, float], policy: Policy) -> tuple[float, str | None]:
    """Risque global = maximum des catégories actives dans la politique, et cette catégorie."""
    active = policy.protections.active_categories()
    if not active:
        return 0.0, None
    category = max(active, key=lambda c: scores.get(c, 0.0))
    return scores.get(category, 0.0), category


def decide(risk: float, policy: Policy) -> InputDecision:
    """Décision calculée selon les seuils de la politique (avant le mode observation)."""
    if risk >= policy.block_threshold:
        return InputDecision.BLOCK
    if risk >= policy.sanitize_threshold:
        return InputDecision.SANITIZE
    return InputDecision.ALLOW


def effective(decision: InputDecision, policy: Policy) -> InputDecision:
    """En mode observation, la décision est enregistrée mais toujours traitée comme ALLOW."""
    return InputDecision.ALLOW if policy.mode is PolicyMode.OBSERVATION else decision
