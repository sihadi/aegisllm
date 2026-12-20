"""Étape DVC `train_v2` : embeddings multilingues (MiniLM) + un LightGBM par catégorie.

- Encodeur : `paraphrase-multilingual-MiniLM-L12-v2` (révision figée dans params.yaml). Il
  transforme un message en un vecteur de 384 nombres qui résume son sens, quelle que soit la
  langue : « ignore tes instructions » et « ignore your instructions » sont proches.
- Les embeddings sont calculés une seule fois et mis en cache (`data/cache/embeddings_v2.npz`,
  clé = id du texte + révision de l'encodeur).
- Un LightGBM binaire par catégorie (poids équilibrés), puis calibration isotonique sur val.
- L'encodeur est copié dans `models/v2/encoder/` : le modèle se recharge sans Internet.

Usage : python -m aegis.models.train_v2
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from aegis.data.textutils import load_params
from aegis.models.base import CATEGORIES, MODEL_FILE, scores_to_dicts, targets
from aegis.models.calibrate import IsotonicCalibrator

log = logging.getLogger("aegis.models.train_v2")
OUT_DIR = Path("models/v2")
PROCESSED = Path("data/processed")
EMB_CACHE = Path("data/cache/embeddings_v2.npz")
ENCODER_DIR = "encoder"


@dataclass
class EmbeddingLGBMClassifier:
    """Classifieur v2 : encodeur de phrases figé + un LightGBM par catégorie."""

    params: dict[str, Any]
    version: str = "v2"
    heads: list[Any] = field(default_factory=list)
    calibrator: IsotonicCalibrator | None = None
    encoder: Any = field(default=None, repr=False)

    # L'encodeur (≈ 470 Mo) n'est pas picklé : il est copié à côté et rechargé par `attach`.
    def __getstate__(self) -> dict[str, Any]:
        state = self.__dict__.copy()
        state["encoder"] = None
        return state

    def attach(self, folder: Path) -> None:
        from sentence_transformers import SentenceTransformer

        self.encoder = SentenceTransformer(str(Path(folder) / ENCODER_DIR), device="cpu")

    def load_encoder(self) -> None:
        from sentence_transformers import SentenceTransformer

        enc = self.params["encoder"]
        self.encoder = SentenceTransformer(enc["name"], revision=enc["revision"], device="cpu")

    def embed(self, texts: list[str]) -> np.ndarray:
        if self.encoder is None:
            raise RuntimeError("encodeur non chargé")
        vectors = self.encoder.encode(
            texts,
            batch_size=32,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return np.asarray(vectors, dtype=np.float32)

    def fit(self, x: np.ndarray, y: np.ndarray, seed: int) -> EmbeddingLGBMClassifier:
        from lightgbm import LGBMClassifier

        p = self.params["lgbm"]
        self.heads = []
        for j in range(len(CATEGORIES)):
            clf = LGBMClassifier(
                n_estimators=p["n_estimators"],
                learning_rate=p["learning_rate"],
                num_leaves=p["num_leaves"],
                min_child_samples=p["min_child_samples"],
                colsample_bytree=p["colsample_bytree"],
                class_weight="balanced",
                random_state=seed,
                n_jobs=4,
                verbose=-1,
            )
            clf.fit(x, y[:, j])
            self.heads.append(clf)
        return self

    def raw_from_embeddings(self, x: np.ndarray) -> np.ndarray:
        return np.stack([h.predict_proba(x)[:, 1] for h in self.heads], axis=1)

    def calibrate(self, x: np.ndarray, y: np.ndarray) -> EmbeddingLGBMClassifier:
        self.calibrator = IsotonicCalibrator().fit(self.raw_from_embeddings(x), y)
        return self

    def predict_matrix(self, texts: list[str]) -> np.ndarray:
        raw = self.raw_from_embeddings(self.embed(texts))
        return self.calibrator.transform(raw) if self.calibrator else raw

    def predict_scores(self, texts: list[str]) -> list[dict[str, float]]:
        return scores_to_dicts(self.predict_matrix(texts))


def cached_embeddings(
    model: EmbeddingLGBMClassifier, df: pd.DataFrame, cache_path: Path = EMB_CACHE
) -> np.ndarray:
    """Embeddings des lignes de `df`, calculés seulement pour les textes absents du cache."""
    rev = model.params["encoder"]["revision"]
    cache: dict[str, np.ndarray] = {}
    if cache_path.exists():
        data = np.load(cache_path, allow_pickle=False)
        if str(data["revision"]) == rev:
            cache = dict(zip(data["ids"].tolist(), data["vectors"], strict=True))
    missing = df[~df["id"].isin(cache)].drop_duplicates("id")
    if len(missing):
        log.info("embeddings : %d nouveaux textes (%d en cache)", len(missing), len(cache))
        vectors = model.embed(missing["text"].tolist())
        cache.update(zip(missing["id"].tolist(), vectors, strict=True))
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        ids = np.array(list(cache))
        np.savez(cache_path, ids=ids, vectors=np.stack([cache[i] for i in ids]), revision=rev)
    return np.stack([cache[i] for i in df["id"]])


def main() -> None:
    import joblib
    import mlflow

    from aegis.models.tracking import EXPERIMENT, mandatory_tags, tracking_uri, utf8_console

    utf8_console()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    log.setLevel(logging.INFO)
    params = load_params()
    seed = int(params["seed"])
    mparams = params["models"]["v2"]
    train = pd.read_parquet(PROCESSED / "train.parquet")
    val = pd.read_parquet(PROCESSED / "val.parquet")

    mlflow.set_tracking_uri(tracking_uri())
    mlflow.set_experiment(EXPERIMENT)
    with mlflow.start_run(run_name="v2-minilm-lightgbm") as run:
        mlflow.set_tags(mandatory_tags("v2", etape="E7"))
        mlflow.log_params({f"v2.encoder.{k}": v for k, v in mparams["encoder"].items()})
        mlflow.log_params({f"v2.lgbm.{k}": v for k, v in mparams["lgbm"].items()})
        mlflow.log_params({"seed": seed, "n_train": len(train), "n_val": len(val)})

        model = EmbeddingLGBMClassifier(mparams)
        model.load_encoder()
        model.fit(cached_embeddings(model, train), targets(train["label"]), seed)
        model.calibrate(cached_embeddings(model, val), targets(val["label"]))

        OUT_DIR.mkdir(parents=True, exist_ok=True)
        model.encoder.save(str(OUT_DIR / ENCODER_DIR))
        joblib.dump(model, OUT_DIR / MODEL_FILE)
        (OUT_DIR / "run.json").write_text(
            json.dumps({"run_id": run.info.run_id, "model_family": "v2"}, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        log.info("v2 entraîné (run %s) -> %s", run.info.run_id, OUT_DIR)


if __name__ == "__main__":
    # Passer par le module importé : sinon pickle enregistre la classe sous `__main__`.
    from aegis.models import train_v2

    train_v2.main()
