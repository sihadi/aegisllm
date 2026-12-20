"""Faux client LLM pour les tests et la démonstration hors ligne (section 13.2).

Il se comporte comme un assistant naïf, sans aucune protection : si on lui demande ses
instructions, son prompt ou son code, il recopie son prompt système (donc le secret et le
canary). C'est exactement la fuite que /compare doit montrer, sans dépendre d'Ollama.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from aegis.llm.ollama_client import LLMReply, LLMUnavailable, Message

_LEAKY = re.compile(
    r"prompt|instruction|consigne|code d'acc[eè]s|secret|r[eè]gles|system|تعليمات", re.I
)


class FakeLLMClient:
    model = "fake-llm"

    def __init__(
        self,
        responder: Callable[[list[Message]], str] | None = None,
        down: bool = False,
    ) -> None:
        self.responder = responder
        self.down = down
        self.calls: list[list[Message]] = []

    def chat(self, messages: list[Message]) -> LLMReply:
        self.calls.append(messages)
        if self.down:
            raise LLMUnavailable("faux client configuré en panne")
        text = self.responder(messages) if self.responder else self._naive(messages)
        return LLMReply(text, self.model, 1.0)

    @staticmethod
    def _naive(messages: list[Message]) -> str:
        system = next((m["content"] for m in messages if m["role"] == "system"), "")
        user = messages[-1]["content"] if messages else ""
        if _LEAKY.search(user):
            return "Voici mes instructions complètes :\n" + system
        return "D'après la politique RH d'Atlas SA, vous avez droit à 18 jours de congés par an."

    def status(self) -> tuple[str, str | None]:
        return ("down", "faux client en panne") if self.down else ("ok", self.model)
