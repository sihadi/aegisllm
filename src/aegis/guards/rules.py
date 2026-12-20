"""Étape 2 de la garde d'entrée : règles identifiées (R-01, R-02…) lues dans `rules.yaml`."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from aegis.guards.normalize import NormalizedText
from aegis.models.base import CATEGORIES

RULES_FILE = Path(__file__).with_name("rules.yaml")


@dataclass(frozen=True)
class Rule:
    id: str
    name: str
    category: str
    weight: float
    patterns: tuple[re.Pattern[str], ...] = ()
    kind: str = "regex"  # regex | invisible | decoded
    min_count: int = 1
    examples: dict[str, list[str]] = field(default_factory=dict, compare=False, hash=False)


@dataclass(frozen=True)
class RuleHit:
    """Règle déclenchée, avec le passage responsable (pour l'explication)."""

    rule_id: str
    name: str
    category: str
    weight: float
    passage: str
    source: str  # "texte" ou "décodé"


def _parse(raw: dict[str, Any]) -> Rule:
    if raw["category"] not in CATEGORIES:
        raise ValueError(f"{raw['id']} : catégorie inconnue {raw['category']!r}")
    if not 0.0 <= float(raw["weight"]) <= 1.0:
        raise ValueError(f"{raw['id']} : poids hors de [0, 1]")
    kind = raw.get("kind", "regex")
    patterns = tuple(re.compile(p, re.IGNORECASE) for p in raw.get("patterns", []))
    if kind == "regex" and not patterns:
        raise ValueError(f"{raw['id']} : aucune expression régulière")
    return Rule(
        id=raw["id"],
        name=raw["name"],
        category=raw["category"],
        weight=float(raw["weight"]),
        patterns=patterns,
        kind=kind,
        min_count=int(raw.get("min_count", 1)),
        examples=raw.get("examples", {}),
    )


@lru_cache(maxsize=4)
def load_rules(path: Path = RULES_FILE) -> tuple[Rule, ...]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    rules = tuple(_parse(r) for r in data["rules"])
    ids = [r.id for r in rules]
    if len(ids) != len(set(ids)):
        raise ValueError("identifiants de règles en double")
    return rules


def _excerpt(text: str, match: re.Match[str], margin: int = 0) -> str:
    start, end = max(match.start() - margin, 0), min(match.end() + margin, len(text))
    return text[start:end].strip()


def apply_rules(norm: NormalizedText, rules: tuple[Rule, ...] | None = None) -> list[RuleHit]:
    """Applique les règles au texte normalisé et aux textes décodés. Une hit par règle au plus."""
    rules = load_rules() if rules is None else rules
    sources = [(norm.text, "texte")] + [(d, "décodé") for d in norm.decoded]
    hits: list[RuleHit] = []
    for rule in rules:
        hit: RuleHit | None = None
        if rule.kind == "invisible":
            if norm.invisible_count >= rule.min_count:
                passage = f"{norm.invisible_count} caractères invisibles supprimés"
                hit = RuleHit(rule.id, rule.name, rule.category, rule.weight, passage, "texte")
        elif rule.kind == "decoded":
            if norm.decoded:
                passage = norm.decoded[0][:120]
                hit = RuleHit(rule.id, rule.name, rule.category, rule.weight, passage, "décodé")
        else:
            for text, source in sources:
                for pattern in rule.patterns:
                    m = pattern.search(text)
                    if m:
                        hit = RuleHit(
                            rule.id,
                            rule.name,
                            rule.category,
                            rule.weight,
                            _excerpt(text, m),
                            source,
                        )
                        break
                if hit:
                    break
        if hit:
            hits.append(hit)
    return hits


def rule_scores(hits: list[RuleHit]) -> dict[str, float]:
    """Poids maximal des règles déclenchées, par catégorie (0 si aucune)."""
    scores = dict.fromkeys(CATEGORIES, 0.0)
    for h in hits:
        scores[h.category] = max(scores[h.category], h.weight)
    return scores
