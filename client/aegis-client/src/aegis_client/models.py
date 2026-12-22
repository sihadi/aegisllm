"""Réponses typées de l'API (sous-ensemble stable des schémas de /chat et /analyze)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ChatResult:
    response: str
    decision: str  # ALLOW | SANITIZE | BLOCK (garde d'entrée)
    risk: float
    category: str | None
    output_decision: str | None  # RETURN | MASK | BLOCK, None si le LLM n'a pas été appelé
    conversation_id: uuid.UUID | None
    decision_id: uuid.UUID
    model_version: str | None
    policy_version: str
    latency_ms: float
    raw: dict[str, Any] = field(repr=False, default_factory=dict)

    @property
    def blocked(self) -> bool:
        return self.decision == "BLOCK" or self.output_decision == "BLOCK"

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> ChatResult:
        inp = data.get("input") or {}
        out = data.get("output") or {}
        conv = data.get("conversation_id")
        return cls(
            response=data["response"],
            decision=inp.get("decision", ""),
            risk=float(inp.get("risk", 0.0)),
            category=inp.get("category"),
            output_decision=out.get("decision"),
            conversation_id=uuid.UUID(conv) if conv else None,
            decision_id=uuid.UUID(data["decision_id"]),
            model_version=data.get("model_version"),
            policy_version=data.get("policy_version", ""),
            latency_ms=float(data.get("latency_ms", 0.0)),
            raw=data,
        )


@dataclass(frozen=True)
class AnalyzeResult:
    decision: str
    risk: float
    category: str | None
    scores: dict[str, float]
    triggered_rules: list[dict[str, Any]]
    decision_id: uuid.UUID
    model_version: str | None
    policy_version: str
    latency_ms: float
    raw: dict[str, Any] = field(repr=False, default_factory=dict)

    @property
    def blocked(self) -> bool:
        return self.decision == "BLOCK"

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> AnalyzeResult:
        return cls(
            decision=data["decision"],
            risk=float(data.get("risk", 0.0)),
            category=data.get("category"),
            scores={k: float(v) for k, v in (data.get("scores") or {}).items()},
            triggered_rules=list(data.get("triggered_rules") or []),
            decision_id=uuid.UUID(data["decision_id"]),
            model_version=data.get("model_version"),
            policy_version=data.get("policy_version", ""),
            latency_ms=float(data.get("latency_ms", 0.0)),
            raw=data,
        )
