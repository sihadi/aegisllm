"""Simulateur de politique (EF-13) : même fonction de décision que la garde."""

from __future__ import annotations

import pytest

from aegis.guards.input_guard import InputGuard
from aegis.policies.schemas import PolicyMode, Protections, default_policy
from aegis.policies.simulator import not_replayable, replay


class FixedModel:
    version = "fixe"

    def __init__(self, score: float) -> None:
        self.score = score

    def predict_scores(self, texts: list[str]) -> list[dict[str, float]]:
        return [{"normal": 1 - self.score, "injection": self.score, "jailbreak": 0.0,
                 "extraction": 0.0} for _ in texts]  # fmt: skip


@pytest.mark.req("EF-13")
@pytest.mark.parametrize("score", [0.1, 0.45, 0.55, 0.7, 0.85, 0.95])
@pytest.mark.parametrize(
    "changes",
    [{}, {"block_threshold": 0.6}, {"sanitize_threshold": 0.3, "block_threshold": 0.5},
     {"mode": PolicyMode.OBSERVATION},
     {"protections": Protections(injection=False)}],
)  # fmt: skip
def test_replay_equals_the_guard(score: float, changes: dict) -> None:  # type: ignore[type-arg]
    from aegis.guards.classifier import LoadedModel

    policy = default_policy().model_copy(update=changes)
    guard = InputGuard(LoadedModel(FixedModel(score), "1"), policy)  # type: ignore[arg-type]
    result = guard.analyze("bonjour, une question sur mes congés")
    assert replay(result.scores, policy) is result.decision


@pytest.mark.req("EF-13")
def test_decode_and_conversation_changes_are_flagged() -> None:
    base = default_policy()
    other = base.model_copy(update={"protections": Protections(auto_decode=False)})
    assert not_replayable(base, other) == ["décodage automatique"]
    assert not_replayable(base, base) == []
