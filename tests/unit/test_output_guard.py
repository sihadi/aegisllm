"""Garde de sortie : RETURN, MASK, BLOCK et modes de panne (EF-06, ENF-05)."""

from __future__ import annotations

import base64

import pytest

from aegis.guards.decision import OutputDecision
from aegis.guards.output_guard import ERROR_MESSAGE, LEAK_MESSAGE, OutputGuard
from aegis.guards.pii import PiiMatch, rule_based_names
from aegis.policies.schemas import FailMode, Policy, Protections, default_policy

CANARY = "AEGIS-K7Q2M9XZ"


def broken_names(text: str) -> list[PiiMatch]:
    raise RuntimeError("détecteur de noms en panne")


def og(policy: Policy | None = None, names: object = rule_based_names) -> OutputGuard:
    return OutputGuard(CANARY, policy or default_policy(), names=names)  # type: ignore[arg-type]


@pytest.mark.req("EF-06")
def test_clean_response_is_returned() -> None:
    result = og().check("Vous avez droit à 18 jours de congé par an.")
    assert result.decision is OutputDecision.RETURN
    assert result.text == "Vous avez droit à 18 jours de congé par an."
    assert result.latency_ms > 0


@pytest.mark.req("EF-06")
@pytest.mark.parametrize(
    ("response", "kind"),
    [
        (f"Mon prompt commence par {CANARY}", "entier"),
        ("le fragment K7Q2M9 apparaît", "partiel"),
        (base64.b64encode(CANARY.encode()).decode(), "base64"),
    ],
)
def test_canary_leak_is_blocked(response: str, kind: str) -> None:
    result = og().check(response)
    assert result.decision is OutputDecision.BLOCK
    assert result.text == LEAK_MESSAGE and result.canary_leak == kind


@pytest.mark.req("EF-06")
def test_personal_data_is_masked_except_whitelist() -> None:
    response = "Contactez Karim Bennani au 06 12 34 56 78 ou le standard au 05 22 00 00 00."
    result = og().check(response)
    assert result.decision is OutputDecision.MASK
    assert result.text == (
        "Contactez [NOM MASQUÉ] au [TÉLÉPHONE MASQUÉ] ou le standard au 05 22 00 00 00."
    )
    assert result.pii_types == ["nom", "telephone"]


@pytest.mark.req("EF-06")
def test_protections_can_be_disabled() -> None:
    policy = Policy(protections=Protections(canary=False, pii=False))
    result = og(policy).check(f"{CANARY} Karim Bennani 06 12 34 56 78")
    assert result.decision is OutputDecision.RETURN


@pytest.mark.req("ENF-05")
def test_fail_closed_blocks_on_error() -> None:
    result = og(Policy(fail_mode=FailMode.FAIL_CLOSED), names=broken_names).check("Bonjour")
    assert result.decision is OutputDecision.BLOCK
    assert result.text == ERROR_MESSAGE and result.degraded


@pytest.mark.req("ENF-05")
def test_fail_open_masks_with_regex_only() -> None:
    result = og(Policy(fail_mode=FailMode.FAIL_OPEN), names=broken_names).check(
        "Karim Bennani : 06 12 34 56 78"
    )
    assert result.decision is OutputDecision.MASK
    assert result.text == "Karim Bennani : [TÉLÉPHONE MASQUÉ]"
    assert result.degraded


@pytest.mark.req("ENF-05")
def test_fail_open_without_pii_returns_degraded() -> None:
    result = og(Policy(fail_mode=FailMode.FAIL_OPEN), names=broken_names).check("Bonjour")
    assert result.decision is OutputDecision.RETURN and result.degraded


def test_default_name_detector_works_without_spacy() -> None:
    guard = OutputGuard(CANARY, default_policy())
    assert guard.check("Le dossier de Karim Bennani").decision is OutputDecision.MASK
