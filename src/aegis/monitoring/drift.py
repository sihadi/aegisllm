"""Détection de dérive avec Evidently (EF-16, section 15.4).

Compare les messages des dernières 24 h à une référence issue du pipeline de données : longueur,
langue, part de texte encodé, score de risque et distance entre embeddings.

La référence (`drift_reference.parquet`, versionnée avec le code) ne contient que des nombres,
aucun texte. Elle est tirée de `val.parquet` : même distribution que l'entraînement, mais des
messages que le modèle n'a pas appris (ses scores sur l'entraînement sont trop sûrs, ce qui
ferait croire à une dérive permanente).

Usage : python -m aegis.monitoring.drift reference [models/v3]   (après un changement des
        données ou du modèle ; sans dossier : modèle `production` du registre)
        python -m aegis.monitoring.drift run
"""

from __future__ import annotations

import sys
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from aegis.config import Settings, get_settings
from aegis.data.textutils import detect_language, load_params
from aegis.db import models
from aegis.db import repositories as repo
from aegis.monitoring import metrics
from aegis.monitoring.behavior import attack_risk, is_encoded
from aegis.monitoring.logging import get_logger

log = get_logger("aegis.monitoring.drift")

REFERENCE = Path(__file__).parent / "data" / "drift_reference.parquet"
WINDOW_H = 24
EMBED_DIM = 256
BUCKET = "reports"
NUMERIC = ["longueur", "score_risque"]
CATEGORICAL = ["langue", "encode"]
EMBED = [f"e{i}" for i in range(EMBED_DIM)]


@dataclass
class DriftResult:
    rows: int
    scores: dict[str, float] = field(default_factory=dict)
    drifted: list[str] = field(default_factory=list)
    report: str | None = None  # chemin du rapport HTML dans MinIO


def embed(texts: list[str]) -> np.ndarray:
    """Embeddings légers (n-grammes de caractères hachés, normalisés), sans modèle à charger :
    le worker n'embarque pas torch (ADR 0010)."""
    from sklearn.feature_extraction.text import HashingVectorizer

    vec = HashingVectorizer(analyzer="char_wb", ngram_range=(3, 5), n_features=EMBED_DIM)
    return np.asarray(vec.transform(texts).toarray(), dtype=np.float32)


def features(texts: list[str], scores: list[dict[str, Any]], langs: list[str]) -> pd.DataFrame:
    df = pd.DataFrame(
        {
            "longueur": [float(len(t)) for t in texts],
            "score_risque": [attack_risk(s)[0] for s in scores],
            "langue": langs,
            "encode": ["oui" if is_encoded(t) else "non" for t in texts],
        }
    )
    return pd.concat([df, pd.DataFrame(embed(texts), columns=EMBED)], axis=1)


def _evidently() -> Any:
    """Importe Evidently. Sa version 0.7 utilise une fonction privée supprimée de pandas 3 ; elle ne
    sert qu'à un test que nous n'utilisons pas, on la remet donc avant l'import (ADR 0010)."""
    import pandas.core.dtypes.common as common

    if not hasattr(common, "infer_dtype_from_object"):
        common.infer_dtype_from_object = lambda d: pd.api.types.pandas_dtype(d).type
    import evidently

    return evidently


def centroid_distance(a: np.ndarray, b: np.ndarray) -> float:
    ca, cb = a.mean(axis=0), b.mean(axis=0)
    denom = float(np.linalg.norm(ca) * np.linalg.norm(cb)) or 1.0
    return float(1 - ca @ cb / denom)


def compare(
    reference: pd.DataFrame, current: pd.DataFrame, thresholds: dict[str, float], html: Path | None
) -> tuple[dict[str, float], list[str]]:
    """Distances d'Evidently (Wasserstein normée, Jensen-Shannon) : elles mesurent l'ampleur du
    changement. Un test statistique (p-valeur) signalerait le moindre écart dès que le trafic
    est important."""
    ev = _evidently()
    from evidently.metrics import ValueDrift

    definition = ev.DataDefinition(numerical_columns=NUMERIC, categorical_columns=CATEGORICAL)
    cols = NUMERIC + CATEGORICAL
    report = ev.Report(
        [
            ValueDrift(
                column=c,
                method="wasserstein" if c in NUMERIC else "jensenshannon",
                threshold=thresholds[c],
            )
            for c in cols
        ]
    )
    result = report.run(
        ev.Dataset.from_pandas(current[cols], definition),
        ev.Dataset.from_pandas(reference[cols], definition),
    )
    scores = {m["config"]["column"]: float(m["value"]) for m in result.dict()["metrics"]}
    if html is not None:
        result.save_html(str(html))
    scores["embeddings"] = centroid_distance(reference[EMBED].to_numpy(), current[EMBED].to_numpy())
    scores = {k: round(v, 4) for k, v in scores.items()}
    return scores, [k for k, v in scores.items() if v >= thresholds[k]]


def current_features(session: Session, now: datetime) -> pd.DataFrame | None:
    rows = list(
        session.execute(
            select(
                models.Decision.message_excerpt, models.Decision.scores, models.Decision.language
            ).where(models.Decision.created_at >= now - timedelta(hours=WINDOW_H))
        )
    )
    if not rows:
        return None
    return features([r[0] for r in rows], [r[1] for r in rows], [r[2] or "autre" for r in rows])


def upload(settings: Settings, path: Path, key: str) -> str | None:
    try:
        import boto3

        boto3.client(
            "s3",
            endpoint_url=settings.minio_url,
            aws_access_key_id=settings.minio_root_user,
            aws_secret_access_key=settings.minio_root_password.get_secret_value(),
        ).upload_file(str(path), BUCKET, key, ExtraArgs={"ContentType": "text/html"})
    except Exception as exc:  # MinIO arrêté : l'alerte compte plus que le rapport
        log.error("rapport de dérive non enregistré", error=type(exc).__name__)
        return None
    return f"{BUCKET}/{key}"


def run_drift(session: Session, settings: Settings, now: datetime | None = None) -> DriftResult:
    now = now or datetime.now(UTC)
    params = load_params()["monitoring"]["drift"]
    current = current_features(session, now)
    n = 0 if current is None else len(current)
    if current is None or n < params["min_rows"]:
        log.info("trop peu de messages pour mesurer une dérive", rows=n)
        return DriftResult(n)
    reference = pd.read_parquet(REFERENCE)
    with tempfile.TemporaryDirectory() as tmp:
        html = Path(tmp) / "drift.html"
        scores, drifted = compare(reference, current, params["thresholds"], html)
        location = upload(settings, html, f"drift/{now:%Y-%m-%d_%H%M}.html")
    for name, value in scores.items():
        metrics.DRIFT_SCORE.labels(name).set(value)
    if drifted:
        repo.raise_alert(
            session,
            type="drift",
            severity="warning",
            message=(
                f"Dérive des messages détectée ({', '.join(drifted)}). Vérifier le rapport "
                "Evidently, puis relancer le pipeline : dvc repro."
            ),
            dedup_minutes=6 * 60,
        )
    return DriftResult(n, scores, drifted, location)


def build_reference(rows: int, seed: int, model_dir: Path | None = None) -> pd.DataFrame:
    """Passe un échantillon de validation dans la vraie garde, avec le même masquage et la même
    troncature que les décisions enregistrées : les deux côtés sont comparables."""
    from aegis.guards.classifier import load_from_file, load_production
    from aegis.guards.input_guard import InputGuard
    from aegis.policies.schemas import default_policy

    df = pd.read_parquet("data/processed/val.parquet")
    df = df.sample(min(rows, len(df)), random_state=seed)
    guard = InputGuard(
        load_from_file(model_dir) if model_dir else load_production(), default_policy()
    )
    texts = df["text"].astype(str).tolist()
    scores = [guard.analyze(t, explain_passages=False).scores for t in texts]
    return features(
        [repo.safe_excerpt(t) for t in texts], scores, [detect_language(t) for t in texts]
    )


def main() -> None:
    from aegis.db.session import make_engine

    if sys.argv[1:2] == ["reference"]:
        model_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else None
        params = load_params()
        ref = build_reference(
            params["monitoring"]["drift"]["reference_rows"], params["seed"], model_dir
        )
        REFERENCE.parent.mkdir(exist_ok=True)
        ref.to_parquet(REFERENCE, index=False)
        print(f"{len(ref)} lignes -> {REFERENCE}")
        return
    settings = get_settings()
    with Session(make_engine(settings.sqlalchemy_url)) as session:
        print(run_drift(session, settings))
        session.commit()


if __name__ == "__main__":
    main()
