"""Étape DVC `download` : télécharge les datasets Hugging Face dans data/raw/*.csv.

ai4privacy/pii-masking-300k n'est pas téléchargé ici : sa licence interdit la redistribution
(ADR 0002). Voir scripts/fetch_ai4privacy.py pour une évaluation académique locale.

Usage : python -m aegis.data.download
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pandas as pd

from aegis.data.textutils import load_params

log = logging.getLogger("aegis.data.download")  # nom fixe : __name__ vaut "__main__" avec -m
RAW_DIR = Path("data/raw")


def download_classifier_dataset(key: str, cfg: dict[str, Any], seed: int) -> pd.DataFrame:
    from datasets import load_dataset  # import local : dépendance de l'extra `ml`

    # Révision figée : un dataset modifié sur le Hub ne change pas les données en silence.
    ds = load_dataset(cfg["hf_name"], revision=cfg["revision"])
    frames = []
    for split_name, split in ds.items():
        df = split.to_pandas()
        df["orig_split"] = split_name
        frames.append(df)
    out = pd.concat(frames, ignore_index=True)
    max_rows = cfg.get("max_rows")
    if max_rows and len(out) > max_rows:
        out = out.sample(n=max_rows, random_state=seed).reset_index(drop=True)
    log.info("%s : %d lignes", key, len(out))
    return out


def main() -> None:
    # Bibliothèques en WARNING (httpx journaliserait des URLs signées), aegis en INFO.
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    logging.getLogger("aegis").setLevel(logging.INFO)
    params = load_params()
    seed = int(params["seed"])
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    for key, cfg in params["data"]["datasets"].items():
        df = download_classifier_dataset(key, cfg, seed)
        df.to_csv(RAW_DIR / f"{key}.csv", index=False)


if __name__ == "__main__":
    main()
