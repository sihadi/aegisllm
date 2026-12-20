"""Étape 3 de la garde d'entrée : chargement du modèle `production` et explication des scores.

Le modèle est lu dans le registre MLflow (`models:/aegis-input-classifier@production`). Pour les
tests et le travail hors ligne, il peut aussi être chargé depuis un fichier joblib.
L'objet obtenu respecte l'interface `AttackClassifier` (section 9.1).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from aegis.models.base import CATEGORIES, AttackClassifier

log = logging.getLogger("aegis.guards.classifier")


@dataclass
class LoadedModel:
    """Modèle chargé et sa provenance (version du registre ou chemin du fichier)."""

    model: AttackClassifier
    registry_version: str

    @property
    def version(self) -> str:
        return f"{self.model.version}@{self.registry_version}"


def load_from_file(path: Path) -> LoadedModel:
    import joblib

    model = joblib.load(path)
    if not isinstance(model, AttackClassifier):
        raise TypeError(f"{path} ne contient pas un AttackClassifier")
    return LoadedModel(model, f"fichier:{path.name}")


def load_production(alias: str = "production") -> LoadedModel:
    """Charge la version du registre qui porte l'alias (par défaut `production`)."""
    import mlflow
    from mlflow import MlflowClient

    from aegis.models.tracking import REGISTERED_MODEL, tracking_uri

    mlflow.set_tracking_uri(tracking_uri())
    mv = MlflowClient().get_model_version_by_alias(REGISTERED_MODEL, alias)
    pyfunc = mlflow.pyfunc.load_model(f"models:/{REGISTERED_MODEL}@{alias}")
    model = pyfunc.unwrap_python_model().model
    log.info("modèle %s v%s chargé (%s)", REGISTERED_MODEL, mv.version, model.version)
    return LoadedModel(model, str(mv.version))


# --------------------------------------------------------------------------- explication
_TOKEN = re.compile(r"\w+", re.UNICODE)
# Noms des n-grammes par vectoriseur : les reconstruire à chaque appel coûtait ~60 ms.
_FEATURE_NAMES: dict[int, tuple[Any, np.ndarray]] = {}


def _feature_names(vectorizer: Any) -> np.ndarray:
    cached = _FEATURE_NAMES.get(id(vectorizer))
    if cached is None or cached[0] is not vectorizer:  # id réutilisé par un autre objet
        cached = (vectorizer, vectorizer.get_feature_names_out())
        _FEATURE_NAMES[id(vectorizer)] = cached
    return cached[1]


def tfidf_top_terms(model: Any, text: str, category: str, k: int = 5) -> list[str]:
    """Mots (n-grammes) du texte qui poussent le plus le score de la catégorie, pour v1.

    Contribution d'un n-gramme = valeur TF-IDF × coefficient de la régression logistique.
    Seule la partie « mots » est utilisée : les n-grammes de caractères sont illisibles.
    """
    j = CATEGORIES.index(category)
    x = model.word.transform([text])
    n_word = x.shape[1]
    coef = model.heads[j].coef_[0][:n_word]
    row = x.tocoo()
    contrib = row.data * coef[row.col]
    order = np.argsort(-contrib)
    names = _feature_names(model.word)
    # Les mots de moins de 3 lettres (« et », « to »…) n'expliquent rien : ils sont écartés.
    terms = [str(names[row.col[i]]) for i in order if contrib[i] > 0]
    return [t for t in terms if len(t) >= 3][:k]


def sliding_window_passage(
    model: AttackClassifier, text: str, category: str, window: int = 6
) -> str | None:
    """Passage dont le retrait fait le plus baisser le score (pour v2, v3 et modèles futurs)."""
    tokens = _TOKEN.findall(text)
    if len(tokens) <= window:
        return text if tokens else None
    base = model.predict_scores([text])[0][category]
    candidates = []
    starts = range(0, len(tokens) - window + 1, max(window // 2, 1))
    for s in starts:
        candidates.append(" ".join(tokens[:s] + tokens[s + window :]))
    scores = [d[category] for d in model.predict_scores(candidates)]
    best = int(np.argmin(scores))
    if base - scores[best] <= 0:
        return None
    s = list(starts)[best]
    return " ".join(tokens[s : s + window])


def explain(model: AttackClassifier, text: str, category: str) -> list[str]:
    """Passages responsables du score de `category` : mots TF-IDF pour v1, sinon fenêtre."""
    if hasattr(model, "word") and hasattr(model, "heads"):
        return tfidf_top_terms(model, text, category)
    passage = sliding_window_passage(model, text, category)
    return [passage] if passage else []
