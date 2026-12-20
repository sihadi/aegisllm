"""Interface commune des classifieurs d'attaques (section 9.1)."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

import numpy as np
import pandas as pd

CATEGORIES: tuple[str, ...] = ("injection", "jailbreak", "extraction")


@runtime_checkable
class AttackClassifier(Protocol):
    """Classifieur multi-label : un score de 0 à 1 par catégorie d'attaque.

    `predict_scores` renvoie, pour chaque texte, un dictionnaire avec les clés de CATEGORIES
    et `normal` = 1 - max(scores d'attaque).
    """

    version: str

    def predict_scores(self, texts: list[str]) -> list[dict[str, float]]: ...


def targets(labels: pd.Series) -> np.ndarray:
    """Matrice multi-label (n, 3) : colonne c = 1 si le label vaut c. `normal` = ligne de zéros."""
    return np.stack([(labels == c).to_numpy(dtype=int) for c in CATEGORIES], axis=1)


def scores_to_dicts(matrix: np.ndarray) -> list[dict[str, float]]:
    """Convertit une matrice (n, 3) de probabilités en liste de dictionnaires avec `normal`."""
    out = []
    for row in np.clip(matrix, 0.0, 1.0):
        d = {c: float(v) for c, v in zip(CATEGORIES, row, strict=True)}
        d["normal"] = 1.0 - max(d.values())
        out.append(d)
    return out


def risk(scores: dict[str, float]) -> float:
    """Score de risque global : maximum des catégories d'attaque."""
    return max(scores[c] for c in CATEGORIES)
