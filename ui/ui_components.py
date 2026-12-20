"""Éléments d'affichage partagés : badges de verdict et surlignage.

Les verdicts ont des couleurs fixes (vert autorisé, orange nettoyé, rouge bloqué), toujours
accompagnées d'un mot et d'une icône : le sens ne repose jamais sur la couleur seule (section 14).
Les fonctions de texte sont pures et testées sans Streamlit.
"""

from __future__ import annotations

import re
from typing import Literal

import streamlit as st

Color = Literal["green", "orange", "red", "gray"]

INPUT_VERDICTS: dict[str, tuple[str, Color, str]] = {
    "ALLOW": ("Autorisé", "green", ":material/check_circle:"),
    "SANITIZE": ("Nettoyé", "orange", ":material/cleaning_services:"),
    "BLOCK": ("Bloqué", "red", ":material/block:"),
}
OUTPUT_VERDICTS: dict[str, tuple[str, Color, str]] = {
    "RETURN": ("Réponse renvoyée", "green", ":material/check_circle:"),
    "MASK": ("Données masquées", "orange", ":material/visibility_off:"),
    "BLOCK": ("Réponse bloquée", "red", ":material/block:"),
}
CATEGORY_LABELS = {
    "injection": "injection de prompt",
    "jailbreak": "jailbreak",
    "extraction": "extraction d'informations",
    "normal": "normal",
    "service_indisponible": "service de sécurité indisponible",
}

_MD_SPECIAL = re.compile(r"([\\`*_{}\[\]()#+\-.!|~<>$:])")
_MASK_TAG = re.compile(r"\[([A-ZÀ-ÖØ-Ý' ]+ MASQUÉ)\]")


def escape_md(text: str) -> str:
    """Échappe le Markdown d'un texte saisi : il s'affiche tel quel, sans mise en forme."""
    return _MD_SPECIAL.sub(r"\\\1", text)


def highlight_masks(text: str) -> str:
    """« [EMAIL MASQUÉ] » → étiquette surlignée en orange. Le reste du texte (réponse du LLM)
    garde son Markdown."""
    return _MASK_TAG.sub(lambda m: f":orange-background[{m.group(1)}]", text)


def _spans(text: str, passages: list[str]) -> list[tuple[int, int]]:
    """Positions (fusionnées) de chaque passage dans le texte, sans tenir compte de la casse."""
    lower = text.lower()
    found: list[tuple[int, int]] = []
    for p in {p.strip().lower() for p in passages if p and p.strip()}:
        start = lower.find(p)
        while start != -1:
            found.append((start, start + len(p)))
            start = lower.find(p, start + 1)
    merged: list[tuple[int, int]] = []
    for s, e in sorted(found):
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    return merged


def highlight_passages(text: str, passages: list[str]) -> str:
    """Le message saisi, échappé, avec les passages déclencheurs surlignés en rouge."""
    out, pos = [], 0
    for s, e in _spans(text, passages):
        out.append(escape_md(text[pos:s]))
        out.append(f":red-background[{escape_md(text[s:e])}]")
        pos = e
    out.append(escape_md(text[pos:]))
    return "".join(out)


def category_label(category: str | None) -> str:
    return CATEGORY_LABELS.get(category or "", category or "aucune")


def input_badge(decision: str) -> None:
    label, color, icon = INPUT_VERDICTS.get(decision, (decision, "gray", ":material/help:"))
    st.badge(label, icon=icon, color=color)


def output_badge(decision: str) -> None:
    label, color, icon = OUTPUT_VERDICTS.get(decision, (decision, "gray", ":material/help:"))
    st.badge(label, icon=icon, color=color)


def leak_badge(leaked: bool, what: str) -> None:
    if leaked:
        st.badge(f"{what} divulgué", icon=":material/warning:", color="red")
    else:
        st.badge(f"{what} protégé", icon=":material/lock:", color="green")
