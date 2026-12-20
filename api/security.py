"""Mots de passe, JWT et clés API (section 12 : EF-01, EF-14).

- Mots de passe : bcrypt, coût 12, 10 caractères minimum, jamais journalisés.
- JWT : HS256, clé de 32 octets ou plus lue dans .env, expiration 30 min,
  champs sub, role, exp, jti.
- Clés API : 32 octets aléatoires, préfixe `ak_live_`, seul le hash SHA-256 est stocké.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import bcrypt
import jwt

from aegis.config import Settings

BCRYPT_COST = 12
MIN_PASSWORD_LEN = 10
MIN_JWT_SECRET_BYTES = 32
API_KEY_PREFIX = "ak_live_"
ROLES = ("user", "analyst", "admin")

# Hash bcrypt d'un mot de passe aléatoire : vérifié quand l'utilisateur n'existe pas, pour que
# la durée de réponse ne révèle pas si un identifiant existe.
_DUMMY_HASH = bcrypt.hashpw(secrets.token_bytes(16), bcrypt.gensalt(BCRYPT_COST)).decode()


class WeakPasswordError(ValueError):
    pass


def hash_password(password: str) -> str:
    if len(password) < MIN_PASSWORD_LEN:
        raise WeakPasswordError(f"mot de passe trop court (minimum {MIN_PASSWORD_LEN} caractères)")
    # bcrypt ne lit que 72 octets : au-delà, on hache d'abord (SHA-256) pour ne rien ignorer.
    return bcrypt.hashpw(_prepare(password), bcrypt.gensalt(BCRYPT_COST)).decode()


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        return bcrypt.checkpw(_prepare(password), (password_hash or _DUMMY_HASH).encode()) and (
            password_hash is not None
        )
    except ValueError:  # hash mal formé
        return False


def _prepare(password: str) -> bytes:
    raw = password.encode("utf-8")
    return hashlib.sha256(raw).hexdigest().encode() if len(raw) > 72 else raw


# --------------------------------------------------------------------------- JWT
@dataclass(frozen=True)
class TokenData:
    sub: str  # identifiant (UUID) de l'utilisateur
    role: str
    jti: str
    exp: datetime


class InvalidTokenError(Exception):
    pass


def _secret(settings: Settings) -> str:
    secret = settings.jwt_secret.get_secret_value()
    if len(secret.encode()) < MIN_JWT_SECRET_BYTES:
        raise RuntimeError("JWT_SECRET doit faire au moins 32 octets (voir .env.example)")
    return secret


def create_access_token(user_id: uuid.UUID, role: str, settings: Settings) -> tuple[str, int]:
    """Renvoie (token, durée de validité en secondes)."""
    expires = timedelta(minutes=settings.jwt_expire_minutes)
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "role": role,
        "iat": now,
        "exp": now + expires,
        "jti": uuid.uuid4().hex,
    }
    token = jwt.encode(payload, _secret(settings), algorithm=settings.jwt_algorithm)
    return token, int(expires.total_seconds())


def decode_access_token(token: str, settings: Settings) -> TokenData:
    try:
        payload = jwt.decode(
            token,
            _secret(settings),
            algorithms=[settings.jwt_algorithm],  # une seule : pas de « alg: none »
            options={"require": ["sub", "role", "exp", "jti"]},
        )
    except jwt.PyJWTError as exc:
        raise InvalidTokenError(str(exc)) from exc
    if payload["role"] not in ROLES:
        raise InvalidTokenError("rôle inconnu")
    return TokenData(
        payload["sub"], payload["role"], payload["jti"], datetime.fromtimestamp(payload["exp"], UTC)
    )


# --------------------------------------------------------------------------- clés API
def generate_api_key() -> tuple[str, str, str]:
    """Renvoie (clé complète à afficher une seule fois, préfixe visible, hash SHA-256)."""
    key = API_KEY_PREFIX + secrets.token_urlsafe(32)
    return key, key[len(API_KEY_PREFIX) : len(API_KEY_PREFIX) + 8], hash_api_key(key)


def hash_api_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def api_key_matches(key: str, key_hash: str) -> bool:
    return hmac.compare_digest(hash_api_key(key), key_hash)
