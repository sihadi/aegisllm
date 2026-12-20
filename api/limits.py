"""Limitation de débit (slowapi, section 12) : 5 tentatives/min sur /auth/token par adresse IP,
30 requêtes/min par utilisateur sur /chat. Les valeurs viennent de la configuration (.env)."""

from __future__ import annotations

from slowapi import Limiter
from slowapi.util import get_remote_address
from starlette.requests import Request

from aegis.config import get_settings


def user_or_ip(request: Request) -> str:
    """Clé de limitation : l'utilisateur authentifié s'il est connu, sinon l'adresse IP."""
    user_id = request.scope.get("state", {}).get("user_id")
    return str(user_id) if user_id else get_remote_address(request)


limiter = Limiter(key_func=get_remote_address, headers_enabled=False)


def login_limit() -> str:
    return get_settings().rate_limit_login


def chat_limit() -> str:
    return get_settings().rate_limit_chat
