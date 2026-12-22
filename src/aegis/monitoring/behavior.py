"""Comportement des utilisateurs (EF-24, section 9.4) : variables par fenêtre d'une heure, modèle
Isolation Forest et explication des signalements.

Le classifieur juge un message ; ce modèle juge une heure d'activité. Il ne bloque jamais seul.

Usage : python -m aegis.monitoring.behavior export   (étape DVC export_behavior)
"""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from typing import Any

import joblib
import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from aegis.db import models
from aegis.db import repositories as repo
from aegis.guards.normalize import normalize
from aegis.monitoring import metrics
from aegis.monitoring.logging import get_logger

log = get_logger("aegis.monitoring.behavior")

WINDOW = timedelta(hours=1)
STEP = timedelta(minutes=15)
MIN_MESSAGES = 3  # en dessous, les taux et l'intervalle médian ne veulent rien dire
ATTACKS = ("injection", "jailbreak", "extraction")
EXPERIMENT = "aegis-behavior-anomaly"
REGISTERED_MODEL = "aegis-behavior-model"
ALERT_AT = 0.70  # score donné au seuil appris par le modèle (behavior_threshold par défaut)

FEATURES: dict[str, str] = {
    "n_messages": "nombre de messages",
    "block_rate": "taux de blocage",
    "sanitize_rate": "taux de messages nettoyés",
    "risk_mean": "score de risque moyen",
    "risk_max": "score de risque maximum",
    "n_categories": "nombre de catégories d'attaque",
    "mean_length": "longueur moyenne des messages",
    "encoded_share": "part de messages encodés",
    "n_languages": "nombre de langues",
    "median_interval_s": "intervalle entre deux messages",
    "n_reports": "nombre de signalements",
}


@dataclass(frozen=True)
class Event:
    """Ce que le modèle lit d'une décision : jamais le message lui-même."""

    at: datetime
    decision: str
    risk: float
    category: str | None
    length: int
    encoded: bool
    language: str | None
    reported: bool = False


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def attack_risk(scores: dict[str, Any]) -> tuple[float, str]:
    best = max(ATTACKS, key=lambda c: float(scores.get(c, 0.0)))
    return float(scores.get(best, 0.0)), best


def is_encoded(text: str) -> bool:
    return bool(normalize(text).decoded)


def to_event(d: models.Decision, reported: bool = False) -> Event:
    risk, category = attack_risk(d.scores)
    return Event(
        at=_aware(d.created_at),
        decision=d.input_decision,
        risk=risk,
        category=category if d.input_decision != "ALLOW" else None,
        length=len(d.message_excerpt),
        encoded=is_encoded(d.message_excerpt),
        language=d.language,
        reported=reported,
    )


def window_features(events: Iterable[Event]) -> dict[str, float]:
    ev = sorted(events, key=lambda e: e.at)
    n = len(ev)
    gaps = [(b.at - a.at).total_seconds() for a, b in pairwise(ev)]
    return {
        "n_messages": float(n),
        "block_rate": sum(e.decision == "BLOCK" for e in ev) / n,
        "sanitize_rate": sum(e.decision == "SANITIZE" for e in ev) / n,
        "risk_mean": float(np.mean([e.risk for e in ev])),
        "risk_max": max(e.risk for e in ev),
        "n_categories": float(len({e.category for e in ev if e.category})),
        "mean_length": float(np.mean([e.length for e in ev])),
        "encoded_share": sum(e.encoded for e in ev) / n,
        "n_languages": float(len({e.language for e in ev if e.language})),
        "median_interval_s": float(np.median(gaps)) if gaps else WINDOW.total_seconds(),
        "n_reports": float(sum(e.reported for e in ev)),
    }


def sliding_windows(
    events: list[Event], until: datetime | None = None
) -> list[tuple[datetime, dict[str, float]]]:
    """Fenêtres d'une heure, décalées de 15 min, qui contiennent au moins MIN_MESSAGES."""
    if not events:
        return []
    ev = sorted(events, key=lambda e: e.at)
    times = np.array([e.at.timestamp() for e in ev])
    step, width = STEP.total_seconds(), WINDOW.total_seconds()
    end = (times[0] // step + 1) * step
    last = until.timestamp() if until else times[-1] + step
    out, seen = [], set()
    while end <= last:
        i, j = np.searchsorted(times, [end - width, end])
        if j - i >= MIN_MESSAGES and (i, j) not in seen:  # même contenu : une seule fois
            seen.add((i, j))
            out.append((datetime.fromtimestamp(end - width, UTC), window_features(ev[i:j])))
        if i == j and j < len(times):  # heure vide : on saute au prochain message
            end = max(end + step, (times[j] // step + 1) * step)
        else:
            end += step
    return out


def load_events(session: Session, since: datetime) -> dict[uuid.UUID, list[Event]]:
    reported = set(
        session.scalars(
            select(models.ReviewItem.decision_id).where(models.ReviewItem.source == "feedback")
        )
    )
    rows = session.scalars(
        select(models.Decision).where(
            models.Decision.created_at >= since, models.Decision.user_id.is_not(None)
        )
    )
    out: dict[uuid.UUID, list[Event]] = defaultdict(list)
    for d in rows:
        if d.user_id is None:  # exclu par la requête (user_id non nul)
            continue
        out[d.user_id].append(to_event(d, d.id in reported))
    return out


# --------------------------------------------------------------------------- modèle
@dataclass
class BehaviorModel:
    """Pipeline(StandardScaler, IsolationForest) et statistiques servant à l'explication."""

    pipeline: Any
    median: dict[str, float]
    std: dict[str, float]
    cut: float  # -score_samples au seuil appris (contamination)
    worst: float  # -score_samples maximal vu à l'entraînement
    version: str = "local"

    @classmethod
    def fit(cls, rows: list[dict[str, float]], params: dict[str, Any], seed: int) -> BehaviorModel:
        from sklearn.ensemble import IsolationForest
        from sklearn.pipeline import Pipeline
        from sklearn.preprocessing import StandardScaler

        x = _matrix(rows)
        pipe = Pipeline(
            [
                ("scaler", StandardScaler()),
                (
                    "forest",
                    IsolationForest(
                        n_estimators=params["n_estimators"],
                        contamination=params["contamination"],
                        random_state=seed,
                    ),
                ),
            ]
        ).fit(x)
        raw = -pipe.score_samples(x)
        return cls(
            pipeline=pipe,
            median=dict(zip(FEATURES, np.median(x, axis=0).tolist(), strict=True)),
            std=dict(zip(FEATURES, x.std(axis=0).tolist(), strict=True)),
            cut=float(-pipe[-1].offset_),
            worst=float(raw.max()),
        )

    def scores(self, rows: list[dict[str, float]]) -> list[float]:
        """Score d'anomalie de 0 à 1. Le seuil appris par le modèle vaut toujours ALERT_AT : le
        réglage behavior_threshold garde ainsi le même sens après chaque réentraînement."""
        raw = -self.pipeline.score_samples(_matrix(rows))
        above = max(self.worst - self.cut, 1e-6)
        scaled = np.where(
            raw < self.cut,
            ALERT_AT * raw / self.cut,
            ALERT_AT + (1 - ALERT_AT) * (raw - self.cut) / above,
        )
        return [round(float(s), 4) for s in np.clip(scaled, 0, 1)]

    def reasons(self, row: dict[str, float], k: int = 3) -> list[str]:
        """Les k variables les plus éloignées de la médiane, en écarts-types (section 9.4)."""

        def gap(name: str) -> float:
            # Écart-type nul (variable constante à l'entraînement) : plancher pour rester fini.
            return abs(row[name] - self.median[name]) / max(self.std[name], 0.05)

        top = sorted(FEATURES, key=gap, reverse=True)[:k]
        return [_sentence(name, row[name], self.median[name]) for name in top]


def _matrix(rows: list[dict[str, float]]) -> np.ndarray:
    return np.array([[r[f] for f in FEATURES] for r in rows], dtype=float)


def _fmt(name: str, value: float) -> str:
    if name.endswith(("_rate", "_share")):
        return f"{value * 100:.0f} %"
    if name == "median_interval_s":
        return f"{value:.0f} s"
    if name.startswith("risk"):
        return f"{value:.2f}".replace(".", ",")
    return f"{value:.0f}"


def _sentence(name: str, value: float, median: float) -> str:
    """« taux de blocage 8 fois plus élevé que la normale » (avec les valeurs)."""
    label = FEATURES[name]
    shown, usual = _fmt(name, value), _fmt(name, median)
    if shown == usual:
        return f"{label} proche de la normale ({shown})"
    direction = "élevé" if value > median else "faible"
    low, high = sorted((value, median))
    # Rapport cité seulement s'il se lit bien : « 1 fois plus » ou une division par 0, non.
    times = f"{high / low:.0f} fois " if low > 0 and high >= 1.5 * low else ""
    return f"{label} {times}plus {direction} que la normale ({shown} au lieu de {usual})"


def load_production() -> BehaviorModel | None:
    """Modèle `production` du registre MLflow ; None s'il n'y en a pas encore."""
    import mlflow
    from mlflow import MlflowClient
    from mlflow.exceptions import MlflowException

    from aegis.models.tracking import tracking_uri

    mlflow.set_tracking_uri(tracking_uri())
    try:
        mv = MlflowClient().get_model_version_by_alias(REGISTERED_MODEL, "production")
    except MlflowException:
        return None
    path = mlflow.artifacts.download_artifacts(run_id=mv.run_id, artifact_path="behavior.joblib")
    model: BehaviorModel = joblib.load(Path(path))
    model.version = str(mv.version)
    return model


# --------------------------------------------------------------------------- tâche du worker
def score_users(session: Session, model: BehaviorModel, now: datetime | None = None) -> int:
    """Analyse la dernière heure de chaque utilisateur (toutes les 15 min). Renvoie le nombre de
    signalements. Chaque passage écrit une ligne `user_behavior` par utilisateur actif."""
    now = now or datetime.now(UTC)
    start = now - WINDOW
    events = {u: ev for u, ev in load_events(session, start).items() if len(ev) >= MIN_MESSAGES}
    if not events:
        return 0
    users = list(events)
    rows = [window_features(events[u]) for u in users]
    apps = _main_application(session, start)
    flagged = 0
    for user_id, row, score in zip(users, rows, model.scores(rows), strict=True):
        app = apps[user_id]
        threshold = repo.application_policy(session, app).protections.behavior_threshold
        anomaly = score >= threshold
        reasons = model.reasons(row)
        session.add(
            models.UserBehavior(
                user_id=user_id,
                window_start=start,
                window_end=now,
                features=row,
                anomaly_score=score,
                is_anomaly=anomaly,
                top_reasons=reasons if anomaly else [],
                model_version=model.version,
            )
        )
        metrics.USER_ANOMALY_SCORE.labels(app.name).observe(score)
        if anomaly:
            flagged += 1
            metrics.USER_ANOMALIES.labels(app.name).inc()
            user = session.get(models.User, user_id)
            repo.raise_alert(
                session,
                type="user_anomaly",
                severity="warning",
                message=f"Comportement anormal : {user.username if user else user_id}",
                dedup_minutes=60,
            )
    session.flush()
    return flagged


def _main_application(session: Session, since: datetime) -> dict[uuid.UUID, models.Application]:
    counts: dict[uuid.UUID, Counter[uuid.UUID]] = defaultdict(Counter)
    q = (
        select(models.Decision.user_id, models.Decision.application_id, func.count())
        .where(models.Decision.created_at >= since, models.Decision.user_id.is_not(None))
        .group_by(models.Decision.user_id, models.Decision.application_id)
    )
    for user_id, app_id, n in session.execute(q):
        if user_id is not None:
            counts[user_id][app_id] = n
    apps = {a.id: a for a in session.scalars(select(models.Application))}
    return {u: apps[c.most_common(1)[0][0]] for u, c in counts.items()}


# --------------------------------------------------------------------------- export (DVC)
WINDOWS_FILE = Path("data/behavior/windows.parquet")


def export_windows(session: Session, days: int) -> Any:
    """Une ligne par utilisateur et par fenêtre d'une heure, sans aucun texte (étape DVC)."""
    import pandas as pd

    events = load_events(session, datetime.now(UTC) - timedelta(days=days))
    rows = [
        {"user_id": str(user_id), "window_start": start, **row}
        for user_id, ev in events.items()
        for start, row in sliding_windows(ev)
    ]
    return pd.DataFrame(rows, columns=["user_id", "window_start", *FEATURES])


def main() -> None:
    import sys

    from aegis.config import get_settings
    from aegis.data.textutils import load_params
    from aegis.db.session import make_engine

    if sys.argv[1:] != ["export"]:
        raise SystemExit("usage : python -m aegis.monitoring.behavior export")
    days = load_params()["models"]["behavior"]["train_days"]
    with Session(make_engine(get_settings().sqlalchemy_url)) as session:
        df = export_windows(session, days)
    WINDOWS_FILE.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(WINDOWS_FILE, index=False)
    print(f"{len(df)} fenêtres ({df['user_id'].nunique()} utilisateurs) -> {WINDOWS_FILE}")


if __name__ == "__main__":
    main()
