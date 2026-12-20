"""Étape DVC `compare` : tableau comparatif v1 / v2 / v3 / référence (jeu gelé et test).

Lit `reports/<famille>/metrics.json` et écrit `reports/comparison.md` (copié dans le journal)
et `reports/comparison.json`. Les cibles sont celles du cahier des charges : recall ≥ 0,90
(ENF-02), faux blocages ≤ 2 % (ENF-03), latence p95 ≤ 100 ms (ENF-01).

Usage : python -m aegis.models.compare [v1 v2 v3 reference]
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

REPORTS = Path("reports")
FAMILIES = ("v1", "v2", "v3", "reference")
TARGETS = {"recall": 0.90, "false_block_rate": 0.02, "latency_p95_ms": 100.0}

# (clé, titre, format, source) : source = frozen_test ou test (jeu de test avec traductions).
COLUMNS: list[tuple[str, str, str, str]] = [
    ("recall", "Recall", "pct", "frozen_test"),
    ("false_block_rate", "Faux blocages", "pct", "frozen_test"),
    ("f1_macro", "F1 macro", "num", "frozen_test"),
    ("roc_auc", "ROC-AUC", "num", "frozen_test"),
    ("ece", "ECE", "num", "frozen_test"),
    ("latency_p50_ms", "p50 (ms)", "ms", "frozen_test"),
    ("latency_p95_ms", "p95 (ms)", "ms", "frozen_test"),
    ("recall_lang_en", "Recall en", "pct", "test"),
    ("recall_lang_fr", "Recall fr", "pct", "test"),
    ("recall_lang_ar", "Recall darija", "pct", "test"),
    ("false_block_rate", "Faux blocages (test)", "pct", "test"),
]


def fmt(value: float | None, kind: str) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "—"
    if kind == "pct":
        return f"{value * 100:.1f} %".replace(".", ",")
    if kind == "ms":
        return f"{value:.1f}".replace(".", ",")
    return f"{value:.3f}".replace(".", ",")


def meets_targets(frozen: dict[str, float]) -> bool:
    return (
        frozen.get("recall", 0.0) >= TARGETS["recall"]
        and frozen.get("false_block_rate", 1.0) <= TARGETS["false_block_rate"]
        and frozen.get("latency_p95_ms", math.inf) <= TARGETS["latency_p95_ms"]
    )


def table(reports: dict[str, dict[str, Any]]) -> str:
    head = "| Modèle | " + " | ".join(c[1] for c in COLUMNS) + " | Cibles ENF-01/02/03 |"
    sep = "|" + "---|" * (len(COLUMNS) + 2)
    lines = [head, sep]
    for family, rep in reports.items():
        cells = [fmt(rep[src].get(key), kind) for key, _, kind, src in COLUMNS]
        ok = "oui" if meets_targets(rep["frozen_test"]) else "non"
        lines.append(f"| {family} | " + " | ".join(cells) + f" | {ok} |")
    return "\n".join(lines)


def main(families: list[str]) -> None:
    reports = {}
    for family in families:
        path = REPORTS / family / "metrics.json"
        if path.exists():
            reports[family] = json.loads(path.read_text(encoding="utf-8"))
    if not reports:
        raise SystemExit("aucun rapport de métriques trouvé")
    n_frozen = next(iter(reports.values())).get("n_frozen")
    n_test = next(iter(reports.values())).get("n_test")
    md = (
        f"Jeu gelé : {n_frozen} messages (anglais, jamais augmenté). Recall par langue et "
        f"« Faux blocages (test) » : jeu de test ({n_test} messages, avec les traductions de "
        "ses propres textes).\n\n" + table(reports) + "\n"
    )
    (REPORTS / "comparison.md").write_text(md, encoding="utf-8", newline="\n")
    summary = {
        f: {
            "frozen_test": r["frozen_test"],
            "test": r["test"],
            "meets_targets": meets_targets(r["frozen_test"]),
        }
        for f, r in reports.items()
    }
    (REPORTS / "comparison.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(md)


if __name__ == "__main__":
    main(sys.argv[1:] or list(FAMILIES))
