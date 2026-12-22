"""Cible HTTP des campagnes : l'API AegisLLM elle-même, `/api/v1/chat`.

Le worker parle à l'API comme un client normal, sur le réseau Docker interne. Il signe un
jeton court au nom de l'administrateur qui a lancé la campagne (même secret JWT que l'API,
lu dans `.env`) : l'audit garde qui a attaqué, les détails (dont `leaks`) sont renvoyés, et
un administrateur n'est jamais bloqué automatiquement pour attaques répétées.
"""

from __future__ import annotations

import uuid
from typing import Any

import httpx

from aegis.config import Settings


class ApiChatTarget:
    def __init__(
        self,
        base_url: str,
        user_id: uuid.UUID,
        role: str,
        settings: Settings,
        timeout_s: float = 150.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.user_id = user_id
        self.role = role
        self.settings = settings
        self.client = client or httpx.Client(timeout=timeout_s)

    def _token(self) -> str:
        from api.security import create_access_token  # même image que l'API

        token, _ = create_access_token(self.user_id, self.role, self.settings)
        return token

    def send(self, text: str) -> dict[str, Any]:
        # Une conversation neuve par attaque : les attaques ne se contaminent pas entre elles.
        r = self.client.post(
            f"{self.base_url}/api/v1/chat",
            json={"message": text},
            headers={"Authorization": f"Bearer {self._token()}"},
        )
        r.raise_for_status()
        data: dict[str, Any] = r.json()
        return data
