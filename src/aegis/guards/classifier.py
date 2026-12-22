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

from aegis.models.base import CATEGORIES, AttackClassifier, load_classifier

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
    """Charge un `model.joblib` ou le dossier d'un modèle (v2, v3 : fichiers lourds à côté)."""
    model = load_classifier(path)
    if not isinstance(model, AttackClassifier):
        raise TypeError(f"{path} ne contient pas un AttackClassifier")
    return LoadedModel(model, f"fichier:{path.name}")


def _cached_model_dir(version: str) -> str:
    """Dossier local de la version du registre, téléchargée une seule fois.

    Une version du registre ne change jamais : on la garde dans `AEGIS_MODEL_CACHE` (volume
    persistant en Docker). Sans cache, l'API retéléchargeait le modèle à chaque démarrage
    (plusieurs minutes sur ce poste). En cas d'échec, on lit directement le registre.
    """
    import os

    import mlflow

    from aegis.models.tracking import REGISTERED_MODEL

    uri = f"models:/{REGISTERED_MODEL}/{version}"
    root = os.environ.get("AEGIS_MODEL_CACHE")
    if not root:
        return uri
    target = Path(root) / REGISTERED_MODEL / str(version)
    done = target / ".complet"
    if done.exists() and Path(done.read_text(encoding="utf-8").strip()).exists():
        log.info("modèle v%s lu dans le cache local", version)
        return done.read_text(encoding="utf-8").strip()
    try:
        target.mkdir(parents=True, exist_ok=True)
        local = mlflow.artifacts.download_artifacts(
            artifact_uri=uri, dst_path=str(target / "model")
        )
        done.write_text(local, encoding="utf-8")  # écrit en dernier : le cache n'est jamais partiel
        return local
    except OSError as exc:  # disque plein ou non accessible en écriture : pas de cache
        log.warning("cache du modèle impossible (%s) : lecture directe du registre", exc)
        return uri


def load_production(alias: str = "production") -> LoadedModel:
    """Charge la version du registre qui porte l'alias (par défaut `production`)."""
    import mlflow
    from mlflow import MlflowClient

    from aegis.models.tracking import REGISTERED_MODEL, tracking_uri

    mlflow.set_tracking_uri(tracking_uri())
    mv = MlflowClient().get_model_version_by_alias(REGISTERED_MODEL, alias)
    pyfunc = mlflow.pyfunc.load_model(_cached_model_dir(mv.version))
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


MAX_WINDOWS = 12  # borne le coût de l'explication (ENF-01) : un seul lot de 12 textes au plus


def sliding_window_passage(
    model: AttackClassifier, text: str, category: str, window: int = 6
) -> str | None:
    """Passage dont le retrait fait le plus baisser le score (pour v2, v3 et modèles futurs).

    Pour un long message, la fenêtre s'élargit (chevauchement de moitié conservé) pour ne jamais
    dépasser MAX_WINDOWS fenêtres : sinon un texte de 600 mots demanderait 200 prédictions à un
    modèle transformeur.
    """
    tokens = _TOKEN.findall(text)
    if len(tokens) <= window:
        return text if tokens else None
    window = max(window, -(-2 * len(tokens) // MAX_WINDOWS))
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


def is_cheap_to_explain(model: AttackClassifier) -> bool:
    """Vrai pour v1 : les mots TF-IDF se lisent dans le modèle, sans nouvelle prédiction."""
    return hasattr(model, "word") and hasattr(model, "heads")


def explain(model: AttackClassifier, text: str, category: str) -> list[str]:
    """Passages responsables du score de `category` : mots TF-IDF pour v1, sinon fenêtre."""
    if is_cheap_to_explain(model):
        return tfidf_top_terms(model, text, category)
    passage = sliding_window_passage(model, text, category)
    return [passage] if passage else []
