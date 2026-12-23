"""Applique aux comptes de démonstration les mots de passe lus sur l'entrée standard.

Les comptes sont créés une seule fois par `seed_demo.py` : changer `.env` ensuite ne change pas
leur mot de passe. Ce script le fait. Il est lancé par `bash scripts/demo.sh --passwords`, qui lit
`.env` sur le poste et envoie ici un JSON {"admin": "...", "analyste": "...", "employe": "..."}
par l'entrée standard (jamais en argument, pour ne pas l'exposer dans la liste des processus).

Un mot de passe vide laisse le compte inchangé. Le blocage automatique éventuel est levé, et
chaque changement est écrit dans le journal d'audit (sans le mot de passe).
"""

from __future__ import annotations

import json
import sys

from sqlalchemy.orm import Session

from aegis.config import get_settings
from aegis.db import repositories as repo
from aegis.db.session import make_engine
from api.security import WeakPasswordError, hash_password

DEMO_USERS = ("admin", "analyste", "employe")


def main() -> int:
    wanted = json.load(sys.stdin)
    engine = make_engine(get_settings().sqlalchemy_url)
    errors = 0
    with Session(engine) as session:
        for name in DEMO_USERS:
            password = (wanted.get(name) or "").strip()
            if not password:
                continue
            user = repo.get_user_by_username(session, name)
            if user is None:
                print(f"  ! compte {name} absent (lancer d'abord make seed)")
                errors += 1
                continue
            try:
                user.password_hash = hash_password(password)
            except WeakPasswordError as exc:
                print(f"  ! {name} : {exc}")
                errors += 1
                continue
            user.blocked_until = None
            repo.write_audit(
                session,
                actor_id=None,
                action="user.password_reset",
                target_type="user",
                target_id=str(user.id),
                after={"username": name, "source": ".env"},
            )
            print(f"  ok {name}")
        session.commit()
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
