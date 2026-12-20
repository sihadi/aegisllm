"""Étape DVC `train` (v1) : TF-IDF (mots 1-2, caractères 3-5) + régression logistique
un-contre-tous.

Le modèle est entraîné sur train, calibré (isotonique) sur val, puis enregistré dans models/v1/.
Un run MLflow est ouvert ici (paramètres, tags) ; `evaluate.py` le complète avec les métriques.

Usage : python -m aegis.models.train_v1
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from scipy import sparse
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression

from aegis.data.textutils import load_params
from aegis.models.base import CATEGORIES, scores_to_dicts, targets
from aegis.models.calibrate import IsotonicCalibrator

log = logging.getLogger("aegis.models.train_v1")
OUT_DIR = Path("models/v1")
PROCESSED = Path("data/processed")


@dataclass
class TfidfV1Classifier:
    """Classifieur v1 : deux vectoriseurs TF-IDF, une régression logistique par catégorie."""

    params: dict[str, Any]
    version: str = "v1"
    word: TfidfVectorizer = field(init=False)
    char: TfidfVectorizer = field(init=False)
    heads: list[LogisticRegression] = field(default_factory=list)
    calibrator: IsotonicCalibrator | None = None

    def __post_init__(self) -> None:
        p = self.params
        self.word = TfidfVectorizer(
            analyzer="word",
            ngram_range=tuple(p["word_ngram"]),
            min_df=p["min_df"],
            max_features=p["max_features_word"],
            sublinear_tf=True,
            lowercase=True,
        )
        self.char = TfidfVectorizer(
            analyzer="char_wb",
            ngram_range=tuple(p["char_ngram"]),
            min_df=p["min_df"],
            max_features=p["max_features_char"],
            sublinear_tf=True,
            lowercase=True,
        )

    def _features(self, texts: list[str], fit: bool = False) -> sparse.csr_matrix:
        if fit:
            return sparse.hstack(
                [self.word.fit_transform(texts), self.char.fit_transform(texts)]
            ).tocsr()
        return sparse.hstack([self.word.transform(texts), self.char.transform(texts)]).tocsr()

    def fit(self, texts: list[str], y: np.ndarray, seed: int) -> TfidfV1Classifier:
        x = self._features(texts, fit=True)
        self.heads = []
        for j in range(len(CATEGORIES)):
            clf = LogisticRegression(
                C=self.params["C"], class_weight="balanced", max_iter=2000, random_state=seed
            )
            clf.fit(x, y[:, j])
            self.heads.append(clf)
        return self

    def raw_scores(self, texts: list[str]) -> np.ndarray:
        x = self._features(texts)
        return np.stack([h.predict_proba(x)[:, 1] for h in self.heads], axis=1)

    def calibrate(self, texts: list[str], y: np.ndarray) -> TfidfV1Classifier:
        self.calibrator = IsotonicCalibrator().fit(self.raw_scores(texts), y)
        return self

    def predict_matrix(self, texts: list[str]) -> np.ndarray:
        raw = self.raw_scores(texts)
        return self.calibrator.transform(raw) if self.calibrator else raw

    def predict_scores(self, texts: list[str]) -> list[dict[str, float]]:
        return scores_to_dicts(self.predict_matrix(texts))


def main() -> None:
    import mlflow

    from aegis.models.tracking import EXPERIMENT, mandatory_tags, tracking_uri, utf8_console

    utf8_console()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    log.setLevel(logging.INFO)
    params = load_params()
    seed = int(params["seed"])
    mparams = params["models"]["v1"]
    train = pd.read_parquet(PROCESSED / "train.parquet")
    val = pd.read_parquet(PROCESSED / "val.parquet")

    mlflow.set_tracking_uri(tracking_uri())
    mlflow.set_experiment(EXPERIMENT)
    with mlflow.start_run(run_name="v1-tfidf-logreg") as run:
        mlflow.set_tags(mandatory_tags("v1", etape="E2"))
        mlflow.log_params({f"v1.{k}": v for k, v in mparams.items()})
        mlflow.log_params({"seed": seed, "n_train": len(train), "n_val": len(val)})

        model = TfidfV1Classifier(mparams)
        model.fit(train["text"].tolist(), targets(train["label"]), seed)
        model.calibrate(val["text"].tolist(), targets(val["label"]))

        OUT_DIR.mkdir(parents=True, exist_ok=True)
        joblib.dump(model, OUT_DIR / "model.joblib")
        (OUT_DIR / "run.json").write_text(
            json.dumps({"run_id": run.info.run_id, "model_family": "v1"}, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        log.info("v1 entraîné (run %s) -> %s", run.info.run_id, OUT_DIR)


if __name__ == "__main__":
    # Passer par le module importé : sinon pickle enregistre la classe sous `__main__`
    # et le modèle ne se recharge plus ailleurs (évaluation, API).
    from aegis.models import train_v1

    train_v1.main()
