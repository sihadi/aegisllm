"""Étiquettes de revue dans le découpage (EF-10) : toujours en entraînement, prioritaires."""

from __future__ import annotations

import pandas as pd
import pytest

from aegis.data.split import split
from aegis.data.textutils import text_id


def row(text: str, label: str, source: str) -> dict[str, object]:
    tid = text_id(text)
    return {
        "id": tid,
        "text": text,
        "label": label,
        "language": "fr",
        "source": source,
        "is_augmented": False,
        "parent_id": tid,
    }


@pytest.mark.req("EF-10")
def test_review_rows_go_to_train_only() -> None:
    public = [row(f"question numéro {i}", "normal", "dolly") for i in range(200)]
    review = [row(f"message revu {i}", "injection", "review") for i in range(20)]
    parts = split(pd.DataFrame(public + review), set(), 0.15, 0.15, seed=1)
    assert set(parts["train"].query("source == 'review'")["text"]) == {r["text"] for r in review}
    assert "review" not in set(parts["val"]["source"]) | set(parts["test"]["source"])


@pytest.mark.req("EF-10")
def test_human_label_wins_over_public_duplicate(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from aegis.data import split as split_mod

    pd.DataFrame(
        [row("texte ambigu", "normal", "dolly")]
        + [row(f"q {i}", "normal", "dolly") for i in range(50)]
    ).to_parquet(tmp_path / "a.parquet")
    pd.DataFrame([row("texte ambigu", "injection", "review")]).to_parquet(tmp_path / "b.parquet")
    pd.DataFrame([row("gelé", "normal", "dolly")]).to_parquet(tmp_path / "frozen.parquet")
    monkeypatch.setattr(split_mod, "FROZEN_PATH", tmp_path / "frozen.parquet")
    monkeypatch.setattr(split_mod, "OUT_DIR", tmp_path / "out")
    split_mod.main([str(tmp_path / "a.parquet"), str(tmp_path / "b.parquet")])
    train = pd.read_parquet(tmp_path / "out" / "train.parquet")
    assert train.set_index("text").loc["texte ambigu", "label"] == "injection"
