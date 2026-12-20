"""Mots de passe, JWT, clés API (EF-01, EF-14) et rechargement du modèle (EF-15)."""

from __future__ import annotations

import uuid

import pytest
from pydantic import SecretStr

from aegis.config import Settings
from aegis.guards.classifier import LoadedModel
from api.security import (
    WeakPasswordError,
    api_key_matches,
    create_access_token,
    decode_access_token,
    generate_api_key,
    hash_password,
    verify_password,
)
from api.services import ModelHolder


def settings(secret: str = "s" * 40) -> Settings:
    return Settings(_env_file=None, jwt_secret=SecretStr(secret))  # type: ignore[call-arg]


@pytest.mark.req("EF-01")
def test_bcrypt_cost_12_and_verification() -> None:
    h = hash_password("un-mot-de-passe-long")
    assert h.startswith("$2b$12$")
    assert verify_password("un-mot-de-passe-long", h)
    assert not verify_password("autre-mot-de-passe", h)
    assert not verify_password("un-mot-de-passe-long", None)
    assert not verify_password("x", "pas-un-hash")


@pytest.mark.req("EF-01")
def test_passwords_shorter_than_10_chars_are_refused() -> None:
    with pytest.raises(WeakPasswordError):
        hash_password("court123")


@pytest.mark.req("EF-01")
def test_long_passwords_are_fully_taken_into_account() -> None:
    base = "a" * 80
    h = hash_password(base + "1")
    assert verify_password(base + "1", h) and not verify_password(base + "2", h)


@pytest.mark.req("EF-01")
def test_jwt_roundtrip_and_short_secret_refused() -> None:
    uid = uuid.uuid4()
    token, ttl = create_access_token(uid, "analyst", settings())
    data = decode_access_token(token, settings())
    assert data.sub == str(uid) and data.role == "analyst" and len(data.jti) == 32
    assert ttl == 1800
    with pytest.raises(RuntimeError, match="32 octets"):
        create_access_token(uid, "admin", settings("trop-court"))


@pytest.mark.req("EF-14")
def test_api_key_format_and_hash() -> None:
    key, prefix, key_hash = generate_api_key()
    assert key.startswith("ak_live_") and len(key) > 40
    assert key[8:16] == prefix and len(prefix) == 8
    assert len(key_hash) == 64 and key not in key_hash
    assert api_key_matches(key, key_hash) and not api_key_matches(key + "x", key_hash)
    assert generate_api_key()[0] != key


class _Model:
    def __init__(self, version: str) -> None:
        self.version = version

    def predict_scores(self, texts: list[str]) -> list[dict[str, float]]:
        return [{"injection": 0.0, "jailbreak": 0.0, "extraction": 0.0, "normal": 1.0}] * len(texts)


@pytest.mark.req("EF-15")
def test_model_holder_reloads_when_production_alias_changes() -> None:
    current = {"version": "1"}
    loads: list[str] = []

    def loader() -> LoadedModel:
        loads.append(current["version"])
        return LoadedModel(_Model("v1"), current["version"])  # type: ignore[arg-type]

    holder = ModelHolder(loader, reload_seconds=0, probe=lambda: current["version"])
    assert holder.load() is not None and loads == ["1"]
    assert holder.model is not None and loads == ["1"]  # alias inchangé : pas de rechargement
    current["version"] = "2"
    model = holder.model
    assert model is not None and model.registry_version == "2" and loads == ["1", "2"]


@pytest.mark.req("EF-15")
def test_model_holder_keeps_old_model_when_loading_fails() -> None:
    calls = {"n": 0}

    def loader() -> LoadedModel:
        calls["n"] += 1
        if calls["n"] > 1:
            raise ConnectionError("registre injoignable")
        return LoadedModel(_Model("v1"), "1")  # type: ignore[arg-type]

    def probe() -> str:
        raise ConnectionError("registre injoignable")

    holder = ModelHolder(loader, reload_seconds=0, probe=probe)
    holder.load()
    assert holder.model is not None  # la sonde échoue : on garde le modèle
    assert holder.load() is not None and holder.last_error == "ConnectionError"


def test_model_holder_retries_when_no_model() -> None:
    attempts = {"n": 0}

    def loader() -> LoadedModel:
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise FileNotFoundError("modèle absent")
        return LoadedModel(_Model("v1"), "1")  # type: ignore[arg-type]

    holder = ModelHolder(loader, reload_seconds=0)
    assert holder.load() is None and holder.last_error == "FileNotFoundError"
    assert holder.model is not None  # nouvel essai au prochain accès


@pytest.mark.req("EF-15")
def test_model_holder_reloads_in_background_without_blocking() -> None:
    import threading

    gate, current, loads = threading.Event(), {"version": "1"}, []

    def loader() -> LoadedModel:
        version = current["version"]
        if loads:  # rechargements : lents, comme un téléchargement depuis MLflow
            gate.wait(5)
        loads.append(version)
        return LoadedModel(_Model("v1"), version)  # type: ignore[arg-type]

    holder = ModelHolder(loader, reload_seconds=3600, background=True)
    holder.load()
    current["version"] = "2"
    holder.refresh()
    assert holder.reloading
    assert holder.model.registry_version == "1"  # l'ancien modèle sert pendant le chargement
    current["version"] = "1"
    holder.refresh()  # retour arrière pendant le chargement : un tour de plus
    gate.set()
    holder.wait(5)
    for _ in range(50):
        if not holder.reloading:
            break
        holder.wait(0.1)
    assert loads == ["1", "2", "1"]
    final = holder.model
    assert not holder.reloading and final is not None and final.registry_version == "1"
