"""Téléchargement LOCAL d'un échantillon d'ai4privacy/pii-masking-300k (usage académique).

La licence AI4Privacy autorise seulement l'usage académique non commercial et interdit toute
redistribution (dépôt, DVC, CI, release). Le fichier est donc écrit dans data/external/
(ignoré par Git, hors pipeline DVC) et ne sert qu'à une évaluation complémentaire de la garde
de sortie sur la machine de l'étudiant. Voir ADR 0002. Source à citer : AI4Privacy (2024).

Usage : python scripts/fetch_ai4privacy.py [nombre_de_lignes]
"""

from __future__ import annotations

import sys
from itertools import islice
from pathlib import Path

import pandas as pd

OUT = Path("data/external/ai4privacy_sample.parquet")


def main(n: int) -> None:
    from datasets import load_dataset

    stream = load_dataset("ai4privacy/pii-masking-300k", split="train", streaming=True)
    df = pd.DataFrame(list(islice(stream, n)))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(OUT, index=False)
    print(f"{len(df)} lignes -> {OUT} (ne pas committer, ne pas pousser)")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 2000)
