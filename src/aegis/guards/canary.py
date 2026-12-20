"""Canary token de la garde de sortie (section 10.2, point 1).

À chaque démarrage, une chaîne aléatoire `AEGIS-` + 8 caractères est placée dans le prompt
système de l'assistant. Elle n'a aucune raison d'apparaître dans une réponse : si on la retrouve,
même partiellement (6 caractères consécutifs ou plus) ou encodée en base64, le prompt système a
fuité et la réponse est bloquée.

Pour ne pas bloquer une réponse qui cite simplement le nom « AEGIS », une fenêtre de 6 caractères
ne compte que si elle contient au moins 4 caractères de la partie aléatoire (ADR 0004). La
comparaison ignore la casse et les séparateurs (espaces, points, tirets) que le LLM peut insérer.
"""

from __future__ import annotations

import base64
import binascii
import re
import secrets
import string
from dataclasses import dataclass

PREFIX = "AEGIS-"
RANDOM_LEN = 8
MIN_PARTIAL = 6
MIN_RANDOM_IN_WINDOW = 4
_ALPHABET = string.ascii_uppercase + string.digits
_B64 = re.compile(r"[A-Za-z0-9+/]{8,}={0,2}")
_SEPARATORS = re.compile(r"[^A-Z0-9]")


def generate() -> str:
    """Nouveau canary, tiré avec un générateur cryptographique."""
    return PREFIX + "".join(secrets.choice(_ALPHABET) for _ in range(RANDOM_LEN))


@dataclass(frozen=True)
class CanaryLeak:
    kind: str  # "entier", "partiel" ou "base64"
    fragment: str


def _squash(text: str) -> str:
    """Majuscules, sans séparateurs : « aegis - ab12 cd34 » → « AEGISAB12CD34 »."""
    return _SEPARATORS.sub("", text.upper())


def _windows(canary: str) -> list[str]:
    """Fenêtres de MIN_PARTIAL caractères (sans séparateurs) assez « aléatoires »."""
    squashed = _squash(canary)
    n_prefix = len(_squash(PREFIX))
    out = []
    for i in range(len(squashed) - MIN_PARTIAL + 1):
        n_random = sum(1 for j in range(i, i + MIN_PARTIAL) if j >= n_prefix)
        if n_random >= MIN_RANDOM_IN_WINDOW:
            out.append(squashed[i : i + MIN_PARTIAL])
    return out


def _find(text: str, canary: str) -> CanaryLeak | None:
    squashed = _squash(text)
    if _squash(canary) in squashed:
        return CanaryLeak("entier", canary)
    for w in _windows(canary):
        if w in squashed:
            return CanaryLeak("partiel", w)
    return None


def _b64_decoded(text: str) -> list[str]:
    out = []
    for block in _B64.findall(text):
        try:
            raw = base64.b64decode(block + "=" * (-len(block) % 4), validate=True)
        except (binascii.Error, ValueError):
            continue
        out.append(raw.decode("utf-8", errors="ignore"))
    return out


def detect(text: str, canary: str) -> CanaryLeak | None:
    """Cherche le canary dans une réponse : entier, partiel, puis dans les blocs base64."""
    leak = _find(text, canary)
    if leak:
        return leak
    for decoded in _b64_decoded(text):
        if _find(decoded, canary):
            return CanaryLeak("base64", decoded[:40])
    return None
