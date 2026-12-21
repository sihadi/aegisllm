"""Entraînement du modèle de comportement (EF-24, section 9.4), suivi dans MLflow.

Entraînement : fenêtres d'une heure des 14 derniers jours (`data/behavior/windows.parquet`, écrit
par l'étape export_behavior), sans étiquette.
Évaluation : profils simulés neufs (normaux et attaquants), jamais vus à l'entraînement.
Promotion : rappel des attaquants ≥ 80 % et utilisateurs normaux signalés ≤ 5 %.

Usage : python -m aegis.monitoring.behavior export && python -m aegis.models.train_behavior
        (ou dvc repro train_behavior)
"""

from __future__ import annotations

import contextlib
import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import joblib
import numpy as np

from aegis.data.textutils import load_params
from aegis.monitoring.behavior import (
    EXPERIMENT,
    FEATURES,
    REGISTERED_MODEL,
    WINDOWS_FILE,
    BehaviorModel,
    window_features,
)
from aegis.monitoring.logging import get_logger
from aegis.monitoring.simulation import (
    Pool,
    attacker_session,
    load_pool,
    normal_session,
    to_events,
)

log = get_logger("aegis.models.train_behavior")

MIN_RECALL, MAX_FLAGGED_NORMAL = 0.80, 0.05
MIN_WINDOWS = 50
REPORT = Path("reports/behavior.json")


def training_rows(path: Path = WINDOWS_FILE) -> list[dict[str, float]]:
    import pandas as pd

    if not path.exists():
        raise SystemExit(f"{path} absent : lancer python -m aegis.monitoring.behavior export")
    rows: list[dict[str, float]] = pd.read_parquet(path)[list(FEATURES)].to_dict("records")
    return rows


def evaluate(
    model: BehaviorModel, pool: Pool, seed: int, n_normal: int, n_attackers: int, threshold: float
) -> dict[str, float]:
    """Un utilisateur simulé = une heure d'activité, comme le voit le worker."""
    rng = np.random.default_rng(seed)
    start = datetime(2026, 1, 5, 9, tzinfo=UTC)
    sessions = [normal_session(pool, rng) for _ in range(n_normal)]
    sessions += [attacker_session(pool, rng) for _ in range(n_attackers)]
    scores = np.array(model.scores([window_features(to_events(s, start)) for s in sessions]))
    attacker = np.arange(len(sessions)) >= n_normal
    top = np.argsort(-scores)[:10]
    return {
        "attacker_recall": float((scores[attacker] >= threshold).mean()),
        "normal_flagged_rate": float((scores[~attacker] >= threshold).mean()),
        "precision_top10": float(attacker[top].mean()),
    }


def can_promote(m: dict[str, float]) -> bool:
    return m["attacker_recall"] >= MIN_RECALL and m["normal_flagged_rate"] <= MAX_FLAGGED_NORMAL


def register(model: BehaviorModel, params: dict[str, Any], m: dict[str, float], n: int) -> str:
    import mlflow
    from mlflow import MlflowClient
    from mlflow.exceptions import MlflowException

    from aegis.models.tracking import mandatory_tags, tracking_uri, utf8_console

    utf8_console()
    mlflow.set_tracking_uri(tracking_uri())
    mlflow.set_experiment(EXPERIMENT)
    client = MlflowClient()
    with mlflow.start_run(run_name="isolation-forest") as run:
        mlflow.set_tags(mandatory_tags("isolation_forest", "E9"))
        mlflow.log_params({**params, "train_windows": n})
        mlflow.log_metrics(m)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "behavior.joblib"
            joblib.dump(model, path)
            mlflow.log_artifact(str(path))
        uri = mlflow.get_artifact_uri("behavior.joblib")
    with contextlib.suppress(MlflowException):  # existe déjà
        client.create_registered_model(REGISTERED_MODEL)
    version = str(client.create_model_version(REGISTERED_MODEL, uri, run.info.run_id).version)
    client.set_registered_model_alias(REGISTERED_MODEL, "staging", version)
    if can_promote(m):
        client.set_registered_model_alias(REGISTERED_MODEL, "production", version)
    return version


def main() -> None:
    params = load_params()
    p = params["models"]["behavior"]
    rows = training_rows()
    if len(rows) < MIN_WINDOWS:
        raise SystemExit(
            f"{len(rows)} fenêtres seulement (minimum {MIN_WINDOWS}) : "
            "lancer scripts/simulate_traffic.py history"
        )
    model = BehaviorModel.fit(rows, p, params["seed"])
    # Graine différente de celle de l'historique : profils d'évaluation jamais vus.
    m = evaluate(model, load_pool(), params["seed"] + 1000, 300, 100, p["threshold"])
    version = register(model, p, m, len(rows))
    report = {**m, "train_windows": len(rows), "version": version, "promoted": can_promote(m)}
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"{len(rows)} fenêtres ; v{version} ; promu={can_promote(m)} ; {m}")


if __name__ == "__main__":
    main()
