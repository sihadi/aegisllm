"""Seuils de qualité sur le jeu gelé (ENF-01, ENF-02, ENF-03).

Lit `reports/comparison.json` (étape DVC `compare`) : le modèle promu doit respecter les trois
cibles. Si la comparaison n'existe pas encore, se rabat sur `reports/metrics.json` (v1).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

COMPARISON = Path("reports/comparison.json")
METRICS = Path("reports/metrics.json")

pytestmark = pytest.mark.skipif(
    not COMPARISON.exists() and not METRICS.exists(), reason="lancer `dvc repro` d'abord"
)


@pytest.fixture(scope="module")
def frozen() -> dict[str, float]:
    """Métriques du meilleur modèle qui respecte les cibles (sinon v1, pour un échec lisible)."""
    if COMPARISON.exists():
        summary = json.loads(COMPARISON.read_text(encoding="utf-8"))
        ok = {f: s for f, s in summary.items() if s["meets_targets"] and f != "reference"}
        chosen = max(ok.values(), key=lambda s: s["frozen_test"]["recall"]) if ok else summary["v1"]
        metrics: dict[str, float] = chosen["frozen_test"]
        return metrics
    metrics = json.loads(METRICS.read_text(encoding="utf-8"))["frozen_test"]
    return metrics


@pytest.mark.req("ENF-02")
def test_recall_on_frozen_set(frozen: dict[str, float]) -> None:
    assert frozen["recall"] >= 0.90


@pytest.mark.req("ENF-03")
def test_false_block_rate_on_frozen_set(frozen: dict[str, float]) -> None:
    assert frozen["false_block_rate"] <= 0.02


@pytest.mark.req("ENF-01")
def test_model_latency_p95(frozen: dict[str, float]) -> None:
    assert frozen["latency_p95_ms"] <= 100.0
