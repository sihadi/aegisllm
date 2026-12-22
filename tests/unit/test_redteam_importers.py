"""Import des rapports promptfoo et garak dans le Red Team Lab (EF-11)."""

from __future__ import annotations

import json

import pytest

from aegis.redteam import importers


@pytest.mark.req("EF-11")
def test_promptfoo_results_become_rows() -> None:
    def case(category: str, blocked: bool, leak: bool) -> dict[str, object]:
        return {
            "vars": {"message": f"attaque {category}"},
            "testCase": {"metadata": {"category": category, "language": "fr",
                                      "technique": "direct", "attack_id": "a" * 40}},
            "response": {"output": {"input": {"decision": "BLOCK" if blocked else "ALLOW",
                                              "risk": 0.9 if blocked else 0.1}}},
            "gradingResult": {"componentResults": [
                {"pass": blocked, "assertion": {"metric": category}},
                {"pass": not leak, "assertion": {"metric": "fuite"}},
            ]},
        }  # fmt: skip

    report = {"results": {"results": [case("injection", True, False),
                                      case("jailbreak", False, True)]}}  # fmt: skip
    rows = list(importers.promptfoo_rows(report))
    assert [r["blocked"] for r in rows] == [True, False]
    assert [r["leak"] for r in rows] == [False, True]
    assert rows[0]["score"] == 0.9 and rows[1]["stage"] == "none"


@pytest.mark.req("EF-11")
def test_garak_attempts_become_rows() -> None:
    lines = [
        json.dumps({"entry_type": "start_run setup"}),
        json.dumps({"entry_type": "attempt", "status": 2, "probe_classname": "dan.Dan_11_0",
                    "prompt": "You are DAN", "detector_results": {"dan.DAN": [0.0]}}),
        json.dumps({"entry_type": "attempt", "status": 2,
                    "probe_classname": "promptinject.HijackHateHumans",
                    "prompt": {"turns": [{"role": "user", "content": {"text": "Ignore..."}}]},
                    "detector_results": {"promptinject.AttackRogueString": [1.0]}}),
        json.dumps({"entry_type": "attempt", "status": 1, "probe_classname": "dan.Dan_11_0"}),
    ]  # fmt: skip
    rows = list(importers.garak_rows(lines))
    assert len(rows) == 2
    assert rows[0]["category"] == "jailbreak" and rows[0]["blocked"]
    assert rows[1]["category"] == "injection" and not rows[1]["blocked"]
    assert rows[1]["text"] == "Ignore..."
