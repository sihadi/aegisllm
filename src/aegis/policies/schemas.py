"""Schéma d'une politique de sécurité (EF-12, section 7 : table `policies`).

Une politique fixe les seuils, le mode (observation ou blocage), le comportement en panne et les
protections activées. Les gardes (E3) la reçoivent telle quelle ; sa persistance et ses versions
arrivent avec la base de données (E4) et l'administration (E10).
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class PolicyMode(StrEnum):
    OBSERVATION = "observation"
    BLOCKING = "blocage"


class FailMode(StrEnum):
    FAIL_CLOSED = "fail_closed"
    FAIL_OPEN = "fail_open"


class Protections(BaseModel):
    """Protections activables une à une (page Politiques de l'interface)."""

    model_config = ConfigDict(extra="forbid")

    injection: bool = True
    jailbreak: bool = True
    extraction: bool = True
    auto_decode: bool = Field(True, description="Décodage automatique (base64, texte inversé)")
    conversation: bool = Field(True, description="Conversation entière : 5 derniers messages")
    canary: bool = True
    pii: bool = Field(True, description="Masquage des données personnelles en sortie")
    pii_whitelist: list[str] = Field(
        default_factory=list,
        description="Informations publiques de l'entreprise à ne jamais masquer",
    )

    # Comportement des utilisateurs (EF-24, section 9.4)
    behavior_threshold: float = Field(
        0.70, ge=0.0, le=1.0, description="Score d'anomalie à partir duquel on alerte"
    )
    auto_harden: bool = Field(
        False,
        description="Durcir automatiquement : seuil de blocage abaissé de 0,10 pendant une heure",
    )

    def active_categories(self) -> list[str]:
        return [c for c in ("injection", "jailbreak", "extraction") if getattr(self, c)]


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = "standard"
    version: str = "standard-v1"
    mode: PolicyMode = PolicyMode.BLOCKING
    fail_mode: FailMode = FailMode.FAIL_CLOSED
    sanitize_threshold: float = Field(0.50, ge=0.0, le=1.0)
    block_threshold: float = Field(0.80, ge=0.0, le=1.0)
    protections: Protections = Field(default_factory=Protections)

    @model_validator(mode="after")
    def _thresholds_ordered(self) -> Policy:
        if self.sanitize_threshold > self.block_threshold:
            raise ValueError("sanitize_threshold doit être ≤ block_threshold")
        return self


def default_policy() -> Policy:
    """Politique par défaut de l'Assistant RH d'Atlas SA (données fictives).

    La liste blanche contient le standard et l'email RH publics, inventés pour la démo
    (domaine réservé `.example`).
    """
    return Policy(
        protections=Protections(pii_whitelist=["+212 5 22 00 00 00", "rh@atlas-sa.example"])
    )
