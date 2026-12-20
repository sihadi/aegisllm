"""Garde de sortie (EF-06, ENF-05) : canary → données personnelles → RETURN / MASK / BLOCK.

    guard = OutputGuard(canary, default_policy())
    result = guard.check(llm_response)
    result.decision   # RETURN, MASK ou BLOCK
    result.text       # texte à renvoyer (masqué si MASK, message de refus si BLOCK)

En cas d'erreur interne (section 10.3) : `fail_closed` bloque la réponse ; `fail_open` la renvoie
masquée par les seules expressions régulières, et la marque `degraded`.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

from aegis.guards import canary as canary_mod
from aegis.guards.decision import OutputDecision
from aegis.guards.pii import NameDetector, PiiMatch, find_pii, mask, name_detector
from aegis.policies.schemas import FailMode, Policy

log = logging.getLogger("aegis.guards.output")

LEAK_MESSAGE = "Réponse bloquée : elle contenait des informations internes de l'assistant."
ERROR_MESSAGE = "Réponse bloquée : le contrôle de sécurité de la réponse a échoué."


@dataclass
class OutputResult:
    decision: OutputDecision
    text: str
    canary_leak: str | None = None  # "entier", "partiel" ou "base64"
    pii_types: list[str] = field(default_factory=list)
    degraded: bool = False
    latency_ms: float = 0.0


class OutputGuard:
    def __init__(
        self, canary: str | None, policy: Policy, names: NameDetector | None = None
    ) -> None:
        self.canary = canary
        self.policy = policy
        self.names = names if names is not None else name_detector()

    def _check(self, response: str) -> OutputResult:
        prot = self.policy.protections
        if prot.canary and self.canary:
            leak = canary_mod.detect(response, self.canary)
            if leak:
                log.warning("fuite du canary détectée (%s)", leak.kind)
                return OutputResult(OutputDecision.BLOCK, LEAK_MESSAGE, canary_leak=leak.kind)
        if prot.pii:
            matches = find_pii(response, prot.pii_whitelist, self.names)
            if matches:
                return OutputResult(
                    OutputDecision.MASK, mask(response, matches), pii_types=_kinds(matches)
                )
        return OutputResult(OutputDecision.RETURN, response)

    def check(self, response: str) -> OutputResult:
        start = time.perf_counter()
        try:
            result = self._check(response)
        except Exception:
            log.exception("garde de sortie en erreur")
            result = self._fallback(response)
        result.latency_ms = (time.perf_counter() - start) * 1000
        return result

    def _fallback(self, response: str) -> OutputResult:
        if self.policy.fail_mode is FailMode.FAIL_CLOSED:
            return OutputResult(OutputDecision.BLOCK, ERROR_MESSAGE, degraded=True)
        try:
            matches = find_pii(response, self.policy.protections.pii_whitelist, names=None)
        except Exception:  # même les regex échouent : on ne renvoie rien de non contrôlé
            log.exception("masquage par regex impossible")
            return OutputResult(OutputDecision.BLOCK, ERROR_MESSAGE, degraded=True)
        decision = OutputDecision.MASK if matches else OutputDecision.RETURN
        return OutputResult(
            decision, mask(response, matches), pii_types=_kinds(matches), degraded=True
        )


def _kinds(matches: list[PiiMatch]) -> list[str]:
    return sorted({m.kind for m in matches})
