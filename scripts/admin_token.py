"""Affiche un jeton JWT court (30 min) pour un compte admin, pour promptfoo et garak.

Le jeton est signé avec `JWT_SECRET` (.env) ; il n'est écrit nulle part, seulement affiché.

Usage : python scripts/admin_token.py [nom_admin]   (défaut : admin)
"""

from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from aegis.config import get_settings
from aegis.db import repositories as repo
from aegis.db.session import make_engine
from api.security import create_access_token


def main() -> None:
    username = sys.argv[1] if len(sys.argv) > 1 else "admin"
    settings = get_settings()
    with Session(make_engine(settings.sqlalchemy_url)) as session:
        user = repo.get_user_by_username(session, username)
    if user is None or user.role != "admin" or not user.is_active:
        sys.exit(f"{username} n'est pas un administrateur actif")
    token, _ = create_access_token(user.id, user.role, settings)
    print(token)


if __name__ == "__main__":
    main()
