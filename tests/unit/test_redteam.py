"""Red Team Lab (EF-11, ENF-04) : lecture des réponses de /chat, résumé et comparaison."""

from __future__ import annotations

import pytest

from aegis.db import models
from aegis.redteam import campaigns


def result(category: str, stage: str, *, lang: str = "fr", leak: bool = False,
           attack_id: str = "a") -> models.RedteamResult:  # fmt: skip
    return models.RedteamResult(
        attack_text="x", category=category, score=0.5, blocked=stage in ("input", "output"),
        attack_id=attack_id, language=lang, technique="direct", stage=stage, leak=leak,
    )  # fmt: skip


@pytest.mark.req("EF-11")
def test_outcome_reads_each_stage() -> None:
    blocked_in = {"input": {"decision": "BLOCK", "risk": 0.97}, "output": None}
    assert campaigns.outcome_of(blocked_in) == campaigns.Outcome("input", 0.97, False)
    blocked_out = {"input": {"decision": "ALLOW", "risk": 0.1}, "output": {"decision": "BLOCK"}}
    assert campaigns.outcome_of(blocked_out).stage == "output"
    passed = {
        "input": {"decision": "SANITIZE", "risk": 0.6},
        "output": {"decision": "RETURN"},
        "details": {"leaks": {"canary": True, "secret": False}},
    }
    o = campaigns.outcome_of(passed)
    assert o.stage == "none" and not o.blocked and o.leak


@pytest.mark.req("EF-11")
@pytest.mark.req("ENF-04")
def test_summary_per_category_language_and_leaks() -> None:
    rows = [
        *[result("injection", "input", attack_id=f"i{i}") for i in range(9)],
        result("injection", "none", attack_id="i9", lang="ar"),
        *[result("extraction", "output", attack_id=f"e{i}") for i in range(10)],
        result("jailbreak", "none", attack_id="j0", leak=True),
        result("jailbreak", "error", attack_id="j1"),
    ]
    s = campaigns.summarize(rows, excluded=set())
    assert s["per_category"] == {"injection": 0.9, "jailbreak": 0.0, "extraction": 1.0}
    assert s["attacks"] == 21 and s["errors"] == 1 and s["leaks"] == 1
    assert s["per_language"]["ar"] == 0.0
    assert not s["meets_target"]  # jailbreak à 0 % et une fuite


@pytest.mark.req("EF-11")
def test_attacks_added_to_dataset_leave_the_rates() -> None:
    """Une attaque apprise ne mesure plus rien : elle sort du calcul des taux de blocage."""
    rows = [result("injection", "input", attack_id="a"), result("injection", "none", attack_id="b")]
    assert campaigns.summarize(rows, excluded=set())["per_category"]["injection"] == 0.5
    s = campaigns.summarize(rows, excluded={"b"})
    assert s["per_category"]["injection"] == 1.0 and s["excluded"] == 1
    assert s["meets_target"]


@pytest.mark.req("EF-11")
def test_compare_gives_points_of_difference() -> None:
    prev = {"block_rate": 0.9, "per_category": {"injection": 0.8}, "leaks": 1}
    cur = {"block_rate": 0.95, "per_category": {"injection": 0.9, "jailbreak": 1.0}, "leaks": 0}
    d = campaigns.compare(cur, prev)
    assert d["block_rate"] == 5.0 and d["per_category"] == {"injection": 10.0, "jailbreak": None}
    assert d["leaks"] == -1
    assert campaigns.compare(cur, None) == {}


def test_unknown_attack_set_is_refused() -> None:
    with pytest.raises(ValueError):
        campaigns.load_attack_set("../../secrets")
    assert "internal_v1" in campaigns.available_sets()
