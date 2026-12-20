"""Enveloppe MLflow `pyfunc` des classifieurs AegisLLM (importe mlflow : à charger à la demande)."""

from __future__ import annotations

from typing import Any

from mlflow.pyfunc import PythonModel


class AegisClassifierPyfunc(PythonModel):
    """Charge le classifieur joblib ; `predict` renvoie un DataFrame de scores par catégorie.

    L'API récupère l'objet Python d'origine avec `unwrap_python_model().model`
    pour appeler directement `predict_scores` (interface AttackClassifier).
    """

    def load_context(self, context: Any) -> None:
        import joblib

        self.model = joblib.load(context.artifacts["model"])

    def predict(self, context: Any, model_input: Any, params: Any = None) -> Any:
        import pandas as pd

        texts = model_input["text"].astype(str).tolist()
        return pd.DataFrame(self.model.predict_scores(texts))
