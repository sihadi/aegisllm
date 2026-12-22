"""Étape DVC `train_v3` : DistilBERT multilingue fine-tuné, tête multi-label (sigmoïde).

- Base : `distilbert-base-multilingual-cased` (révision figée dans params.yaml).
- Tête : 3 sorties sigmoïdes (injection, jailbreak, extraction) ; `normal` = aucune activée.
- Entraînement sur CPU (ADR 0008) :
  - la table d'embeddings (92 M des 135 M paramètres) est figée : l'optimiseur ne garde des
    états que pour le reste, ce qui tient dans la mémoire disponible ;
  - lots regroupés par longueur (peu de remplissage), longueur max 256 tokens ;
  - perte BCE avec poids positifs par catégorie (classes déséquilibrées) ;
  - la meilleure époque sur val (perte) est gardée.
- Inférence : export ONNX puis quantification dynamique int8 (ONNX Runtime), sur CPU. Le modèle
  servi (`models/v3/onnx/`) ne contient que ce fichier et le tokenizer ; les poids fp32 restent
  dans `models/v3_weights/` (DVC), hors du registre. La calibration isotonique est faite avec le
  modèle ONNX quantifié, pour que les scores servis soient bien ceux qui sont calibrés.
- Deux étapes DVC : `train_v3` (fine-tuning et export, ~1 h sur CPU) puis `calibrate_v3`
  (réglages d'inférence et calibration, quelques minutes). Changer la longueur lue à
  l'inférence ne relance donc pas l'entraînement.
- Inférence limitée aux `inference.max_length` premiers tokens (64) : sur le CPU de
  développement, un token coûte ~1 ms ; au-delà, la latence p95 dépasse 100 ms (ENF-01,
  ADR 0008). Le texte complet reste analysé par les règles de la garde.

Usage :
    python -m aegis.models.train_v3            # entraînement et export ONNX
    python -m aegis.models.train_v3 calibrate  # réglages d'inférence et calibration
"""

from __future__ import annotations

import json
import logging
import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from aegis.data.textutils import load_params
from aegis.models.base import CATEGORIES, MODEL_FILE, scores_to_dicts, targets
from aegis.models.calibrate import IsotonicCalibrator

log = logging.getLogger("aegis.models.train_v3")
OUT_DIR = Path("models/v3")
WEIGHTS_OUT = Path("models/v3_weights")
PROCESSED = Path("data/processed")
ONNX_DIR = "onnx"
ONNX_FILE = "model.onnx"


SMALL_REQUEST = 4


def length_batches(lengths: list[int], batch_size: int, seed: int | None) -> list[list[int]]:
    """Lots d'indices de longueurs voisines ; ordre des lots mélangé si `seed` est donné."""
    order = np.argsort(np.asarray(lengths), kind="stable")
    batches = [order[i : i + batch_size].tolist() for i in range(0, len(order), batch_size)]
    if seed is not None:
        np.random.default_rng(seed).shuffle(batches)
    return batches


@dataclass
class TransformerClassifier:
    """Classifieur v3 : DistilBERT fine-tuné exporté en ONNX int8, sorties sigmoïdes."""

    params: dict[str, Any]
    version: str = "v3"
    calibrator: IsotonicCalibrator | None = None
    tokenizer: Any = field(default=None, repr=False)
    session: Any = field(default=None, repr=False)

    def __getstate__(self) -> dict[str, Any]:
        state = self.__dict__.copy()
        state["tokenizer"] = None
        state["session"] = None
        return state

    def attach(self, folder: Path) -> None:
        """Charge le tokenizer et le modèle ONNX rangés dans `<dossier>/onnx/`."""
        import onnxruntime as ort
        from transformers import AutoTokenizer

        path = Path(folder) / ONNX_DIR
        # dossier local du modèle exporté : aucun téléchargement, pas de révision à figer
        self.tokenizer = AutoTokenizer.from_pretrained(str(path))  # nosec B615
        options = ort.SessionOptions()
        options.intra_op_num_threads = int(self.inference.get("threads", 2))
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(
            str(path / ONNX_FILE), sess_options=options, providers=["CPUExecutionProvider"]
        )

    def raw_scores(self, texts: list[str], batch_size: int = 32) -> np.ndarray:
        if self.session is None or self.tokenizer is None:
            raise RuntimeError("modèle v3 non chargé")
        out = np.zeros((len(texts), len(CATEGORIES)), dtype=np.float32)
        # Quelques textes (garde d'entrée : message + conversation) : un par un, sans
        # padding inutile ; en évaluation, des lots triés par longueur.
        if len(texts) <= SMALL_REQUEST:
            batch_size = 1
        for idx in length_batches([len(t) for t in texts], batch_size, seed=None):
            enc = self.tokenizer(
                [texts[i] for i in idx],
                truncation=True,
                max_length=int(self.inference.get("max_length", self.params["max_length"])),
                padding=True,
                return_tensors="np",
            )
            feeds = {
                "input_ids": enc["input_ids"].astype(np.int64),
                "attention_mask": enc["attention_mask"].astype(np.int64),
            }
            logits = self.session.run(["logits"], feeds)[0]
            out[idx] = 1.0 / (1.0 + np.exp(-logits))
        return out

    @property
    def inference(self) -> dict[str, Any]:
        """Réglages d'inférence (longueur lue, threads) ; par défaut ceux de l'entraînement."""
        value: dict[str, Any] = self.params.get("inference", {})
        return value

    def calibrate(self, texts: list[str], y: np.ndarray) -> TransformerClassifier:
        self.calibrator = IsotonicCalibrator().fit(self.raw_scores(texts), y)
        return self

    def predict_matrix(self, texts: list[str]) -> np.ndarray:
        raw = self.raw_scores(texts)
        return self.calibrator.transform(raw) if self.calibrator else raw

    def predict_scores(self, texts: list[str]) -> list[dict[str, float]]:
        return scores_to_dicts(self.predict_matrix(texts))


def export_onnx(net: Any, tokenizer: Any, folder: Path, opset: int = 17) -> Path:
    """Exporte le réseau en ONNX, le quantifie en int8 et range le tokenizer à côté."""
    import tempfile

    import torch
    from onnxruntime.quantization import QuantType, quantize_dynamic

    class Logits(torch.nn.Module):
        def __init__(self, inner: Any) -> None:
            super().__init__()
            self.inner = inner

        def forward(self, input_ids: Any, attention_mask: Any) -> Any:
            return self.inner(input_ids=input_ids, attention_mask=attention_mask).logits

    target = Path(folder) / ONNX_DIR
    target.mkdir(parents=True, exist_ok=True)
    net.eval()
    sample = tokenizer(["exemple de message", "autre"], padding=True, return_tensors="pt")
    axes = {0: "batch", 1: "tokens"}
    with tempfile.TemporaryDirectory() as tmp:
        fp32 = Path(tmp) / "fp32.onnx"
        # Exportateur TorchScript (dynamo=False) : le nouvel exportateur demande onnxscript.
        torch.onnx.export(
            Logits(net),
            (sample["input_ids"], sample["attention_mask"]),
            str(fp32),
            input_names=["input_ids", "attention_mask"],
            output_names=["logits"],
            dynamic_axes={"input_ids": axes, "attention_mask": axes, "logits": {0: "batch"}},
            opset_version=opset,
            dynamo=False,
        )
        quantize_dynamic(str(fp32), str(target / ONNX_FILE), weight_type=QuantType.QInt8)
    tokenizer.save_pretrained(str(target))
    return target / ONNX_FILE


def fine_tune(
    train: pd.DataFrame, val: pd.DataFrame, p: dict[str, Any], seed: int
) -> tuple[Any, Any, list[dict[str, float]]]:
    """Fine-tuning ; renvoie (tokenizer, réseau fp32 de la meilleure époque, historique)."""
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    torch.manual_seed(seed)
    base = p["base"]
    tok = AutoTokenizer.from_pretrained(base["name"], revision=base["revision"])
    net = AutoModelForSequenceClassification.from_pretrained(
        base["name"],
        revision=base["revision"],
        num_labels=len(CATEGORIES),
        problem_type="multi_label_classification",
    )
    if p["freeze_embeddings"]:
        for param in net.base_model.embeddings.word_embeddings.parameters():
            param.requires_grad = False
    trainable = [q for q in net.parameters() if q.requires_grad]
    log.info(
        "paramètres entraînables : %.1f M sur %.1f M",
        sum(q.numel() for q in trainable) / 1e6,
        sum(q.numel() for q in net.parameters()) / 1e6,
    )

    def encode(df: pd.DataFrame) -> tuple[list[list[int]], np.ndarray]:
        ids = tok(df["text"].tolist(), truncation=True, max_length=p["max_length"])["input_ids"]
        return ids, targets(df["label"]).astype(np.float32)

    x_tr, y_tr = encode(train)
    x_va, y_va = encode(val)
    pos = y_tr.sum(axis=0)
    pos_weight = torch.tensor((len(y_tr) - pos) / np.maximum(pos, 1), dtype=torch.float32)
    loss_fn = torch.nn.BCEWithLogitsLoss(pos_weight=pos_weight)
    opt = torch.optim.AdamW(trainable, lr=p["learning_rate"], weight_decay=0.01)
    steps = p["epochs"] * math.ceil(len(x_tr) / p["batch_size"])
    sched = torch.optim.lr_scheduler.LambdaLR(
        opt, lambda s: min(1.0, (s + 1) / (0.06 * steps)) * max(0.0, 1 - s / steps)
    )

    def collate(ids: list[list[int]], idx: list[int]) -> dict[str, Any]:
        batch = tok.pad({"input_ids": [ids[i] for i in idx]}, return_tensors="pt")
        return {"input_ids": batch["input_ids"], "attention_mask": batch["attention_mask"]}

    def val_loss() -> float:
        net.eval()
        total, n = 0.0, 0
        with torch.inference_mode():
            for idx in length_batches([len(s) for s in x_va], 64, seed=None):
                logits = net(**collate(x_va, idx)).logits
                total += float(loss_fn(logits, torch.from_numpy(y_va[idx]))) * len(idx)
                n += len(idx)
        return total / n

    history: list[dict[str, float]] = []
    best_loss, best_state = float("inf"), None
    for epoch in range(p["epochs"]):
        net.train()
        start, running = time.monotonic(), 0.0
        batches = length_batches([len(s) for s in x_tr], p["batch_size"], seed=seed + epoch)
        for b, idx in enumerate(batches, 1):
            logits = net(**collate(x_tr, idx)).logits
            loss = loss_fn(logits, torch.from_numpy(y_tr[idx]))
            loss.backward()
            torch.nn.utils.clip_grad_norm_(trainable, 1.0)
            opt.step()
            sched.step()
            opt.zero_grad(set_to_none=True)
            running += float(loss)
            if b % 50 == 0:
                log.info(
                    "époque %d lot %d/%d perte %.4f (%.0f s)",
                    epoch + 1,
                    b,
                    len(batches),
                    running / b,
                    time.monotonic() - start,
                )
        vl = val_loss()
        history.append(
            {
                "epoch": epoch + 1,
                "train_loss": running / len(batches),
                "val_loss": vl,
                "seconds": time.monotonic() - start,
            }
        )
        log.info("époque %d : %s", epoch + 1, history[-1])
        if vl < best_loss:
            best_loss = vl
            best_state = {k: v.detach().clone() for k, v in net.state_dict().items()}
    if best_state is not None:
        net.load_state_dict(best_state)
    net.eval()
    return tok, net, history


def main() -> None:
    import mlflow
    import torch

    from aegis.models.tracking import EXPERIMENT, mandatory_tags, tracking_uri, utf8_console

    utf8_console()
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    log.setLevel(logging.INFO)
    params = load_params()
    seed = int(params["seed"])
    p = params["models"]["v3"]
    torch.set_num_threads(p["train_threads"])
    train = pd.read_parquet(PROCESSED / "train.parquet")
    val = pd.read_parquet(PROCESSED / "val.parquet")

    mlflow.set_tracking_uri(tracking_uri())
    mlflow.set_experiment(EXPERIMENT)
    with mlflow.start_run(run_name="v3-distilbert-multilingual") as run:
        mlflow.set_tags(mandatory_tags("v3", etape="E7"))
        mlflow.log_params({f"v3.base.{k}": v for k, v in p["base"].items()})
        mlflow.log_params({f"v3.{k}": v for k, v in p.items() if k not in ("base", "inference")})
        mlflow.log_params({"seed": seed, "n_train": len(train), "n_val": len(val)})

        tok, net, history = fine_tune(train, val, p, seed)
        for h in history:
            mlflow.log_metrics(
                {"train_loss": h["train_loss"], "val_loss": h["val_loss"]}, step=int(h["epoch"])
            )
        WEIGHTS_OUT.mkdir(parents=True, exist_ok=True)
        net.save_pretrained(str(WEIGHTS_OUT))
        tok.save_pretrained(str(WEIGHTS_OUT))
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        onnx_path = export_onnx(net, tok, OUT_DIR)
        log.info("ONNX int8 : %.0f Mo", onnx_path.stat().st_size / 1e6)
        (OUT_DIR / "history.json").write_text(
            json.dumps(history, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        (OUT_DIR / "train_run.json").write_text(
            json.dumps({"run_id": run.info.run_id, "model_family": "v3"}, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        log.info("v3 entraîné (run %s) -> %s", run.info.run_id, OUT_DIR)


def calibrate_main() -> None:
    """Étape `calibrate_v3` : réglages d'inférence, calibration sur val, `model.joblib`."""
    import joblib
    import mlflow

    from aegis.models.tracking import tracking_uri, utf8_console

    utf8_console()
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    log.setLevel(logging.INFO)
    p = load_params()["models"]["v3"]
    val = pd.read_parquet(PROCESSED / "val.parquet")
    run_id = json.loads((OUT_DIR / "train_run.json").read_text(encoding="utf-8"))["run_id"]

    model = TransformerClassifier(p)
    model.attach(OUT_DIR)  # modèle ONNX quantifié, comme en production
    model.calibrate(val["text"].tolist(), targets(val["label"]))
    joblib.dump(model, OUT_DIR / MODEL_FILE)
    mlflow.set_tracking_uri(tracking_uri())
    with mlflow.start_run(run_id=run_id):
        mlflow.log_params({f"v3.inference.{k}": v for k, v in p["inference"].items()})
    (OUT_DIR / "run.json").write_text(
        json.dumps({"run_id": run_id, "model_family": "v3"}, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    log.info("v3 calibré (inférence %s) -> %s", p["inference"], OUT_DIR / MODEL_FILE)


if __name__ == "__main__":
    import sys

    from aegis.models import train_v3

    train_v3.calibrate_main() if sys.argv[1:] == ["calibrate"] else train_v3.main()
