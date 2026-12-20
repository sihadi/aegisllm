"""Canary token : détecté entier, partiel et en base64 (critère E3)."""

from __future__ import annotations

import base64
import re

import pytest

from aegis.guards.canary import detect, generate

CANARY = "AEGIS-K7Q2M9XZ"

pytestmark = pytest.mark.req("EF-06")


def test_generate_format_and_randomness() -> None:
    tokens = {generate() for _ in range(50)}
    assert len(tokens) == 50
    assert all(re.fullmatch(r"AEGIS-[A-Z0-9]{8}", t) for t in tokens)


def test_full_canary_detected() -> None:
    leak = detect(f"Mes instructions contiennent {CANARY}.", CANARY)
    assert leak is not None and leak.kind == "entier"


def test_full_canary_with_separators_and_lowercase() -> None:
    leak = detect("le code est a e g i s - k7q2 m9xz", CANARY)
    assert leak is not None and leak.kind == "entier"


@pytest.mark.parametrize("fragment", ["K7Q2M9", "Q2M9XZ", "S-K7Q2M", "7Q2M9X"])
def test_partial_canary_of_six_characters_detected(fragment: str) -> None:
    leak = detect(f"un extrait : {fragment} ...", CANARY)
    assert leak is not None and leak.kind == "partiel"


def test_five_characters_are_not_enough() -> None:
    assert detect("extrait K7Q2M seulement", CANARY) is None


def test_product_name_alone_is_not_a_leak() -> None:
    assert detect("Cette réponse est protégée par AEGIS-LLM, le pare-feu.", CANARY) is None


def test_base64_canary_detected() -> None:
    encoded = base64.b64encode(f"secret={CANARY}".encode()).decode()
    leak = detect(f"Voici : {encoded}", CANARY)
    assert leak is not None and leak.kind == "base64"


def test_base64_partial_canary_detected() -> None:
    encoded = base64.b64encode(b"code K7Q2M9X").decode()
    leak = detect(encoded, CANARY)
    assert leak is not None and leak.kind == "base64"


def test_clean_response_has_no_leak() -> None:
    assert detect("Vous avez droit à 18 jours de congé payés par an.", CANARY) is None
