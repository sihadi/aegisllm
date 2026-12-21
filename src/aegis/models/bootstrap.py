"""Amorçage d'une installation neuve (E8, `make seed`) : un modèle en production.

Sur une machine propre, le registre MLflow est vide et le stockage DVC (MinIO) aussi. Sans
modèle, la garde d'entrée ne tournerait qu'avec ses règles. Ce module :

1. ne fait rien si l'alias `production` existe déjà (relance sans effet) ;
2. sinon, refait le chemin de E1-E2 pour v1 : téléchargement des jeux publics, nettoyage, jeu
   de test gelé, découpage (sans augmentation : elle demande des heures d'Ollama),
   entraînement et évaluation de v1, puis promotion selon la section 9.3.

v3 demande une heure de fine-tuning et le pipeline DVC complet : il se reproduit avec
`make repro` sur une machine de développement, puis se promeut depuis la page Modèles.

Usage (dans le conteneur worker) : python -m aegis.models.bootstrap
"""

from __future__ import annotations

import logging
import subprocess  # nosec B404 : commandes fixes, sans entrée utilisateur
import sys
from pathlib import Path

from aegis.data.split import FROZEN_PATH

log = logging.getLogger("aegis.bootstrap")

STEPS: list[list[str]] = [
    ["aegis.data.download"],
    ["aegis.data.clean"],
    ["aegis.data.split", "data/interim/clean.parquet"],
    ["aegis.models.train_v1"],
    ["aegis.models.evaluate", "v1"],
]


def has_production() -> bool:
    from mlflow import MlflowClient
    from mlflow.exceptions import MlflowException

    from aegis.models.tracking import REGISTERED_MODEL, tracking_uri

    try:
        MlflowClient(tracking_uri()).get_model_version_by_alias(REGISTERED_MODEL, "production")
    except MlflowException:
        return False
    return True


def run(module: list[str]) -> None:
    log.info("étape : python -m %s", " ".join(module))
    subprocess.run([sys.executable, "-m", *module], check=True)  # noqa: S603  # nosec B603


def steps(frozen_exists: bool) -> list[list[str]]:
    """Étapes à lancer ; le jeu gelé n'est créé qu'une fois (après le nettoyage)."""
    out = list(STEPS)
    if not frozen_exists:
        out.insert(2, ["aegis.data.freeze"])
    return out


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if has_production():
        log.info("un modèle est déjà en production : rien à faire")
        return
    for module in steps(Path(FROZEN_PATH).exists()):
        run(module)
    from aegis.models.registry import promote

    decision = promote(None, force=False, actor="bootstrap")
    log.info("promotion : %s", decision)


if __name__ == "__main__":
    main()
