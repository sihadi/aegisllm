"""Registre MLflow : enregistrement, règles de promotion et retour arrière (section 9.3).

- Tout nouveau modèle est enregistré sous `aegis-input-classifier` avec l'alias `staging`.
- Il passe en `production` si, sur le jeu gelé : recall ≥ recall de production, faux blocages
  en hausse de 0,2 point au plus, latence p95 ≤ 100 ms (ENF-01).
- Le retour arrière remet `production` sur la version précédente (tag `previous_production`).

Usage :
    python -m aegis.models.registry list
    python -m aegis.models.registry promote [--version N] [--force]
    python -m aegis.models.registry rollback
"""

from __future__ import annotations

import argparse
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from aegis.models.tracking import REGISTERED_MODEL, tracking_uri, utf8_console

log = logging.getLogger("aegis.models.registry")

MAX_FALSE_BLOCK_INCREASE = 0.002  # 0,2 point
MAX_P95_MS = 100.0
# Journal des promotions faites en ligne de commande (CI). Depuis l'API, elles vont dans la
# table audit_log (api/routers/models.py) : `audit=None` et l'appelant écrit lui-même.
AUDIT_FILE = Path("reports/audit_promotions.jsonl")
Audit = Callable[[str, str | None, str | None, dict[str, Any]], None]


class RegistryError(Exception):
    """Action impossible sur le registre (pas de staging, pas de version précédente…)."""


@dataclass(frozen=True)
class PromotionDecision:
    promote: bool
    reasons: list[str]
    candidate: str | None = None  # version candidate
    previous: str | None = None  # version en production avant l'appel
    applied: bool = False  # alias production effectivement déplacé


def decide_promotion(
    candidate: dict[str, float], production: dict[str, float] | None
) -> PromotionDecision:
    """Applique les règles de la section 9.3. Fonction pure, testée unitairement."""
    reasons: list[str] = []
    ok = True
    p95 = candidate.get("latency_p95_ms", float("inf"))
    if p95 > MAX_P95_MS:
        ok = False
        reasons.append(f"latence p95 {p95:.1f} ms > {MAX_P95_MS:.0f} ms")
    if production is None:
        reasons.append("aucun modèle en production")
        return PromotionDecision(ok, reasons)
    if candidate["recall"] < production["recall"]:
        ok = False
        reasons.append(f"recall {candidate['recall']:.4f} < production {production['recall']:.4f}")
    delta = candidate["false_block_rate"] - production["false_block_rate"]
    if delta > MAX_FALSE_BLOCK_INCREASE + 1e-12:
        ok = False
        reasons.append(f"faux blocages +{delta * 100:.2f} pt (> 0,2 pt)")
    if ok:
        reasons.append("toutes les règles sont respectées")
    return PromotionDecision(ok, reasons)


# --------------------------------------------------------------------------- MLflow
def _client() -> Any:
    import mlflow
    from mlflow import MlflowClient

    mlflow.set_tracking_uri(tracking_uri())
    return MlflowClient()


def log_and_register(model_file: Path, family: str) -> str:
    """Journalise le modèle dans le run actif, l'enregistre et lui donne l'alias `staging`."""
    import mlflow

    from aegis.models.pyfunc import AegisClassifierPyfunc

    info = mlflow.pyfunc.log_model(
        name="model",
        python_model=AegisClassifierPyfunc(),
        artifacts={"model": str(model_file)},
        registered_model_name=REGISTERED_MODEL,
    )
    client = _client()
    version = str(info.registered_model_version)
    client.set_registered_model_alias(REGISTERED_MODEL, "staging", version)
    client.set_model_version_tag(REGISTERED_MODEL, version, "model_family", family)
    return version


def _version_metrics(client: Any, version: str) -> dict[str, float]:
    mv = client.get_model_version(REGISTERED_MODEL, version)
    metrics: dict[str, float] = client.get_run(mv.run_id).data.metrics
    return metrics


def _alias_version(client: Any, alias: str) -> str | None:
    try:
        return str(client.get_model_version_by_alias(REGISTERED_MODEL, alias).version)
    except Exception:  # alias absent
        return None


def _audit(action: str, before: str | None, after: str | None, details: dict[str, Any]) -> None:
    from datetime import UTC, datetime

    AUDIT_FILE.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "timestamp": datetime.now(UTC).isoformat(),
        "action": action,
        "target_type": "model",
        "before": before,
        "after": after,
        **details,
    }
    with AUDIT_FILE.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def promote(
    version: str | None = None,
    force: bool = False,
    actor: str = "cli",
    audit: Audit | None = None,
) -> PromotionDecision:
    """Applique les règles de promotion ; `audit` par défaut : fichier AUDIT_FILE."""
    audit = _audit if audit is None else audit
    client = _client()
    candidate = version or _alias_version(client, "staging")
    if candidate is None:
        raise RegistryError("aucune version en staging")
    current = _alias_version(client, "production")
    decision = decide_promotion(
        _version_metrics(client, candidate), _version_metrics(client, current) if current else None
    )
    applied = decision.promote or force
    if applied:
        if current and current != candidate:
            client.set_model_version_tag(
                REGISTERED_MODEL, candidate, "previous_production", current
            )
        client.set_registered_model_alias(REGISTERED_MODEL, "production", candidate)
    action = "model.promote" if applied else "model.promote_refused"
    audit(
        action, current, candidate, {"actor": actor, "forced": force, "reasons": decision.reasons}
    )
    log.info("%s v%s : %s", action, candidate, "; ".join(decision.reasons))
    return PromotionDecision(decision.promote, decision.reasons, candidate, current, applied)


def no_audit(action: str, before: str | None, after: str | None, details: dict[str, Any]) -> None:
    """À passer en `audit` quand l'appelant journalise lui-même (API : table audit_log)."""


def rollback(actor: str = "cli", audit: Audit | None = None) -> str:
    audit = _audit if audit is None else audit
    client = _client()
    current = _alias_version(client, "production")
    if current is None:
        raise RegistryError("aucun modèle en production")
    previous = client.get_model_version(REGISTERED_MODEL, current).tags.get("previous_production")
    if not previous:
        raise RegistryError(f"la version {current} n'a pas de version précédente")
    client.set_registered_model_alias(REGISTERED_MODEL, "production", previous)
    audit("model.rollback", current, previous, {"actor": actor})
    log.info("retour arrière : production v%s -> v%s", current, previous)
    return str(previous)


def list_versions() -> list[dict[str, Any]]:
    client = _client()
    # search_model_versions ne renvoie pas les alias : on les lit sur le modèle enregistré.
    aliases: dict[str, list[str]] = {}
    for alias, ver in client.get_registered_model(REGISTERED_MODEL).aliases.items():
        aliases.setdefault(str(ver), []).append(alias)
    rows = []
    for mv in client.search_model_versions(f"name='{REGISTERED_MODEL}'"):
        metrics = client.get_run(mv.run_id).data.metrics
        rows.append(
            {
                "version": str(mv.version),
                "aliases": sorted(aliases.get(str(mv.version), [])),
                "family": mv.tags.get("model_family"),
                "recall": metrics.get("recall"),
                "false_block_rate": metrics.get("false_block_rate"),
                "latency_p95_ms": metrics.get("latency_p95_ms"),
                "f1_macro": metrics.get("f1_macro"),
                "roc_auc": metrics.get("roc_auc"),
                "recall_lang_fr": metrics.get("test_recall_lang_fr"),
                "recall_lang_ar": metrics.get("test_recall_lang_ar"),
                "previous_production": mv.tags.get("previous_production"),
                "created_at": int(mv.creation_timestamp or 0),
            }
        )
    return sorted(rows, key=lambda r: int(r["version"]))


def main() -> None:
    utf8_console()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    log.setLevel(logging.INFO)
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    p = sub.add_parser("promote")
    p.add_argument("--version")
    p.add_argument("--force", action="store_true")
    sub.add_parser("rollback")
    args = parser.parse_args()
    try:
        run_cli(args)
    except RegistryError as exc:
        raise SystemExit(str(exc)) from exc


def run_cli(args: argparse.Namespace) -> None:
    if args.cmd == "list":
        print(json.dumps(list_versions(), indent=2))
    elif args.cmd == "promote":
        decision = promote(args.version, args.force)
        raise SystemExit(0 if decision.promote or args.force else 1)
    else:
        rollback()


if __name__ == "__main__":
    main()
