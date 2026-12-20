"""Schéma commun du dataset (section 8.2), validé avec Pandera."""

from __future__ import annotations

import pandas as pd
import pandera.pandas as pa

from aegis.data.textutils import LABELS

SOURCES = ("deepset", "gandalf", "jackhhao", "dolly", "augment", "review", "redteam")

DATASET_SCHEMA = pa.DataFrameSchema(
    {
        "id": pa.Column(str, pa.Check.str_matches(r"^[0-9a-f]{40}$"), unique=True),
        "text": pa.Column(str, pa.Check.str_length(3, 4000)),
        "label": pa.Column(str, pa.Check.isin(LABELS)),
        "language": pa.Column(str, pa.Check.isin(["en", "fr", "ar"])),
        "source": pa.Column(str, pa.Check.isin(SOURCES)),
        "is_augmented": pa.Column(bool),
        "parent_id": pa.Column(str, pa.Check.str_matches(r"^[0-9a-f]{40}$")),
    },
    strict=True,
    coerce=False,
)


def validate_dataset(df: pd.DataFrame) -> pd.DataFrame:
    """Lève une erreur Pandera si le DataFrame ne respecte pas le schéma commun."""
    validated: pd.DataFrame = DATASET_SCHEMA.validate(df, lazy=True)
    return validated
