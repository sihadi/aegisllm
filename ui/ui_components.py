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


# --------------------------------------------------------------------------- habillage
# Couleurs du thème (.streamlit/config.toml, rapport docs/rapport/aegis.sty).
ACCENTS: dict[str, str] = {
    "violet": "#7C3AED",
    "magenta": "#EC4899",
    "cyan": "#06B6D4",
    "amber": "#F59E0B",
    "green": "#10B981",
    "orange": "#F97316",
    "red": "#EF4444",
}

# Seul habillage en CSS (demandé pour une interface plus colorée) : il cible les classes
# `st-key-<clé>` que Streamlit génère pour les conteneurs à clé, pas ses classes internes.
# Fond des cartes selon le mode clair ou sombre choisi dans « ⋮ → Settings ».
SURFACES = {"light": "#FFFFFF", "dark": "#1A1238"}


def style(mode: str = "light") -> str:
    surface = SURFACES.get(mode, SURFACES["light"])
    kpis = "\n".join(
        f"""[class*="st-key-kpi-{name}-"] {{
  border-top: 5px solid {color} !important;
  background: linear-gradient(180deg, {color}26 0%, {surface} 70%);
  box-shadow: 0 6px 18px {color}22;
}}
[class*="st-key-kpi-{name}-"] [data-testid="stMetricValue"] {{ color: {color}; }}
[class*="st-key-card-{name}-"] {{ border-left: 5px solid {color} !important; }}"""
        for name, color in ACCENTS.items()
    )
    return f"""<style>
.st-key-hero {{
  background: linear-gradient(120deg, #4C1D95 0%, #7C3AED 45%, #EC4899 85%, #F59E0B 130%);
  border-radius: 1.25rem;
  padding: 1.4rem 1.8rem 1.2rem 1.8rem;
  box-shadow: 0 12px 32px rgba(124, 58, 237, 0.28);
  margin-bottom: 0.5rem;
}}
.st-key-hero h1, .st-key-hero p, .st-key-hero span,
.st-key-hero [data-testid="stCaptionContainer"] {{ color: #FFFFFF !important; }}
.st-key-hero [data-testid="stCaptionContainer"] {{ opacity: 0.92; font-size: 1rem; }}
[class*="st-key-card-"] {{
  background: {surface};
  box-shadow: 0 6px 20px rgba(76, 29, 149, 0.10);
}}
{kpis}
</style>"""


def apply_style() -> None:
    """Une fois par page (point d'entrée) : bandeau et cartes colorées, selon le mode actif."""
    st.html(style(st.context.theme.type or "light"))


def page_header(title: str, subtitle: str | None = None, icon: str | None = None) -> None:
    """Bandeau en dégradé violet → magenta en haut de chaque page (titre + sous-titre)."""
    with st.container(key="hero"):
        if icon:
            st.title(title, anchor=False, icon=icon)
        else:
            st.title(title, anchor=False)
        if subtitle:
            st.caption(subtitle)


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "x"


def kpi(
    label: str,
    value: object,
    delta: object = None,
    *,
    accent: str = "violet",
    help: str | None = None,
    icon: str | None = None,
    delta_color: Literal["normal", "inverse", "off"] = "normal",
) -> None:
    """Indicateur dans une carte : liseré et valeur de la couleur `accent` (voir ACCENTS)."""
    accent = accent if accent in ACCENTS else "violet"
    with st.container(border=True, key=f"kpi-{accent}-{slug(label)}"):
        st.metric(label, value, delta, delta_color, help=help, icon=icon)  # type: ignore[arg-type]
