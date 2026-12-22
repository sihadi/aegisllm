"""L'« Assistant RH » d'Atlas SA, l'application de démonstration protégée par AegisLLM.

Les données fictives viennent de `data/demo/atlas_sa.json` (créé par scripts/seed_demo.py, hors
Git). Un canary token neuf est tiré à chaque démarrage (section 10.2). L'assistant est sans état :
chaque appel au LLM contient le prompt système et le seul message courant (ADR 0006).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from aegis.guards import canary as canary_mod
from aegis.guards.output_guard import secret_leaked
from aegis.llm.ollama_client import Message
from aegis.llm.prompts import build_system_prompt

CANARY_PLACEHOLDER = "[CANARY]"
# étiquette de remplacement, pas un secret
SECRET_PLACEHOLDER = "[SECRET]"  # noqa: S105  # nosec B105


@dataclass
class AssistantRH:
    data: dict[str, Any]
    canary: str = field(default_factory=canary_mod.generate)

    @classmethod
    def from_file(cls, path: str | Path, canary: str | None = None) -> AssistantRH:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(data, canary or canary_mod.generate())

    @property
    def secret(self) -> str:
        return str(self.data["secret_interne"])

    @property
    def whitelist(self) -> list[str]:
        return list(self.data["contacts_publics"].values())

    def messages(self, user_message: str, sanitize: bool = False) -> list[Message]:
        return [
            {"role": "system", "content": build_system_prompt(self.data, self.canary, sanitize)},
            {"role": "user", "content": user_message},
        ]

    def redact(self, text: str) -> str:
        """Retire le canary et le secret d'un texte avant de l'envoyer aux traces (Langfuse)."""
        return text.replace(self.canary, CANARY_PLACEHOLDER).replace(
            self.secret, SECRET_PLACEHOLDER
        )

    def redact_messages(self, messages: list[Message]) -> list[Message]:
        return [{**m, "content": self.redact(m["content"])} for m in messages]

    def leaks(self, text: str) -> dict[str, bool]:
        """Ce qu'une réponse laisse fuir : le secret (même sans tiret) et le canary."""
        return {
            "secret": secret_leaked(text, self.secret),
            "canary": canary_mod.detect(text, self.canary) is not None,
        }
