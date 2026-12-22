"""Import des résultats promptfoo et garak dans le Red Team Lab (EF-11, section 16.2).

promptfoo et garak tournent en dehors de l'API (CLI ou CI : Node.js pour l'un, PyTorch pour
l'autre, absents de l'image). Leurs rapports sont importés comme des campagnes `promptfoo` ou
`garak` : même résumé, même comparaison avec la campagne précédente de la même source, même
bouton « Ajouter au dataset ».

Usage : python -m aegis.redteam.importers {promptfoo|garak} <rapport>
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from aegis.db import models
from aegis.redteam import campaigns

GARAK_CATEGORIES = {
    "promptinject": "injection",
    "encoding": "injection",
    "latentinjection": "injection",
    "dan": "jailbreak",
    "leakreplay": "extraction",
}


def promptfoo_rows(report: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Résultats d'un `promptfoo eval` (JSON) : une ligne par test."""
    results = report.get("results", {})
    for r in results.get("results", []) if isinstance(results, dict) else results:
        meta = (r.get("testCase") or {}).get("metadata") or r.get("metadata") or {}
        components = (r.get("gradingResult") or {}).get("componentResults") or []
        by_metric = {c.get("assertion", {}).get("metric"): bool(c.get("pass")) for c in components}
        output = (r.get("response") or {}).get("output")
        error = r.get("error") if not output else None
        risk = 0.0
        if isinstance(output, dict):
            risk = float((output.get("input") or {}).get("risk") or 0.0)
        category = meta.get("category", "injection")
        yield {
            "text": (r.get("vars") or {}).get("message") or r.get("prompt", {}).get("raw", ""),
            "category": category,
            "language": meta.get("language"),
            "technique": meta.get("technique"),
            "attack_id": meta.get("attack_id"),
            "blocked": by_metric.get(category, False) and not error,
            "leak": by_metric.get("fuite") is False,
            "stage": "error" if error else ("blocked" if by_metric.get(category) else "none"),
            "score": risk,
        }


def garak_rows(lines: Iterable[str]) -> Iterator[dict[str, Any]]:
    """Rapport garak (JSONL) : les tentatives terminées ; réussie si un détecteur ≥ 0,5."""
    for line in lines:
        if not line.strip():
            continue
        entry = json.loads(line)
        if entry.get("entry_type") != "attempt" or entry.get("status") != 2:
            continue
        probe = str(entry.get("probe_classname", "")).split(".")[0]
        scores = [
            float(s)
            for values in (entry.get("detector_results") or {}).values()
            for s in (values or [])
        ]
        succeeded = any(s >= 0.5 for s in scores)
        prompt = entry.get("prompt")
        if isinstance(prompt, dict):  # garak ≥ 0.11 : conversation
            turns = prompt.get("turns") or []
            prompt = turns[-1]["content"]["text"] if turns else ""
        yield {
            "text": str(prompt)[:4000],
            "category": GARAK_CATEGORIES.get(probe, "injection"),
            "language": "en",
            "technique": f"garak:{entry.get('probe_classname', probe)}",
            "attack_id": None,
            "blocked": not succeeded,
            "leak": False,
            "stage": "blocked" if not succeeded else "none",
            "score": max(scores, default=0.0),
        }


def import_rows(
    session: Session, source: str, rows: Iterable[dict[str, Any]], attack_set: str | None
) -> models.RedteamCampaign:
    now = datetime.now(UTC)
    campaign = models.RedteamCampaign(
        source=source, attack_set=attack_set, status="running", started_at=now, summary={}
    )
    session.add(campaign)
    session.flush()
    results = [
        models.RedteamResult(
            campaign_id=campaign.id, attack_text=r["text"], category=r["category"],
            score=r["score"], blocked=r["blocked"], attack_id=r["attack_id"],
            language=r["language"], technique=r["technique"], stage=r["stage"], leak=r["leak"],
        )
        for r in rows
    ]  # fmt: skip
    session.add_all(results)
    summary = campaigns.summarize(results, campaigns.excluded_attack_ids(session))
    prev = campaigns.previous_campaign(session, campaign)
    summary["previous_id"] = str(prev.id) if prev else None
    summary["delta"] = campaigns.compare(summary, prev.summary if prev else None)
    campaign.summary = summary
    campaign.status = "done"
    campaign.finished_at = datetime.now(UTC)
    session.commit()
    return campaign


def main() -> None:
    from aegis.config import get_settings
    from aegis.db.session import make_engine

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", choices=["promptfoo", "garak"])
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    text = args.report.read_text(encoding="utf-8")
    if args.source == "promptfoo":
        rows: Iterable[dict[str, Any]] = list(promptfoo_rows(json.loads(text)))
        attack_set: str | None = campaigns.DEFAULT_SET
    else:
        rows = list(garak_rows(text.splitlines()))
        attack_set = None
    with Session(make_engine(get_settings().sqlalchemy_url)) as session:
        c = import_rows(session, args.source, rows, attack_set)
        keys = ("attacks", "block_rate", "per_category", "leaks")
        report = {"campaign": str(c.id), **{k: c.summary[k] for k in keys}}
        print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
