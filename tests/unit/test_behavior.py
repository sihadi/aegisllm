"""Modèle de comportement (EF-24) : variables, score, raisons, sessions simulées."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from aegis.models.train_behavior import can_promote, evaluate
from aegis.monitoring import simulation as sim
from aegis.monitoring.behavior import (
    FEATURES,
    BehaviorModel,
    Event,
    sliding_windows,
    window_features,
)

T0 = datetime(2026, 1, 5, 9, tzinfo=UTC)
PARAMS = {"n_estimators": 100, "contamination": 0.02}


def event(minute: float, decision: str = "ALLOW", risk: float = 0.05, **kw: object) -> Event:
    category = None if decision == "ALLOW" else "injection"
    values = {"category": category, "length": 50, "encoded": False, "language": "fr", **kw}
    return Event(T0 + timedelta(minutes=minute), decision, risk, **values)  # type: ignore[arg-type]


@pytest.fixture(scope="module")
def pool() -> sim.Pool:
    def item(kind: str, risk: float, decision: str, i: int) -> sim.Item:
        text = f"message {i} " * (1 + i % 5)
        return sim.Item(kind, text, {"injection": risk}, decision, [], "fr", 20.0)

    return {
        "normal": [item("normal", 0.02 + i / 500, "ALLOW", i) for i in range(30)],
        "attaque": [item("attaque", 0.9, "BLOCK", i) for i in range(30)],
        "encode": [item("encode", 0.95, "BLOCK", i) for i in range(10)],
    }


@pytest.fixture(scope="module")
def model(pool: sim.Pool) -> BehaviorModel:
    rng = np.random.default_rng(0)
    rows = [window_features(sim.to_events(sim.normal_session(pool, rng), T0)) for _ in range(200)]
    rows += [window_features(sim.to_events(sim.attacker_session(pool, rng), T0)) for _ in range(3)]
    return BehaviorModel.fit(rows, PARAMS, 42)


@pytest.mark.req("EF-24")
def test_window_features() -> None:
    f = window_features(
        [event(0), event(2, "BLOCK", 0.9, encoded=True), event(6, "SANITIZE", 0.6, language="en")]
    )
    assert set(f) == set(FEATURES)
    assert (f["n_messages"], f["n_categories"], f["n_languages"]) == (3, 1, 2)
    assert f["block_rate"] == f["sanitize_rate"] == f["encoded_share"] == pytest.approx(1 / 3)
    assert f["risk_max"] == 0.9 and f["median_interval_s"] == 180


@pytest.mark.req("EF-24")
def test_sliding_windows_cover_an_hour_and_skip_gaps() -> None:
    late = [event(60 * 24 * 5 + i) for i in range(4)]
    windows = sliding_windows([event(i) for i in range(5)] + late)
    assert windows and all(f["n_messages"] <= 5 for _, f in windows)
    assert {f["n_messages"] for _, f in windows} == {5.0, 4.0}
    assert sliding_windows([event(0), event(1)]) == []  # moins de 3 messages


@pytest.mark.req("EF-24")
def test_attackers_flagged_and_normal_users_not(model: BehaviorModel, pool: sim.Pool) -> None:
    m = evaluate(model, pool, seed=7, n_normal=200, n_attackers=60, threshold=0.70)
    assert m["attacker_recall"] >= 0.80 and m["normal_flagged_rate"] <= 0.05
    assert can_promote(m)
    assert not can_promote({**m, "normal_flagged_rate": 0.06})


@pytest.mark.req("EF-24")
def test_three_reasons_in_plain_words(model: BehaviorModel) -> None:
    row = {**model.median, "block_rate": 0.8}
    row["n_messages"] = model.median["n_messages"] * 8
    reasons = model.reasons(row)
    assert len(reasons) == 3
    assert any(r.startswith("taux de blocage plus élevé que la normale (80 %") for r in reasons)
    assert any("nombre de messages 8 fois plus élevé que la normale" in r for r in reasons)
    [score] = model.scores([row])
    assert 0.0 <= score <= 1.0


@pytest.mark.req("EF-24")
def test_live_schedule_keeps_each_profile_pace(pool: sim.Pool) -> None:
    """Le trafic live suit le rythme de l'historique : sinon chaque employé ressemble à un robot
    et l'Isolation Forest le signale (défaut trouvé en vérifiant E9 sur la stack)."""
    import importlib.util
    from itertools import pairwise
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "scripts" / "simulate_traffic.py"
    spec = importlib.util.spec_from_file_location("simulate_traffic", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    employees = [f"{sim.NORMAL_PREFIX}{i:03d}" for i in range(40)]
    attackers = [f"{sim.ATTACKER_PREFIX}{i:03d}" for i in range(4)]
    mix = mod.SCENARIOS["normal"].employee_mix
    plan = mod.schedule(pool, np.random.default_rng(1), 30, employees, attackers, mix)
    assert plan == sorted(plan, key=lambda e: e[0])
    assert all(0 <= at < 30 * 60 for at, _, _ in plan)

    def median_gap(names: list[str]) -> float:
        gaps = []
        for name in names:
            times = [at for at, who, _ in plan if who == name]
            gaps += [b - a for a, b in pairwise(times)]
        return float(np.median(gaps))

    assert median_gap(employees) > 60  # un employé écrit toutes les quelques minutes
    assert median_gap(attackers) < median_gap(employees)
    sent_by_employees = [i.kind for _, who, i in plan if who in employees]
    assert sent_by_employees.count("attaque") / len(sent_by_employees) < 0.1
