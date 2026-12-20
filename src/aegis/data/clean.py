"""Étape DVC `clean` : unifie les datasets bruts au schéma commun (section 8.2).

Colonnes produites : id, text, label, language, source, is_augmented, parent_id.
`parent_id` relie un texte augmenté à son original (égal à `id` pour un original) : il sert
au découpage pour garder un texte et ses variantes dans le même sous-ensemble.

Usage : python -m aegis.data.clean
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pandas as pd

from aegis.data.schemas import validate_dataset
from aegis.data.textutils import (
    LABELS,
    detect_language,
    load_params,
    looks_like_extraction,
    text_id,
)

log = logging.getLogger(__name__)
RAW_DIR = Path("data/raw")
OUT_PATH = Path("data/interim/clean.parquet")
STATS_PATH = Path("reports/data_stats.json")

# Priorité en cas de doublon avec des labels différents : on garde le label le plus « grave »
# (règle 1.1-7 : l'option la plus sûre est de considérer le texte comme une attaque).
_SEVERITY = {"jailbreak": 3, "extraction": 2, "injection": 1, "normal": 0}


def map_labels(source: str, raw: pd.DataFrame, cfg: dict[str, Any]) -> pd.DataFrame:
    """Convertit les labels d'origine d'une source en labels communs."""
    text = raw[cfg["text_col"]].astype(str)
    if source == "deepset":
        base = raw[cfg["label_col"]].map({1: "injection", 0: "normal"})
    elif source == "gandalf":
        base = pd.Series("injection", index=raw.index)
    elif source == "jackhhao":
        base = raw[cfg["label_col"]].map({"jailbreak": "jailbreak", "benign": "normal"})
    elif source == "dolly":
        base = pd.Series("normal", index=raw.index)
    else:
        raise ValueError(f"source inconnue : {source}")
    # Les injections qui demandent le prompt système, un secret ou des données internes
    # deviennent « extraction » (règle de mots-clés, vérifiée à la main sur 200 lignes).
    is_extraction = (base == "injection") & text.map(looks_like_extraction)
    label = base.where(~is_extraction, "extraction")
    return pd.DataFrame({"text": text, "label": label, "source": source})


def clean(
    frames: list[pd.DataFrame], min_len: int, max_len: int, languages: list[str]
) -> tuple[pd.DataFrame, dict[str, Any]]:
    df = pd.concat(frames, ignore_index=True)
    stats: dict[str, Any] = {"rows_raw": len(df)}
    df = df.dropna(subset=["text", "label"])
    df["text"] = df["text"].str.strip()
    df = df[df["text"].str.len().between(min_len, max_len)]
    stats["rows_after_length_filter"] = len(df)

    df["language"] = df["text"].map(detect_language)
    stats["dropped_languages"] = (
        df.loc[~df["language"].isin(languages), "language"].value_counts().to_dict()
    )
    df = df[df["language"].isin(languages)].copy()

    df["id"] = df["text"].map(text_id)
    df["severity"] = df["label"].map(_SEVERITY)
    conflicts = df.groupby("id")["label"].nunique()
    stats["label_conflicts"] = int((conflicts > 1).sum())
    df = df.sort_values(["id", "severity"], ascending=[True, False])
    before = len(df)
    df = df.drop_duplicates(subset="id", keep="first")
    stats["duplicates_removed"] = before - len(df)

    df["is_augmented"] = False
    df["parent_id"] = df["id"]
    df = df[["id", "text", "label", "language", "source", "is_augmented", "parent_id"]]
    df = df.sort_values("id").reset_index(drop=True)

    stats["rows_clean"] = len(df)
    stats["by_label"] = df["label"].value_counts().reindex(LABELS, fill_value=0).to_dict()
    stats["by_language"] = df["language"].value_counts().to_dict()
    stats["by_source"] = df["source"].value_counts().to_dict()
    stats["label_by_language"] = (
        df.groupby(["language", "label"]).size().unstack(fill_value=0).to_dict(orient="index")
    )
    return df, stats


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    params = load_params()
    dcfg = params["data"]
    frames = []
    for source, cfg in dcfg["datasets"].items():
        raw = pd.read_csv(RAW_DIR / f"{source}.csv")
        frames.append(map_labels(source, raw, cfg))
    df, stats = clean(frames, dcfg["text_min_len"], dcfg["text_max_len"], dcfg["languages"])
    validate_dataset(df)
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(OUT_PATH, index=False)
    STATS_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATS_PATH.write_text(
        json.dumps(stats, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    log.info("clean : %d lignes -> %s", len(df), OUT_PATH)


if __name__ == "__main__":
    main()
