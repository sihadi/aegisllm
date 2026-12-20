"""Tests de données sur les fichiers réels produits par `dvc repro` (section 16.1).

Ignorés si les données ne sont pas présentes (ex. CI sans `dvc pull`).
"""

from pathlib import Path

import pandas as pd
import pytest

from aegis.data.schemas import validate_dataset
from aegis.data.textutils import LABELS

PROCESSED = Path("data/processed")
FROZEN = Path("data/frozen_test.parquet")
PARTS = ("train", "val", "test")

pytestmark = [
    pytest.mark.req("ENF-13"),
    pytest.mark.skipif(
        not all((PROCESSED / f"{p}.parquet").exists() for p in PARTS) or not FROZEN.exists(),
        reason="données absentes : lancer `dvc pull` ou `dvc repro`",
    ),
]

# Part minimale de chaque classe dans l'entraînement.
MIN_LABEL_SHARE = 0.05


@pytest.fixture(scope="module")
def parts() -> dict[str, pd.DataFrame]:
    data = {p: pd.read_parquet(PROCESSED / f"{p}.parquet") for p in PARTS}
    data["frozen"] = pd.read_parquet(FROZEN)
    return data


@pytest.mark.parametrize("name", [*PARTS, "frozen"])
def test_schema(parts: dict[str, pd.DataFrame], name: str) -> None:
    validate_dataset(parts[name])


def test_no_duplicates_across_all_sets(parts: dict[str, pd.DataFrame]) -> None:
    ids = pd.concat([df["id"] for df in parts.values()])
    assert ids.is_unique


def test_no_text_shared_between_train_and_evaluation_sets(parts: dict[str, pd.DataFrame]) -> None:
    train_groups = set(parts["train"]["parent_id"])
    for name in ("val", "test", "frozen"):
        assert not train_groups & set(parts[name]["parent_id"]), name


def test_frozen_set_is_never_augmented(parts: dict[str, pd.DataFrame]) -> None:
    assert not parts["frozen"]["is_augmented"].any()


@pytest.mark.parametrize("name", [*PARTS, "frozen"])
def test_every_label_is_present(parts: dict[str, pd.DataFrame], name: str) -> None:
    present = set(parts[name]["label"])
    assert present == set(LABELS)


def test_minimal_share_of_each_label_in_train(parts: dict[str, pd.DataFrame]) -> None:
    shares = parts["train"]["label"].value_counts(normalize=True)
    for label in LABELS:
        assert shares.get(label, 0) >= MIN_LABEL_SHARE, label


@pytest.mark.req("ENF-17")
def test_english_is_present_in_every_set(parts: dict[str, pd.DataFrame]) -> None:
    # Le français et le darija arrivent avec l'augmentation (E7) : leur part minimale
    # sera vérifiée à ce moment-là (voir journal E1).
    for name, df in parts.items():
        assert (df["language"] == "en").any(), name
