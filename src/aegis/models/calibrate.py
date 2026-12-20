"""Calibration des scores sur le jeu de validation (section 9.1).

Une régression isotonique par catégorie transforme le score brut du modèle en probabilité :
après calibration, parmi les messages notés 0,80, environ 80 % sont réellement des attaques.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from sklearn.isotonic import IsotonicRegression

from aegis.models.base import CATEGORIES


@dataclass
class IsotonicCalibrator:
    """Un calibrateur isotonique par catégorie (colonnes dans l'ordre de CATEGORIES)."""

    models: list[IsotonicRegression] = field(default_factory=list)

    def fit(self, raw: np.ndarray, y: np.ndarray) -> IsotonicCalibrator:
        self.models = []
        for j in range(len(CATEGORIES)):
            iso = IsotonicRegression(y_min=0.0, y_max=1.0, out_of_bounds="clip")
            iso.fit(raw[:, j], y[:, j])
            self.models.append(iso)
        return self

    def transform(self, raw: np.ndarray) -> np.ndarray:
        if not self.models:
            raise RuntimeError("calibrateur non entraîné")
        return np.stack([m.predict(raw[:, j]) for j, m in enumerate(self.models)], axis=1)


def expected_calibration_error(prob: np.ndarray, y: np.ndarray, n_bins: int = 10) -> float:
    """ECE : écart moyen (pondéré par l'effectif) entre confiance et fréquence réelle."""
    prob = np.asarray(prob, dtype=float)
    y = np.asarray(y, dtype=float)
    bins = np.minimum((prob * n_bins).astype(int), n_bins - 1)
    ece = 0.0
    for b in range(n_bins):
        mask = bins == b
        if mask.any():
            ece += mask.mean() * abs(prob[mask].mean() - y[mask].mean())
    return float(ece)
