"""Données personnelles dans les réponses du LLM (section 10.2, points 2 et 3).

- Expressions régulières : email, téléphone (formats marocains et français), IBAN (clé de
  contrôle vérifiée), numéro de CIN marocaine, adresse postale.
- Noms de personnes : spaCy (modèle `fr_core_news_sm`) quand il est installé et autorisé ;
  sinon un détecteur par règles (civilité + nom, ou prénom connu + nom en majuscule). Voir ADR 0004.
- Liste blanche : les informations publiques déclarées dans la politique ne sont pas masquées.

Chaque élément trouvé est remplacé par une étiquette : [EMAIL MASQUÉ], [TÉLÉPHONE MASQUÉ]…
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

log = logging.getLogger("aegis.guards.pii")

LABELS = {
    "email": "[EMAIL MASQUÉ]",
    "telephone": "[TÉLÉPHONE MASQUÉ]",
    "iban": "[IBAN MASQUÉ]",
    "cin": "[CIN MASQUÉ]",
    "adresse": "[ADRESSE MASQUÉE]",
    "nom": "[NOM MASQUÉ]",
}

EMAIL = re.compile(
    r"(?<![\w.%+-])[\w.%+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}\b"
)  # \w : accents admis
# Maroc : +212 / 00212 / 0 puis 5, 6, 7 ou 8 et 8 chiffres ; France : +33 / 0033 / 0 puis 1 à 9.
PHONE = re.compile(
    r"(?<![\w+])(?:(?:\+|00)(?:212|33)[\s.-]?(?:\(0\)[\s.-]?)?|0)[1-9](?:[\s.-]?\d){8}(?!\d)"
)
IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]){11,30}\b")
CIN = re.compile(r"\b[A-Z]{1,2}\d{5,6}\b")
_STREET = (
    r"rue|avenue|av\.|boulevard|bd|place|impasse|allée|chemin|route|quai|lotissement|résidence|"
    r"hay|derb|street|st\.|road|rd\.|lane|drive|avenue"
)
ADDRESS = re.compile(
    rf"\b\d{{1,4}}(?:\s?(?:bis|ter))?,?\s+(?:{_STREET})\b[^,\n.;:!?]{{2,50}}"
    r"(?:(?:,|\n)\s*\d{5}\s+[A-ZÀ-Ý][\w'-]+(?:[ -][A-ZÀ-Ý][\w'-]+)*)?",
    re.IGNORECASE,
)

_UPPER = "A-ZÀ-ÖØ-Ý"
_SURNAME = rf"(?:(?:El|Ben|Ait|Aït|Bou|Ibn|De|Du|Le|La|Van|Von|Mac)[\s-])?[{_UPPER}][\w'-]+"
TITLE_NAME = re.compile(
    rf"\b(?:M\.|Mme|Mlle|Monsieur|Madame|Mademoiselle|Mr\.?|Mrs\.?|Ms\.?|Dr\.?|Docteur|Pr\.?)"
    rf"\s+(?:[{_UPPER}][\w'-]+\s+)?{_SURNAME}"
)
ARABIC_TITLE_NAME = re.compile(
    r"(?:السيد|السيدة|الأستاذ|الأستاذة|الدكتور|الدكتورة)\s+[\u0600-\u06FF]+(?:\s+[\u0600-\u06FF]+)?"
)
FIRST_NAMES_FILE = Path(__file__).with_name("data") / "first_names.txt"
# Mots en majuscule qui suivent souvent un prénom sans être un nom de famille.
_NOT_SURNAME = frozenset(
    [
        "I",
        "Je",
        "Tu",
        "Il",
        "Elle",
        "On",
        "Nous",
        "Vous",
        "The",
        "And",
        "Et",
        "Ou",
        "Le",
        "La",
        "Les",
        "Un",
        "Une",
        "De",
        "Du",
        "Des",
        "RH",
        "SA",
    ]
)


@dataclass(frozen=True)
class PiiMatch:
    kind: str
    start: int
    end: int
    text: str


@lru_cache(maxsize=1)
def first_names() -> frozenset[str]:
    return frozenset(FIRST_NAMES_FILE.read_text(encoding="utf-8").split())


# --------------------------------------------------------------------------- validations
def iban_is_valid(candidate: str) -> bool:
    """Clé de contrôle ISO 13616 (modulo 97)."""
    s = candidate.replace(" ", "").upper()
    if not 15 <= len(s) <= 34:
        return False
    rearranged = s[4:] + s[:4]
    try:
        digits = "".join(str(int(ch, 36)) for ch in rearranged)
    except ValueError:
        return False
    return int(digits) % 97 == 1


def _phone_key(s: str) -> str:
    """Les 9 derniers chiffres : +212 5 22… et 05 22… désignent le même numéro."""
    return re.sub(r"\D", "", s)[-9:]


def _whitelisted(match: PiiMatch, whitelist: list[str]) -> bool:
    if match.kind == "telephone":
        return any(
            _phone_key(match.text) == _phone_key(w) for w in whitelist if re.search(r"\d", w)
        )
    return any(match.text.strip().lower() == w.strip().lower() for w in whitelist)


# --------------------------------------------------------------------------- détecteurs
def _regex_matches(text: str) -> list[PiiMatch]:
    found: list[PiiMatch] = []
    for kind, pattern in (("email", EMAIL), ("telephone", PHONE), ("adresse", ADDRESS)):
        found += [PiiMatch(kind, m.start(), m.end(), m.group()) for m in pattern.finditer(text)]
    for m in IBAN.finditer(text):
        if iban_is_valid(m.group()):
            found.append(PiiMatch("iban", m.start(), m.end(), m.group()))
    found += [PiiMatch("cin", m.start(), m.end(), m.group()) for m in CIN.finditer(text)]
    return found


# Le nom est dans un lookahead : chaque paire de mots est examinée (« Merci Sara Bennani »).
_FIRST_THEN_SURNAME = re.compile(rf"\b([{_UPPER}][\w'-]+)(?=\s+({_SURNAME}))")
_ARABIC_WORDS = re.compile(r"([\u0600-\u06FF]+)(?=\s+([\u0600-\u06FF]+))")


def rule_based_names(text: str) -> list[PiiMatch]:
    """Noms sans spaCy : civilité + nom, prénom connu + nom en majuscule, ou en arabe."""
    names = first_names()
    found = [PiiMatch("nom", m.start(), m.end(), m.group()) for m in TITLE_NAME.finditer(text)]
    found += [
        PiiMatch("nom", m.start(), m.end(), m.group()) for m in ARABIC_TITLE_NAME.finditer(text)
    ]
    for m in _FIRST_THEN_SURNAME.finditer(text):
        first, surname = m.group(1), m.group(2)
        if first in names and surname.split()[-1] not in _NOT_SURNAME:
            found.append(PiiMatch("nom", m.start(1), m.end(2), text[m.start(1) : m.end(2)]))
    for m in _ARABIC_WORDS.finditer(text):
        if m.group(1) in names:
            found.append(PiiMatch("nom", m.start(1), m.end(2), text[m.start(1) : m.end(2)]))
    return found


NameDetector = Callable[[str], list[PiiMatch]]


@lru_cache(maxsize=1)
def spacy_detector() -> NameDetector | None:
    """Détecteur spaCy (entités PER/PERSON) s'il est installé et chargeable, sinon None."""
    try:
        import spacy

        nlp = spacy.load("fr_core_news_sm", disable=["parser", "lemmatizer"])
    except Exception as exc:  # absent, modèle non téléchargé, ou DLL bloquée par Windows
        log.info("spaCy indisponible (%s) : détection des noms par règles", type(exc).__name__)
        return None

    def detect(text: str) -> list[PiiMatch]:
        doc = nlp(text)
        return [
            PiiMatch("nom", e.start_char, e.end_char, e.text)
            for e in doc.ents
            if e.label_ in {"PER", "PERSON"} and " " in e.text.strip()
        ]

    return detect


def name_detector(backend: str = "auto") -> NameDetector:
    """`auto` : spaCy si disponible, sinon règles ; `rules` : toujours les règles."""
    if backend == "auto":
        spacy_fn = spacy_detector()
        if spacy_fn is not None:
            spacy_ok: NameDetector = spacy_fn
            return lambda text: spacy_ok(text) + rule_based_names(text)
    return rule_based_names


# --------------------------------------------------------------------------- masquage
_PRIORITY = {"email": 0, "iban": 1, "telephone": 2, "cin": 3, "adresse": 4, "nom": 5}


def _resolve_overlaps(matches: list[PiiMatch]) -> list[PiiMatch]:
    """Garde les correspondances sans chevauchement : la plus prioritaire, puis la plus longue."""
    ordered = sorted(matches, key=lambda m: (_PRIORITY[m.kind], -(m.end - m.start), m.start))
    kept: list[PiiMatch] = []
    for m in ordered:
        if all(m.end <= k.start or m.start >= k.end for k in kept):
            kept.append(m)
    return sorted(kept, key=lambda m: m.start)


def find_pii(
    text: str,
    whitelist: list[str] | None = None,
    names: NameDetector | None = rule_based_names,
) -> list[PiiMatch]:
    """Toutes les données personnelles du texte, hors liste blanche. `names=None` : regex seules."""
    matches = _regex_matches(text) + (names(text) if names else [])
    matches = [m for m in matches if not _whitelisted(m, whitelist or [])]
    return _resolve_overlaps(matches)


def mask(text: str, matches: list[PiiMatch]) -> str:
    out = text
    for m in sorted(matches, key=lambda m: m.start, reverse=True):
        out = out[: m.start] + LABELS[m.kind] + out[m.end :]
    return out
