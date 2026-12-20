"""Modèle de référence externe : `protectai/deberta-v3-base-prompt-injection-v2` (section 9.1).

Évalué seulement, sans entraînement ni calibration, pour situer nos modèles face à un modèle
public. Il est binaire (SAFE / INJECTION) : son score d'injection est recopié dans les trois
catégories, si bien que seules les métriques globales (recall, faux blocages, ROC-AUC, latence,
recall par langue) et le recall par catégorie ont un sens ; la précision par catégorie, non.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from aegis.models.base import CATEGORIES, scores_to_dicts


@dataclass
class ReferenceClassifier:
    name: str
    revision: str
    max_length: int = 512
    version: str = "reference"
    tokenizer: Any = field(default=None, repr=False)
    net: Any = field(default=None, repr=False)
    attack_index: int = 1

    def load(self) -> ReferenceClassifier:
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        self.tokenizer = AutoTokenizer.from_pretrained(self.name, revision=self.revision)
        self.net = AutoModelForSequenceClassification.from_pretrained(
            self.name, revision=self.revision
        ).eval()
        labels = {v.upper(): int(k) for k, v in self.net.config.id2label.items()}
        self.attack_index = labels.get("INJECTION", 1)
        return self

    def attack_scores(self, texts: list[str], batch_size: int = 16) -> np.ndarray:
        import torch

        out = np.zeros(len(texts), dtype=np.float32)
        order = np.argsort([len(t) for t in texts], kind="stable")
        with torch.inference_mode():
            for i in range(0, len(order), batch_size):
                idx = order[i : i + batch_size]
                enc = self.tokenizer(
                    [texts[j] for j in idx],
                    truncation=True,
                    max_length=self.max_length,
                    padding=True,
                    return_tensors="pt",
                )
                probs = torch.softmax(self.net(**enc).logits, dim=-1)[:, self.attack_index]
                out[idx] = probs.numpy()
        return out

    def predict_scores(self, texts: list[str]) -> list[dict[str, float]]:
        score = self.attack_scores(texts)
        return scores_to_dicts(np.repeat(score[:, None], len(CATEGORIES), axis=1))
