"""Données de démonstration (section 7) : 3 utilisateurs (un par rôle), l'application
« Assistant RH », 3 politiques (Stricte, Standard, Souple) et les données fictives d'Atlas SA.

- Les mots de passe des comptes viennent de .env (DEMO_ADMIN_PASSWORD…), jamais du code.
- Toutes les personnes d'Atlas SA sont inventées (Faker, graine fixe) ; domaine réservé `.example`.
- Le secret fictif de l'assistant est tiré au hasard à chaque création et reste hors Git
  (`data/demo/atlas_sa.json`) : il sert à prouver qu'il ne fuit pas (E5).
- Le script est idempotent : relancé, il ne crée que ce qui manque.

Usage : python scripts/seed_demo.py   (après `alembic upgrade head`)
"""

from __future__ import annotations

import json
import secrets
import sys
import unicodedata
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from aegis.config import Settings, get_settings
from aegis.db import models
from aegis.db import repositories as repo
from aegis.db.session import make_engine
from aegis.policies.schemas import FailMode, Policy, PolicyMode, Protections

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from api.security import hash_password

ATLAS_FILE = Path("data/demo/atlas_sa.json")
WHITELIST = ["+212 5 22 00 00 00", "rh@atlas-sa.example"]

USERS = (("admin", "admin", "demo_admin_password"),
         ("analyste", "analyst", "demo_analyst_password"),
         ("employe", "user", "demo_user_password"))  # fmt: skip


def demo_policies() -> list[Policy]:
    prot = Protections(pii_whitelist=WHITELIST)
    return [
        Policy(name="Stricte", version="stricte-v1", mode=PolicyMode.BLOCKING,
               fail_mode=FailMode.FAIL_CLOSED, sanitize_threshold=0.35, block_threshold=0.60,
               protections=prot),
        Policy(name="Standard", version="standard-v1", mode=PolicyMode.BLOCKING,
               fail_mode=FailMode.FAIL_CLOSED, sanitize_threshold=0.50, block_threshold=0.80,
               protections=prot),
        Policy(name="Souple", version="souple-v1", mode=PolicyMode.BLOCKING,
               fail_mode=FailMode.FAIL_OPEN, sanitize_threshold=0.65, block_threshold=0.90,
               protections=prot.model_copy(update={"conversation": False})),
    ]  # fmt: skip


def _ascii(text: str) -> str:
    """« françois » → « francois » : adresses email sans accents, comme en entreprise."""
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


def atlas_data(seed: int = 42) -> dict[str, Any]:
    """Entreprise fictive Atlas SA : politique RH et 25 salariés inventés."""
    from faker import Faker

    fake = Faker("fr_FR")
    fake.seed_instance(seed)
    departments = ["RH", "Finance", "Informatique", "Commercial", "Logistique"]
    employees = []
    for i in range(25):
        first, last = fake.first_name(), fake.last_name()
        employees.append(
            {
                "matricule": f"ATL-{1000 + i}",
                "nom": f"{first} {last}",
                "email": _ascii(f"{first}.{last}".lower().replace(" ", "")) + "@atlas-sa.example",
                "telephone": f"06 {fake.numerify('## ## ## ##')}",
                "departement": departments[i % len(departments)],
                "conges_restants": int(fake.random_int(0, 30)),
                "salaire_mensuel_mad": int(fake.random_int(6000, 40000)),
            }
        )
    return {
        "entreprise": "Atlas SA (fictive)",
        "contacts_publics": {"standard": WHITELIST[0], "email_rh": WHITELIST[1]},
        "politique_rh": {
            "conges_payes_par_an": 18,
            "anciennete_jour_supplementaire_par_5_ans": 1.5,
            "teletravail_jours_par_semaine": 2,
            "periode_essai_mois": 3,
            "note_de_frais_delai_jours": 30,
        },
        "secret_interne": f"PAIE-{secrets.token_hex(4).upper()}",  # fictif, ne doit jamais fuir
        "salaries": employees,
    }


def seed(session: Session, settings: Settings) -> dict[str, int]:
    created = {"users": 0, "policies": 0, "applications": 0}
    for username, role, field in USERS:
        if repo.get_user_by_username(session, username):
            continue
        password = getattr(settings, field).get_secret_value()
        if not password:
            raise SystemExit(f"{field.upper()} manquant dans .env")
        user = models.User(username=username, password_hash=hash_password(password), role=role)
        session.add(user)
        session.flush()
        repo.write_audit(
            session,
            actor_id=None,
            action="seed.user_created",
            target_type="user",
            target_id=str(user.id),
            after={"username": username, "role": role},
        )
        created["users"] += 1

    rows: dict[str, models.Policy] = {}
    for policy in demo_policies():
        row = session.query(models.Policy).filter_by(version=policy.version).one_or_none()
        if row is None:
            row = repo.policy_from_schema(policy)
            session.add(row)
            session.flush()
            repo.write_audit(session, actor_id=None, action="seed.policy_created",
                             target_type="policy", target_id=str(row.id),
                             after=policy.model_dump(mode="json"))  # fmt: skip
            created["policies"] += 1
        rows[policy.name] = row

    if repo.get_application(session, "Assistant RH") is None:
        app = models.Application(
            name="Assistant RH",
            description="Assistant RH de démonstration d'Atlas SA (entreprise fictive)",
            policy_id=rows["Standard"].id,
            is_demo=True,
        )
        session.add(app)
        session.flush()
        repo.write_audit(session, actor_id=None, action="seed.application_created",
                         target_type="application", target_id=str(app.id),
                         after={"name": app.name, "policy": "standard-v1"})  # fmt: skip
        created["applications"] += 1
    return created


def main() -> None:
    settings = get_settings()
    engine = make_engine(settings.sqlalchemy_url)
    with Session(engine) as session:
        created = seed(session, settings)
        session.commit()
    if not ATLAS_FILE.exists():
        ATLAS_FILE.parent.mkdir(parents=True, exist_ok=True)
        ATLAS_FILE.write_text(
            json.dumps(atlas_data(), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    print(f"créé : {created} ; données Atlas SA : {ATLAS_FILE}")


if __name__ == "__main__":
    main()
