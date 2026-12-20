"""Seuils de qualité du modèle de production sur le jeu gelé (ENF-01, ENF-02, ENF-03).

Lit `reports/metrics.json`, produit par `dvc repro` (étape evaluate). Ignoré s'il est absent.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

METRICS = Path("reports/metrics.json")

pytestmark = pytest.mark.skipif(not METRICS.exists(), reason="lancer `dvc repro` d'abord")


@pytest.fixture(scope="module")
def frozen() -> dict[str, float]:
    report = json.loads(METRICS.read_text(encoding="utf-8"))
    metrics: dict[str, float] = report["frozen_test"]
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
