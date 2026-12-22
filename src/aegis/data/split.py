"""Étape DVC `split` : découpe en train / val / test, en excluant le jeu de test gelé.

- Stratification par (label, language).
- Découpage par groupe `parent_id` : un texte et ses versions augmentées restent ensemble.
- Les textes du jeu gelé (et leurs variantes) n'entrent jamais dans train / val / test.
- Les paraphrases anglaises produites par le LLM ne servent qu'à l'entraînement : leur label
  n'est pas garanti (une paraphrase peut perdre l'attaque), elles ne doivent donc pas fausser
  la calibration (val) ni l'évaluation (test). Les traductions, elles, restent avec leur groupe :
  elles servent à mesurer le recall par langue (ADR 0008).
- Les étiquettes de la file de revue et du Red Team (sources `review`, `redteam`) vont toujours
  dans l'entraînement, et l'étiquette humaine prime sur un texte identique d'un jeu public.

Usage : python -m aegis.data.split data/interim/clean.parquet [autres .parquet…]
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from aegis.data.schemas import validate_dataset
from aegis.data.textutils import load_params

log = logging.getLogger(__name__)
FROZEN_PATH = Path("data/frozen_test.parquet")
FEEDBACK_SOURCES = ("review", "redteam")
OUT_DIR = Path("data/processed")


def stratified_group_sample(df: pd.DataFrame, frac: float, seed: int) -> set[str]:
    """Tire ~`frac` des groupes `parent_id` dans chaque strate (label, language).

    La strate d'un groupe est celle de son texte d'origine (ou de sa première ligne).
    Renvoie l'ensemble des `parent_id` tirés. Déterministe pour une graine donnée.
    """
    rng = np.random.default_rng(seed)
    groups = (
        df.sort_values(["parent_id", "is_augmented"])
        .drop_duplicates("parent_id")[["parent_id", "label", "language"]]
        .sort_values("parent_id")
    )
    chosen: set[str] = set()
    for _, stratum in groups.groupby(["label", "language"], sort=True):
        ids = stratum["parent_id"].to_numpy()
        k = round(len(ids) * frac)
        if k:
            chosen.update(rng.choice(ids, size=k, replace=False).tolist())
    return chosen


def split(
    df: pd.DataFrame, frozen_ids: set[str], val_frac: float, test_frac: float, seed: int
) -> dict[str, pd.DataFrame]:
    pool = df[~df["parent_id"].isin(frozen_ids) & ~df["id"].isin(frozen_ids)]
    feedback = pool[pool["source"].isin(FEEDBACK_SOURCES)]
    pool = pool[~pool["source"].isin(FEEDBACK_SOURCES)]
    test_ids = stratified_group_sample(pool, test_frac, seed)
    rest = pool[~pool["parent_id"].isin(test_ids)]
    # val_frac est exprimé par rapport au total du pool : on corrige pour le reste.
    val_ids = stratified_group_sample(rest, val_frac / (1 - test_frac), seed + 1)
    paraphrase = (pool["source"] == "augment") & (pool["language"] == "en")
    parts = {
        "test": pool[pool["parent_id"].isin(test_ids) & ~paraphrase],
        "val": rest[rest["parent_id"].isin(val_ids) & ~paraphrase.loc[rest.index]],
        "train": pd.concat([rest[~rest["parent_id"].isin(val_ids)], feedback]),
    }
    return {k: v.sort_values("id").reset_index(drop=True) for k, v in parts.items()}


def main(inputs: list[str]) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    params = load_params()
    if not FROZEN_PATH.exists():
        raise SystemExit(
            f"{FROZEN_PATH} absent : lancer une seule fois `python -m aegis.data.freeze` "
            "puis `dvc add data/frozen_test.parquet` (ou `dvc pull`)."
        )
    frozen = pd.read_parquet(FROZEN_PATH)
    frozen_ids = set(frozen["id"])
    df = pd.concat([pd.read_parquet(p) for p in inputs], ignore_index=True)
    # Étiquettes humaines d'abord : un doublon garde le label de l'analyste.
    df = df.sort_values("source", key=lambda s: ~s.isin(FEEDBACK_SOURCES), kind="stable")
    df = df.drop_duplicates("id", keep="first")
    df = df.astype({"is_augmented": bool})
    validate_dataset(df)
    parts = split(
        df, frozen_ids, params["split"]["val_frac"], params["split"]["test_frac"], params["seed"]
    )
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, part in parts.items():
        part.to_parquet(OUT_DIR / f"{name}.parquet", index=False)
        log.info("%s : %d lignes %s", name, len(part), part["label"].value_counts().to_dict())


if __name__ == "__main__":
    main(sys.argv[1:] or ["data/interim/clean.parquet"])
