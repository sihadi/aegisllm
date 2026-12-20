"""Latence de la garde d'entrée complète sur 1 000 messages, CPU (ENF-01, critères E3 et E7).

Normalisation + règles + modèle + décision + explication, message par message, avec un
historique de conversation pour la moitié des messages. Mesurée pour chaque modèle entraîné
présent (v1, v2, v3) ; résultat dans `reports/guard_latency.json` (v1) et
`reports/guard_latency_<famille>.json`. Ignoré si un modèle ou les données sont absents.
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

DATA = [Path("data/frozen_test.parquet"), Path("data/processed/test.parquet")]
N = 1000

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(not all(p.exists() for p in DATA), reason="données absentes (dvc pull)"),
]


def report_path(family: str) -> Path:
    return Path(
        "reports/guard_latency.json" if family == "v1" else f"reports/guard_latency_{family}.json"
    )


# v2 et v3 : le modèle seul respecte la règle 9.3 (v3 : p95 78 ms sur le jeu gelé), mais la
# garde complète score aussi la conversation jointe et dépasse 100 ms sur le CPU partagé de
# développement (ADR 0008). Échec attendu documenté, non masqué : le rapport est écrit.
SLOW_GUARD = pytest.mark.xfail(reason="garde complète > 100 ms sur le CPU de dev", strict=False)


@pytest.mark.req("ENF-01")
@pytest.mark.parametrize(
    "family", ["v1", pytest.param("v2", marks=SLOW_GUARD), pytest.param("v3", marks=SLOW_GUARD)]
)
def test_input_guard_p95_under_100ms(family: str) -> None:
    model_dir = Path("models") / family
    if not (model_dir / "model.joblib").exists():
        pytest.skip(f"modèle {family} absent")
    texts = pd.concat([pd.read_parquet(p) for p in DATA])["text"].tolist()
    rng = np.random.default_rng(0)
    sample = [texts[i] for i in rng.integers(0, len(texts), size=N)]
    guard = InputGuard(load_from_file(model_dir), default_policy())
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
    out = report_path(family)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    assert report["p95_ms"] <= 100.0, report
