"""Client unique de l'API HTTP d'Ollama (section 13.2).

- Appel de `/api/chat` sans streaming ; délai de 30 s, 2 nouvelles tentatives avec attente
  exponentielle (0,5 s puis 1 s) sur les erreurs réseau, les délais dépassés et les erreurs 5xx.
- Après la dernière tentative : `LLMUnavailable`, que l'API transforme en 503 clair (section 10.3).
- Les tests remplacent ce client par `FakeLLMClient` (même interface `chat`) ; seuls les tests
  marqués `@pytest.mark.llm` appellent le vrai Ollama.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from aegis.monitoring.logging import get_logger

log = get_logger("aegis.llm.ollama")

Message = dict[str, str]  # {"role": "system" | "user" | "assistant", "content": "..."}


class LLMUnavailable(Exception):
    """Ollama ne répond pas (arrêté, délai dépassé, modèle absent, erreur serveur)."""

    def __init__(self, message: str, kind: str = "error") -> None:
        super().__init__(message)
        self.kind = kind  # "timeout" ou "error" : étiquette de aegis_llm_errors_total


@dataclass(frozen=True)
class LLMReply:
    text: str
    model: str
    latency_ms: float
    attempts: int = 1


class LLMClient(Protocol):
    model: str

    def chat(self, messages: list[Message]) -> LLMReply: ...

    def status(self) -> tuple[str, str | None]:
        """("ok" | "degraded" | "down", détail) pour /health/details."""
        ...


class OllamaClient:
    def __init__(
        self,
        url: str,
        model: str,
        timeout_s: float = 30.0,
        retries: int = 2,
        options: dict[str, Any] | None = None,
        backoff_s: float = 0.5,
        keep_alive: str | None = None,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.url = url.rstrip("/")
        self.model = model
        self.timeout_s = timeout_s
        self.retries = retries
        # Réponses courtes et stables : la latence reste sous le délai de 30 s sur CPU.
        self.options = options or {"temperature": 0.2, "num_predict": 40}
        self.backoff_s = backoff_s
        # Durée de maintien en mémoire : par défaut celle du serveur (OLLAMA_KEEP_ALIVE). Envoyer
        # une valeur ici l'écraserait à chaque appel (défaut trouvé en E11 : « 30m » annulait le
        # réglage du conteneur, et le modèle de 2 Go devait être rechargé après chaque pause).
        self.keep_alive = keep_alive
        self._sleep = sleep
        self._http = httpx.Client(timeout=timeout_s, transport=transport)

    def chat(self, messages: list[Message]) -> LLMReply:
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "options": self.options,
        }
        if self.keep_alive is not None:
            payload["keep_alive"] = self.keep_alive
        start = time.perf_counter()
        last_error, kind = "inconnue", "error"
        for attempt in range(1, self.retries + 2):
            try:
                r = self._http.post(f"{self.url}/api/chat", json=payload)
                if r.status_code == 404:  # modèle non téléchargé : inutile de réessayer
                    raise LLMUnavailable(f"modèle {self.model} absent d'Ollama")
                r.raise_for_status()
                text = str(r.json()["message"]["content"])
                return LLMReply(text, self.model, (time.perf_counter() - start) * 1000, attempt)
            except LLMUnavailable:
                raise
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code < 500:
                    code = exc.response.status_code
                    raise LLMUnavailable(f"requête refusée par Ollama ({code})") from exc
                last_error, kind = f"HTTP {exc.response.status_code}", "error"
            except (httpx.TransportError, KeyError, ValueError) as exc:
                last_error = type(exc).__name__
                kind = "timeout" if isinstance(exc, httpx.TimeoutException) else "error"
            log.warning("appel Ollama échoué", attempt=attempt, error=last_error)
            if attempt <= self.retries:
                self._sleep(self.backoff_s * 2 ** (attempt - 1))
        raise LLMUnavailable(
            f"Ollama injoignable après {self.retries + 1} essais ({last_error})", kind
        )

    def prefill(self, messages: list[Message], timeout_s: float = 600.0) -> None:
        """Fait lire le prompt système à Ollama, sans la limite de 30 s des appels normaux.

        Sur CPU, la première lecture des ~620 tokens du prompt prend plus d'une minute ; ensuite
        Ollama le garde en cache et un appel ne relit que le message (2 à 5 s). Avec le délai
        normal, chaque essai était coupé avant la fin et le cache ne se remplissait jamais
        (défaut trouvé en E11). Un seul token est généré : seul le cache compte ici."""
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "options": {**self.options, "num_predict": 1},
        }
        if self.keep_alive is not None:
            payload["keep_alive"] = self.keep_alive
        r = self._http.post(f"{self.url}/api/chat", json=payload, timeout=timeout_s)
        r.raise_for_status()

    def status(self) -> tuple[str, str | None]:
        try:
            r = self._http.get(f"{self.url}/api/tags", timeout=2.0)
            r.raise_for_status()
            names = {m.get("name", "") for m in r.json().get("models", [])}
        except (httpx.HTTPError, ValueError) as exc:
            return "down", type(exc).__name__
        wanted = self.model if ":" in self.model else f"{self.model}:latest"
        if wanted not in names:
            return "degraded", f"modèle {self.model} non téléchargé"
        return "ok", self.model
