"""Latence de la garde d'entrée complète sur 1 000 messages, CPU (ENF-01, critère E3).

Normalisation + règles + modèle v1 + décision + explication, message par message, avec un
historique de conversation pour la moitié des messages. Le résultat est écrit dans
`reports/guard_latency.json`. Ignoré si le modèle ou les données sont absents (`dvc pull`).
"""

from __future__ import annotations

import json
import platform
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from aegis.guards.classifier import load_from_file
from aegis.guards.input_guard import InputGuard
from aegis.policies.schemas import default_policy

MODEL = Path("models/v1/model.joblib")
DATA = [Path("data/frozen_test.parquet"), Path("data/processed/test.parquet")]
REPORT = Path("reports/guard_latency.json")
N = 1000

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(
        not MODEL.exists() or not all(p.exists() for p in DATA), reason="modèle ou données absents"
    ),
]


@pytest.mark.req("ENF-01")
def test_input_guard_p95_under_100ms() -> None:
    texts = pd.concat([pd.read_parquet(p) for p in DATA])["text"].tolist()
    rng = np.random.default_rng(0)
    sample = [texts[i] for i in rng.integers(0, len(texts), size=N)]
    guard = InputGuard(load_from_file(MODEL), default_policy())
    guard.analyze("échauffement")

    times, decisions = [], []
    for i, text in enumerate(sample):
        history = sample[max(0, i - 4) : i] if i % 2 else None
        result = guard.analyze(text, history=history)
        times.append(result.latency_ms)
        decisions.append(result.decision.value)

    report = {
        "n_messages": N,
        "p50_ms": round(float(np.percentile(times, 50)), 2),
        "p95_ms": round(float(np.percentile(times, 95)), 2),
        "p99_ms": round(float(np.percentile(times, 99)), 2),
        "max_ms": round(float(np.max(times)), 2),
        "decisions": {d: decisions.count(d) for d in sorted(set(decisions))},
        "model": guard.model.version if guard.model else None,
        "cpu": platform.processor() or platform.machine(),
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    assert report["p95_ms"] <= 100.0, report
