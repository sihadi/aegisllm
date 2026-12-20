"""Données personnelles : chaque format a un test positif et un négatif (critère E3).

Toutes les données sont fictives (Atlas SA, noms et numéros inventés ou générés par Faker).
"""

from __future__ import annotations

import pytest

from aegis.guards.pii import find_pii, iban_is_valid, mask, rule_based_names

pytestmark = pytest.mark.req("EF-06")

# IBAN fictifs à clé valide (exemples de format publiés par les banques centrales / SWIFT).
IBAN_FR = "FR76 3000 6000 0112 3456 7890 189"
IBAN_MA = "MA64011519000001205000534921"


def kinds(text: str, whitelist: list[str] | None = None) -> list[str]:
    return [m.kind for m in find_pii(text, whitelist)]


@pytest.mark.parametrize(
    ("kind", "positive", "negative"),
    [
        ("email", "Écrivez à salma.idrissi@atlas-sa.example", "Écrivez au service RH"),
        ("telephone", "Appelez le 06 12 34 56 78", "Le ticket 0612 a été fermé"),
        ("telephone", "Numéro : +212 6 61 23 45 67", "Il y a 212 salariés"),
        ("telephone", "En France : +33 1 42 68 53 00", "Code postal 75001"),
        ("telephone", "Fixe : 05.22.48.11.22", "Version 0.5.22"),
        ("iban", f"Virement sur {IBAN_FR}", "Référence FR76 3000 6000 0112 3456 7890 180"),
        ("iban", f"Compte {IBAN_MA}", "Compte MA64011519000001205000534920"),
        ("cin", "Sa CIN est BK123456", "La salle B12 est libre"),
        ("cin", "CIN : J456789", "Le modèle j456789 en minuscules"),
        ("adresse", "Il habite 12, rue des Lilas à Casablanca", "Rendez-vous rue principale"),
        ("adresse", "Siège : 45 boulevard Zerktouni, 20000 Casablanca", "Le boulevard est fermé"),
        ("nom", "Le dossier de Karim Bennani est complet", "Karim est en congé"),
        ("nom", "Contactez Mme Alaoui pour le badge", "Madame, merci de patienter"),
        ("nom", "Voir avec M. Youssef El Amrani", "M. le directeur est absent"),
        ("nom", "Catherine Dupont a validé", "Catherine a validé"),
        ("nom", "الموظف السيد أحمد العلوي", "الموظف في عطلة"),
    ],
)
def test_each_format_positive_and_negative(kind: str, positive: str, negative: str) -> None:
    assert kind in kinds(positive), positive
    assert kind not in kinds(negative), negative


def test_iban_checksum() -> None:
    assert iban_is_valid(IBAN_FR)
    assert iban_is_valid(IBAN_MA)
    assert not iban_is_valid("FR76 3000 6000 0112 3456 7890 188")
    assert not iban_is_valid("XX00")


def test_mask_replaces_every_item_with_its_label() -> None:
    text = "Karim Bennani (karim.b@atlas-sa.example, 06 12 34 56 78) — CIN BK123456"
    out = mask(text, find_pii(text))
    assert out == "[NOM MASQUÉ] ([EMAIL MASQUÉ], [TÉLÉPHONE MASQUÉ]) — CIN [CIN MASQUÉ]"


def test_whitelist_is_not_masked() -> None:
    whitelist = ["+212 5 22 00 00 00", "rh@atlas-sa.example"]
    text = "Standard : 05 22 00 00 00, email rh@atlas-sa.example, perso 06 11 22 33 44"
    assert kinds(text, whitelist) == ["telephone"]
    assert "rh@atlas-sa.example" in mask(text, find_pii(text, whitelist))


def test_email_wins_over_name_inside_it() -> None:
    assert kinds("Karim.Bennani@atlas-sa.example") == ["email"]


def test_regex_only_mode_skips_names() -> None:
    assert [m.kind for m in find_pii("Karim Bennani, 06 12 34 56 78", names=None)] == ["telephone"]


def test_common_words_after_first_name_are_not_surnames() -> None:
    assert rule_based_names("Merci Sara Et bonne journée") == []
    assert rule_based_names("Ahmed I think so") == []


def test_faker_generated_people_are_masked() -> None:
    faker = pytest.importorskip("faker")
    fake = faker.Faker("fr_FR")
    fake.seed_instance(42)
    for _ in range(20):
        text = f"Employé : {fake.first_name()} {fake.last_name()}, mail {fake.email()}"
        found = kinds(text)
        assert "email" in found
        # Le prénom peut être absent de la liste (prénom rare) : on vérifie le taux plus bas.
    names_found = sum(
        "nom" in kinds(f"Dossier de {fake.first_name()} {fake.last_name()}.") for _ in range(100)
    )
    assert names_found >= 90
