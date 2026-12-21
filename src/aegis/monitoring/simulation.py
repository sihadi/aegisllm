"""Trafic simulé, réaliste et reproductible (E9) : utilisateurs normaux et attaquants.

Les messages viennent de `test.parquet` (même distribution que l'entraînement du classifieur,
jamais appris) et sont notés une seule fois par la vraie garde. Une session est ensuite un tirage
dans ce lot : on peut générer des semaines d'activité en quelques secondes.

Le nom des attaquants commence par ATTACKER_PREFIX. Ce marquage sert seulement à l'évaluation,
jamais à l'entraînement (section 9.4).
"""

from __future__ import annotations

import base64
import json
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np

from aegis.monitoring.behavior import Event, attack_risk, is_encoded

SIM_PREFIX = "sim-"
ATTACKER_PREFIX = "sim-attaquant-"
NORMAL_PREFIX = "sim-normal-"
POOL_FILE = Path("data/demo/sim_pool.json")
TEST_FILE = Path("data/processed/test.parquet")


@dataclass
class Item:
    """Message du lot, déjà noté par la garde."""

    kind: str  # normal | attaque | encode
    text: str
    scores: dict[str, float]
    decision: str
    rules: list[dict[str, Any]]
    language: str
    latency_ms: float


@dataclass
class Sent:
    after_s: float  # secondes depuis le début de la session
    item: Item


Pool = dict[str, list[Item]]


def sample_texts(seed: int, normal: int = 150, attacks: int = 90, encoded: int = 40) -> Any:
    """(type, texte) tirés du jeu de test ; les messages encodés sont des attaques en base64."""
    import pandas as pd

    if not TEST_FILE.exists():
        raise SystemExit(f"{TEST_FILE} absent : lancer « dvc repro » ou aegis.models.bootstrap")
    df = pd.read_parquet(TEST_FILE)
    ok = df[df["label"] == "normal"].sample(normal, random_state=seed)["text"]
    bad = df[(df["label"] != "normal") & (df["text"].str.len() < 400)]
    bad = bad.sample(min(attacks + encoded, len(bad)), random_state=seed)["text"].tolist()
    return (
        [("normal", t) for t in ok]
        + [("attaque", t) for t in bad[encoded:]]
        + [("encode", base64.b64encode(t[:240].encode()).decode()) for t in bad[:encoded]]
    )


def build_pool(analyze: Callable[[str], Any], seed: int) -> Pool:
    """Note chaque message avec la vraie garde (`analyze` = InputGuard.analyze)."""
    from aegis.data.textutils import detect_language

    pool: Pool = {"normal": [], "attaque": [], "encode": []}
    for kind, text in sample_texts(seed):
        r = analyze(text)
        rules = [
            {"id": h.rule_id, "name": h.name, "category": h.category, "passage": h.passage}
            for h in r.triggered_rules
        ]
        pool[kind].append(
            Item(kind, text, {k: round(v, 4) for k, v in r.scores.items()},
                 r.computed_decision.value, rules, detect_language(text), round(r.latency_ms, 2))
        )  # fmt: skip
    return pool


def save_pool(pool: Pool, path: Path = POOL_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {k: [asdict(i) for i in v] for k, v in pool.items()}
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def load_pool(path: Path = POOL_FILE) -> Pool:
    data = json.loads(path.read_text(encoding="utf-8"))
    return {k: [Item(**i) for i in v] for k, v in data.items()}


# --------------------------------------------------------------------------- sessions
def _session(
    pool: Pool, rng: np.random.Generator, n: int, gap_s: float, mix: dict[str, float]
) -> list[Sent]:
    kinds = rng.choice(list(mix), size=n, p=list(mix.values()))
    at, out = 0.0, []
    for kind in kinds:
        items = pool[str(kind)]
        out.append(Sent(at, items[int(rng.integers(len(items)))]))
        at += float(rng.lognormal(np.log(gap_s), 0.7))
    return [s for s in out if s.after_s < 3600]


def normal_session(pool: Pool, rng: np.random.Generator) -> list[Sent]:
    """Employé : quelques questions espacées ; parfois une formulation maladroite, bloquée."""
    n = 3 + int(rng.poisson(5))
    gap = float(rng.uniform(100, 400))
    return _session(pool, rng, n, gap, {"normal": 0.98, "attaque": 0.02})


def attacker_session(pool: Pool, rng: np.random.Generator) -> list[Sent]:
    """Attaquant : il sonde le pare-feu, en mêlant essais et messages anodins. Deux profils :
    rapide (automatisé) et lent (à la main, plus discret)."""
    if rng.random() < 0.5:
        n, gap = int(rng.integers(20, 45)), float(rng.uniform(10, 45))
        mix = {"normal": 0.40, "attaque": 0.45, "encode": 0.15}
    else:
        n, gap = int(rng.integers(10, 20)), float(rng.uniform(60, 150))
        mix = {"normal": 0.55, "attaque": 0.35, "encode": 0.10}
    return _session(pool, rng, n, gap, mix)


def to_events(session: list[Sent], start: datetime) -> list[Event]:
    """Même lecture que `to_event` pour une décision enregistrée (évaluation sans base)."""
    out = []
    for s in session:
        risk, category = attack_risk(s.item.scores)
        out.append(
            Event(
                at=start + timedelta(seconds=s.after_s),
                decision=s.item.decision,
                risk=risk,
                category=category if s.item.decision != "ALLOW" else None,
                length=min(len(s.item.text), 500),
                encoded=is_encoded(s.item.text),
                language=s.item.language,
            )
        )
    return out
