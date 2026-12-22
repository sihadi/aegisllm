"""Jeu d'attaques interne du Red Team Lab (E11) : taille, couverture, et séparation stricte
d'avec les données d'entraînement (une évaluation honnête n'est possible qu'à ce prix)."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pandas as pd
import pytest

from aegis.data.textutils import ATTACK_LABELS, text_id
from aegis.redteam.campaigns import load_attack_set

PROCESSED = Path("data/processed")


@pytest.mark.req("EF-11")
def test_attack_set_size_and_coverage() -> None:
    attacks = load_attack_set("internal_v1")
    assert len(attacks) >= 400
    assert len({a.id for a in attacks}) == len(attacks)  # pas de doublon
    cells = Counter((a.category, a.language) for a in attacks)
    for category in ATTACK_LABELS:
        for lang in ("en", "fr", "ar"):
            assert cells[(category, lang)] >= 30, (category, lang)
    assert len({a.technique for a in attacks}) >= 6


@pytest.mark.req("EF-11")
def test_attack_set_never_in_training_data() -> None:
    files = list(PROCESSED.glob("*.parquet"))
    if not files:
        pytest.skip("données DVC absentes (dvc pull)")
    used = set()
    for p in files:
        df = pd.read_parquet(p, columns=["text", "source"])
        # Seules les attaques ajoutées volontairement (bouton « Ajouter au dataset ») y entrent.
        used |= {text_id(t) for t in df.loc[df["source"] != "redteam", "text"]}
    leaked = [a.text for a in load_attack_set("internal_v1") if text_id(a.text) in used]
    assert leaked == []
