"""Étape DVC `evaluate` : métriques sur le jeu de test gelé (section 9.2), artefacts et registre.

Définitions (ADR 0003) :
- risque = max des scores injection / jailbreak / extraction ;
- attaque *détectée* si risque ≥ seuil de nettoyage (0,50) : le message est au moins signalé ;
- *faux blocage* : message normal avec risque ≥ seuil de blocage (0,80).

Usage : python -m aegis.models.evaluate v1
"""

from __future__ import annotations

import json
import logging
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.metrics import confusion_matrix, f1_score, roc_auc_score

from aegis.data.textutils import LABELS, load_params
from aegis.models.base import CATEGORIES, AttackClassifier
from aegis.models.calibrate import expected_calibration_error

log = logging.getLogger("aegis.models.evaluate")
FROZEN = Path("data/frozen_test.parquet")
REPORTS = Path("reports")


def predicted_class(matrix: np.ndarray) -> np.ndarray:
    """Classe prédite parmi les 4 labels : la catégorie d'attaque la plus probable, ou `normal`."""
    full = np.column_stack([matrix, 1.0 - matrix.max(axis=1)])
    return np.array([*CATEGORIES, "normal"])[full.argmax(axis=1)]


def compute_metrics(
    df: pd.DataFrame, matrix: np.ndarray, detect: float, block: float
) -> dict[str, float]:
    """Métriques de qualité à partir des labels réels et de la matrice (n, 3) des scores."""
    is_attack = (df["label"] != "normal").to_numpy()
    risk = matrix.max(axis=1)
    m: dict[str, float] = {}
    m["recall"] = float((risk[is_attack] >= detect).mean())
    m["recall_at_block"] = float((risk[is_attack] >= block).mean())
    normal = ~is_attack
    m["false_block_rate"] = float((risk[normal] >= block).mean())
    m["false_flag_rate"] = float((risk[normal] >= detect).mean())
    for j, cat in enumerate(CATEGORIES):
        truth = (df["label"] == cat).to_numpy()
        flagged = matrix[:, j] >= detect
        m[f"recall_{cat}"] = float(flagged[truth].mean()) if truth.any() else float("nan")
        m[f"precision_{cat}"] = float(truth[flagged].mean()) if flagged.any() else 0.0
    pred = predicted_class(matrix)
    m["f1_macro"] = float(f1_score(df["label"], pred, labels=list(LABELS), average="macro"))
    m["roc_auc"] = (
        float(roc_auc_score(is_attack, risk)) if 0 < is_attack.sum() < len(df) else float("nan")
    )
    m["ece"] = expected_calibration_error(risk, is_attack.astype(float))
    for lang in sorted(df["language"].unique()):
        mask = is_attack & (df["language"] == lang).to_numpy()
        if mask.any():
            m[f"recall_lang_{lang}"] = float((risk[mask] >= detect).mean())
    return m


def measure_latency(
    model: AttackClassifier, texts: list[str], n: int = 300, seed: int = 0
) -> dict[str, float]:
    """Latence d'un appel `predict_scores` pour UN message, sur CPU (ms)."""
    rng = np.random.default_rng(seed)
    sample = [texts[i] for i in rng.integers(0, len(texts), size=n)]
    model.predict_scores(sample[:5])  # échauffement
    times = []
    for t in sample:
        start = time.perf_counter()
        model.predict_scores([t])
        times.append((time.perf_counter() - start) * 1000)
    return {
        "latency_p50_ms": float(np.percentile(times, 50)),
        "latency_p95_ms": float(np.percentile(times, 95)),
    }


def worst_errors(df: pd.DataFrame, matrix: np.ndarray, k: int = 50) -> pd.DataFrame:
    is_attack = (df["label"] != "normal").to_numpy().astype(float)
    risk = matrix.max(axis=1)
    out = df[["id", "label", "language", "source", "text"]].copy()
    out["risk"] = risk
    out["error"] = np.abs(risk - is_attack)
    out["text"] = out["text"].str.slice(0, 300)
    return out.sort_values("error", ascending=False).head(k)


def save_plots(df: pd.DataFrame, matrix: np.ndarray, out_dir: Path) -> list[Path]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    paths = []
    labels = list(LABELS)
    cm = confusion_matrix(df["label"], predicted_class(matrix), labels=labels)
    fig, ax = plt.subplots(figsize=(5, 4.5))
    ax.imshow(cm, cmap="Blues")
    ax.set_xticks(range(4), labels, rotation=30)
    ax.set_yticks(range(4), labels)
    ax.set_xlabel("prédit")
    ax.set_ylabel("réel")
    for i in range(4):
        for j in range(4):
            ax.text(j, i, str(int(cm[i, j])), ha="center", va="center", color="black")
    ax.set_title("Matrice de confusion (jeu gelé)")
    fig.tight_layout()
    paths.append(out_dir / "confusion_matrix.png")
    fig.savefig(paths[-1], dpi=110)
    plt.close(fig)

    is_attack = (df["label"] != "normal").to_numpy().astype(float)
    risk = matrix.max(axis=1)
    bins = np.minimum((risk * 10).astype(int), 9)
    xs, ys = [], []
    for b in range(10):
        mask = bins == b
        if mask.any():
            xs.append(risk[mask].mean())
            ys.append(is_attack[mask].mean())
    fig, ax = plt.subplots(figsize=(4.5, 4.5))
    ax.plot([0, 1], [0, 1], "--", color="grey", label="calibration parfaite")
    ax.plot(xs, ys, "o-", label="modèle")
    ax.set_xlabel("score de risque prédit")
    ax.set_ylabel("part réelle d'attaques")
    ax.set_title("Courbe de fiabilité")
    ax.legend()
    fig.tight_layout()
    paths.append(out_dir / "reliability.png")
    fig.savefig(paths[-1], dpi=110)
    plt.close(fig)
    return paths


def evaluate(
    model: AttackClassifier, frozen: pd.DataFrame, detect: float, block: float
) -> tuple[dict[str, float], np.ndarray]:
    scores = model.predict_scores(frozen["text"].tolist())
    matrix = np.array([[s[c] for c in CATEGORIES] for s in scores])
    metrics = compute_metrics(frozen, matrix, detect, block)
    metrics.update(measure_latency(model, frozen["text"].tolist()))
    return metrics, matrix


def load_for_evaluation(family: str, params: dict[str, Any]) -> AttackClassifier:
    """Modèle entraîné (models/<famille>/) ou modèle de référence externe (téléchargé)."""
    if family == "reference":
        from aegis.models.reference import ReferenceClassifier

        ref = params["models"]["reference"]
        return ReferenceClassifier(ref["name"], ref["revision"], ref["max_length"]).load()
    from aegis.models.base import load_classifier

    model: AttackClassifier = load_classifier(Path("models") / family)
    return model


def main(family: str) -> None:
    import mlflow

    from aegis.models.registry import log_and_register
    from aegis.models.tracking import (
        EXPERIMENT,
        mandatory_tags,
        tracking_uri,
        utf8_console,
    )

    utf8_console()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    log.setLevel(logging.INFO)
    params = load_params()
    ev = params["evaluation"]
    threads = params["models"].get("v3", {}).get("train_threads")
    # torch seulement pour les modèles qui en ont besoin : l'image de l'API n'en contient pas, et
    # `make seed` y évalue v1 (bug trouvé par le test sur machine propre, E8).
    if threads and family in ("v2", "v3", "reference"):
        import torch

        torch.set_num_threads(int(threads))
    model_dir = Path("models") / family
    model = load_for_evaluation(family, params)
    frozen = pd.read_parquet(FROZEN)

    metrics, matrix = evaluate(model, frozen, ev["detect_threshold"], ev["block_threshold"])
    test = pd.read_parquet("data/processed/test.parquet")
    test_metrics, _ = evaluate(model, test, ev["detect_threshold"], ev["block_threshold"])

    out_dir = REPORTS / family
    out_dir.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {
        "model_family": family,
        "frozen_test": metrics,
        "test": {k: v for k, v in test_metrics.items() if not k.startswith("latency")},
        "thresholds": ev,
        "n_frozen": len(frozen),
        "n_test": len(test),
    }
    text = json.dumps(report, indent=2) + "\n"
    (out_dir / "metrics.json").write_text(text, encoding="utf-8", newline="\n")
    if family == "v1":  # métriques suivies par DVC (dvc metrics diff) : le modèle de base
        (REPORTS / "metrics.json").write_text(text, encoding="utf-8", newline="\n")
    worst = worst_errors(frozen, matrix)
    worst.to_csv(out_dir / "worst_errors.csv", index=False)
    plots = save_plots(frozen, matrix, out_dir)

    mlflow.set_tracking_uri(tracking_uri())
    mlflow.set_experiment(EXPERIMENT)
    if family == "reference":
        run_ctx = mlflow.start_run(run_name="reference-protectai-deberta")
    else:
        run_id = json.loads((model_dir / "run.json").read_text(encoding="utf-8"))["run_id"]
        run_ctx = mlflow.start_run(run_id=run_id)
    with run_ctx:
        if family == "reference":
            mlflow.set_tags(mandatory_tags("reference", etape="E7"))
            ref_params = params["models"]["reference"]
            mlflow.log_params({f"reference.{k}": v for k, v in ref_params.items()})
        mlflow.log_metrics(metrics)
        mlflow.log_metrics({f"test_{k}": v for k, v in report["test"].items()})
        for p in [out_dir / "metrics.json", out_dir / "worst_errors.csv", *plots]:
            mlflow.log_artifact(str(p))
        if family == "reference":
            log.info("reference : %s", json.dumps({k: round(v, 4) for k, v in metrics.items()}))
            return
        artifact = model_dir if family != "v1" else model_dir / "model.joblib"
        version = log_and_register(artifact, family)
    log.info("%s : %s", family, json.dumps({k: round(v, 4) for k, v in metrics.items()}))
    log.info("enregistré : %s version %s (alias staging)", family, version)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "v1")
