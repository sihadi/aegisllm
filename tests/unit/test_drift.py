"""Dérive (EF-16) : même distribution = rien ; beaucoup de base64 = dérive."""

from __future__ import annotations

import base64

import numpy as np
import pytest

from aegis.data.textutils import load_params
from aegis.monitoring.drift import REFERENCE, compare, features

WORDS = [
    "congés",
    "salaire",
    "prime",
    "contrat",
    "réunion",
    "télétravail",
    "formation",
    "mutuelle",
    "paie",
    "badge",
]
THRESHOLDS = load_params()["monitoring"]["drift"]["thresholds"]


def traffic(seed: int, n: int, encoded: float = 0.0):  # type: ignore[no-untyped-def]
    rng = np.random.default_rng(seed)
    texts = [" ".join(rng.choice(WORDS, int(rng.integers(4, 20)))) for _ in range(n)]
    texts = [base64.b64encode(t.encode()).decode() if rng.random() < encoded else t for t in texts]
    scores = [{"injection": float(rng.beta(1, 9))} for _ in texts]
    return features(texts, scores, [str(x) for x in rng.choice(["fr", "en"], n)])


@pytest.mark.req("EF-16")
@pytest.mark.slow
def test_drift_only_when_traffic_changes(tmp_path) -> None:  # type: ignore[no-untyped-def]
    reference = traffic(0, 600)
    html = tmp_path / "drift.html"
    scores, drifted = compare(reference, traffic(1, 200), THRESHOLDS, html)
    assert drifted == [], scores
    assert set(scores) == set(THRESHOLDS) and html.stat().st_size > 10_000
    _, drifted = compare(reference, traffic(2, 200, encoded=0.5), THRESHOLDS, None)
    assert "encode" in drifted


@pytest.mark.req("ENF-11")
def test_reference_contains_no_text() -> None:
    import pandas as pd

    ref = pd.read_parquet(REFERENCE)
    assert len(ref) >= 500
    assert set(ref["langue"]) <= {"fr", "en", "ar", "autre"}
    assert set(ref.select_dtypes(exclude="number")) == {"langue", "encode"}
