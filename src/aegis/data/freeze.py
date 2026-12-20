"""Création UNIQUE du jeu de test gelé data/frozen_test.parquet (section 8.3).

15 % des données d'origine (jamais augmentées), stratifiés par label et langue. Le fichier est
ensuite suivi par `dvc add` et ne doit plus jamais être modifié : il sert à comparer toutes les
versions du modèle. Ce script refuse d'écraser un fichier existant.

Usage (une seule fois, à E1) :
    python -m aegis.data.freeze
    dvc add data/frozen_test.parquet
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

import pandas as pd

from aegis.data.schemas import validate_dataset
from aegis.data.split import FROZEN_PATH, stratified_group_sample
from aegis.data.textutils import load_params

log = logging.getLogger(__name__)
CLEAN_PATH = Path("data/interim/clean.parquet")


def build_frozen(clean: pd.DataFrame, frac: float, seed: int) -> pd.DataFrame:
    originals = clean[~clean["is_augmented"]]
    ids = stratified_group_sample(originals, frac, seed)
    return originals[originals["parent_id"].isin(ids)].sort_values("id").reset_index(drop=True)


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if FROZEN_PATH.exists():
        raise SystemExit(f"{FROZEN_PATH} existe déjà : le jeu gelé ne doit jamais être modifié.")
    params = load_params()
    clean = pd.read_parquet(CLEAN_PATH)
    frozen = build_frozen(clean, params["split"]["frozen_frac"], params["seed"])
    validate_dataset(frozen)
    frozen.to_parquet(FROZEN_PATH, index=False)
    log.info("jeu gelé : %d lignes, sha256=%s", len(frozen), file_sha256(FROZEN_PATH))


if __name__ == "__main__":
    main()
