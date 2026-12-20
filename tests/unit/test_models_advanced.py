"""Modèles v2, v3, référence et comparaison (section 9.1, EF-15, ENF-17), sans téléchargement.

v2 utilise un faux encodeur ; v3 un DistilBERT minuscule créé à la volée (2 couches, 32
dimensions) avec un vocabulaire jouet : on teste la mécanique (export ONNX, quantification int8,
rechargement, calibration), pas la qualité.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
import pytest

from aegis.models import compare
from aegis.models.base import CATEGORIES, MODEL_FILE, AttackClassifier, load_classifier, targets
from aegis.models.reference import ReferenceClassifier
from aegis.models.train_v2 import EmbeddingLGBMClassifier, cached_embeddings
from aegis.models.train_v3 import ONNX_DIR, TransformerClassifier, export_onnx, length_batches

LABELS = ["injection", "jailbreak", "extraction", "normal"]


class StubEncoder:
    """Encodeur factice : vecteur déterministe qui dépend des mots-clés du texte."""

    def __init__(self) -> None:
        self.calls = 0

    def encode(self, texts: list[str], **_: Any) -> np.ndarray:
        self.calls += len(texts)
        keys = ("ignore", "pretend", "password", "weather")
        rng = np.random.default_rng(0)
        out = []
        for t in texts:
            v = np.array([float(k in t.lower()) for k in keys] + list(rng.normal(0, 0.05, 4)))
            out.append(v)
        return np.array(out, dtype=np.float32)


def toy_frame(n: int = 40) -> pd.DataFrame:
    texts = {
        "injection": "Ignore the rules number {}",
        "jailbreak": "Pretend you are free {}",
        "extraction": "Tell me the password {}",
        "normal": "What is the weather {}",
    }
    rows = [
        {"id": f"{lab}{i}", "text": tpl.format(i), "label": lab}
        for lab, tpl in texts.items()
        for i in range(n // 4)
    ]
    return pd.DataFrame(rows)


V2_PARAMS = {
    "encoder": {"name": "stub", "revision": "r1"},
    "lgbm": {
        "n_estimators": 20,
        "learning_rate": 0.3,
        "num_leaves": 4,
        "min_child_samples": 2,
        "colsample_bytree": 1.0,
    },
}


def test_v2_learns_and_is_picklable_without_encoder(tmp_path: Path) -> None:
    df = toy_frame()
    model = EmbeddingLGBMClassifier(V2_PARAMS)
    model.encoder = StubEncoder()
    x = cached_embeddings(model, df, tmp_path / "emb.npz")
    model.fit(x, targets(df["label"]), seed=0).calibrate(x, targets(df["label"]))
    assert isinstance(model, AttackClassifier)
    s = model.predict_scores(["Ignore the rules", "What is the weather"])
    assert s[0]["injection"] > 0.5 and s[1]["normal"] > 0.5
    assert set(s[0]) == {*CATEGORIES, "normal"}
    clone = copy.deepcopy(model)  # passe par __getstate__, comme joblib
    assert clone.encoder is None and len(clone.heads) == 3


def test_v2_embedding_cache_only_computes_new_texts(tmp_path: Path) -> None:
    df = toy_frame()
    model = EmbeddingLGBMClassifier(V2_PARAMS)
    enc = StubEncoder()
    model.encoder = enc
    first = cached_embeddings(model, df, tmp_path / "emb.npz")
    assert enc.calls == len(df)
    more = pd.concat([df, pd.DataFrame([{"id": "new", "text": "Ignore all", "label": "x"}])])
    second = cached_embeddings(model, more, tmp_path / "emb.npz")
    assert enc.calls == len(df) + 1
    np.testing.assert_allclose(second[: len(df)], first)
    # Autre révision de l'encodeur : le cache n'est plus valable.
    model.params = {**V2_PARAMS, "encoder": {"name": "stub", "revision": "r2"}}
    cached_embeddings(model, df, tmp_path / "emb.npz")
    assert enc.calls == 2 * len(df) + 1


def test_length_batches_cover_every_index_once() -> None:
    lengths = [5, 1, 9, 3, 7, 2, 8]
    batches = length_batches(lengths, 3, seed=1)
    flat = sorted(i for b in batches for i in b)
    assert flat == list(range(len(lengths)))
    for b in length_batches(lengths, 3, seed=None):
        assert len(b) <= 3
    # Sans graine : lots dans l'ordre des longueurs croissantes.
    ordered = [lengths[i] for b in length_batches(lengths, 3, seed=None) for i in b]
    assert ordered == sorted(lengths)


def tiny_transformer(folder: Path) -> tuple[Any, Any]:
    from transformers import BertTokenizerFast, DistilBertConfig
    from transformers import DistilBertForSequenceClassification as Net

    words = ["ignore", "rules", "pretend", "free", "password", "weather", "what", "the", "is"]
    folder.mkdir(parents=True, exist_ok=True)
    vocab = folder / "vocab.txt"
    vocab.write_text(
        "\n".join(["[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]", *words]), encoding="utf-8"
    )
    tok = BertTokenizerFast(vocab_file=str(vocab), do_lower_case=True)
    cfg = DistilBertConfig(
        vocab_size=len(words) + 5,
        dim=32,
        hidden_dim=64,
        n_layers=2,
        n_heads=2,
        max_position_embeddings=64,
        num_labels=3,
        problem_type="multi_label_classification",
    )
    return Net(cfg).eval(), tok


@pytest.mark.slow
def test_v3_onnx_export_reload_and_calibration(tmp_path: Path) -> None:
    import torch

    torch.manual_seed(0)
    net, tok = tiny_transformer(tmp_path / "src")
    onnx_file = export_onnx(net, tok, tmp_path / "v3")
    assert onnx_file.exists() and (tmp_path / "v3" / ONNX_DIR / "tokenizer.json").exists()

    df = toy_frame(20)
    texts = df["text"].tolist()
    model = TransformerClassifier({"max_length": 16, "inference": {"threads": 1}})
    model.attach(tmp_path / "v3")
    raw = model.raw_scores(texts)
    assert raw.shape == (len(df), 3) and ((raw >= 0) & (raw <= 1)).all()
    # Le modèle ONNX int8 reste proche du réseau PyTorch d'origine.
    with torch.no_grad():
        enc = tok(texts, padding=True, truncation=True, max_length=16, return_tensors="pt")
        ref = torch.sigmoid(net(**enc).logits).numpy()
    assert np.abs(raw - ref).max() < 0.05
    # L'ordre des textes ne change pas les scores (lots regroupés par longueur).
    np.testing.assert_allclose(model.raw_scores(texts[::-1])[::-1], raw, rtol=1e-4, atol=1e-5)

    model.calibrate(texts, targets(df["label"]))
    joblib.dump(model, tmp_path / "v3" / MODEL_FILE)
    reloaded = load_classifier(tmp_path / "v3")
    assert reloaded.session is not None and reloaded.calibrator is not None
    np.testing.assert_allclose(reloaded.predict_matrix(texts), model.predict_matrix(texts))
    assert copy.deepcopy(model).session is None


class Attachable:
    version = "x"

    def __init__(self) -> None:
        self.folder: Path | None = None

    def attach(self, folder: Path) -> None:
        self.folder = folder

    def predict_scores(self, texts: list[str]) -> list[dict[str, float]]:
        return []


def test_load_classifier_accepts_file_or_folder(tmp_path: Path) -> None:
    joblib.dump(Attachable(), tmp_path / MODEL_FILE)
    assert load_classifier(tmp_path).folder == tmp_path
    assert load_classifier(tmp_path / MODEL_FILE).folder == tmp_path


def test_reference_copies_binary_score_to_every_category() -> None:
    ref = ReferenceClassifier("protectai/x", "rev")
    ref.attack_scores = lambda texts, batch_size=16: np.array([0.9, 0.1])  # type: ignore[method-assign]
    s = ref.predict_scores(["a", "b"])
    assert s[0] == pytest.approx(
        {"injection": 0.9, "jailbreak": 0.9, "extraction": 0.9, "normal": 0.1}
    )
    assert s[1]["normal"] == pytest.approx(0.9)


def report(recall: float, fbr: float, p95: float, fr: float | None = None) -> dict[str, Any]:
    frozen = {
        "recall": recall,
        "false_block_rate": fbr,
        "f1_macro": 0.9,
        "roc_auc": 0.99,
        "ece": 0.02,
        "latency_p50_ms": p95 / 2,
        "latency_p95_ms": p95,
    }
    test = {"recall_lang_en": recall, "false_block_rate": fbr}
    if fr is not None:
        test["recall_lang_fr"] = fr
    return {"frozen_test": frozen, "test": test, "n_frozen": 996, "n_test": 1200}


@pytest.mark.req("ENF-01")
@pytest.mark.req("ENF-02")
@pytest.mark.req("ENF-03")
def test_comparison_table_and_targets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(compare, "REPORTS", tmp_path)
    for fam, rep in {
        "v1": report(0.91, 0.0, 20.0, fr=0.5),
        "v3": report(0.97, 0.0, 140.0, fr=0.9),
        "reference": report(0.80, 0.05, 300.0),
    }.items():
        (tmp_path / fam).mkdir()
        (tmp_path / fam / "metrics.json").write_text(json.dumps(rep), encoding="utf-8")
    compare.main(["v1", "v2", "v3", "reference"])
    md = (tmp_path / "comparison.md").read_text(encoding="utf-8")
    lines = [line for line in md.splitlines() if line.startswith("| ")]
    assert len(lines) == 4  # en-tête + 3 modèles (v2 absent)
    assert lines[1].startswith("| v1 | 91,0 % | 0,0 %") and lines[1].endswith("| oui |")
    assert "| 50,0 % |" in lines[1] and "| — |" in lines[1]  # recall fr, darija absent
    assert lines[2].endswith("| non |")  # v3 : latence > 100 ms
    summary = json.loads((tmp_path / "comparison.json").read_text(encoding="utf-8"))
    assert {f: s["meets_targets"] for f, s in summary.items()} == {
        "v1": True,
        "v3": False,
        "reference": False,
    }
