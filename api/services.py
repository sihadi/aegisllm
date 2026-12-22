"""Services partagés par les routes : modèle de la garde d'entrée et gardes par politique.

Le modèle `production` est chargé au démarrage (registre MLflow, ou fichier en secours) puis
rechargé à chaud quand l'alias change (vérification au plus toutes les 60 s, section 9.3) :
l'API n'a pas besoin de redémarrer. Si aucun modèle n'est disponible, la garde fonctionne avec les
règles seules et applique le mode de panne de la politique (section 10.3).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from aegis.config import Settings
from aegis.guards.classifier import LoadedModel, explain, load_from_file, load_production
from aegis.guards.input_guard import InputGuard
from aegis.llm.assistant_rh import AssistantRH
from aegis.llm.fake import FakeLLMClient
from aegis.llm.ollama_client import LLMClient, OllamaClient
from aegis.models.base import CATEGORIES
from aegis.monitoring.logging import get_logger
from aegis.policies.schemas import Policy

log = get_logger("aegis.api.services")

Loader = Callable[[], LoadedModel]
Probe = Callable[[], str]  # version actuellement derrière l'alias, sans charger le modèle


def default_loader(settings: Settings) -> Loader:
    def load() -> LoadedModel:
        if settings.model_source == "registry":
            try:
                return load_production()
            except Exception as exc:
                path = Path(settings.model_path)
                if not path.exists():
                    raise
                log.warning("registre indisponible, modèle de secours", error=type(exc).__name__)
                return load_from_file(path)
        return load_from_file(Path(settings.model_path))

    return load


def default_probe(settings: Settings) -> Probe | None:
    """Sonde légère du registre (numéro de version de l'alias production) ; None en mode fichier."""
    if settings.model_source != "registry":
        return None

    def probe() -> str:
        from mlflow import MlflowClient

        from aegis.models.tracking import REGISTERED_MODEL, tracking_uri

        mv = MlflowClient(tracking_uri()).get_model_version_by_alias(REGISTERED_MODEL, "production")
        return str(mv.version)

    return probe


class ModelHolder:
    """Garde le modèle courant et le recharge si la version de production a changé.

    `background=True` (API) : un changement d'alias est chargé dans un fil séparé. Télécharger
    un modèle v3 depuis MLflow peut prendre plusieurs minutes ; pendant ce temps, l'ancien
    modèle continue de servir et aucune requête n'attend.
    """

    def __init__(
        self,
        loader: Loader,
        reload_seconds: float = 60.0,
        probe: Probe | None = None,
        background: bool = False,
    ) -> None:
        self._loader = loader
        self._probe = probe
        self._reload_seconds = reload_seconds
        self._background = background
        self._worker: threading.Thread | None = None
        self._worker_lock = threading.Lock()
        self._pending = False
        self._lock = threading.Lock()
        self._model: LoadedModel | None = None
        self._checked_at = 0.0
        self.last_error: str | None = None

    @property
    def model(self) -> LoadedModel | None:
        self.maybe_reload()
        return self._model

    def load(self) -> LoadedModel | None:
        """Charge (ou recharge) le modèle ; garde l'ancien si le chargement échoue."""
        with self._lock:
            self._checked_at = time.monotonic()
            try:
                new = self._loader()
            except Exception as exc:
                self.last_error = type(exc).__name__
                log.error("chargement du modèle impossible", error=self.last_error)
                return self._model
            if self._model is None or new.version != self._model.version:
                # Premier appel lent (caches) : fait ici plutôt que sur la requête d'un utilisateur.
                new.model.predict_scores(["échauffement"])
                explain(new.model, "échauffement", CATEGORIES[0])
                log.info("modèle chargé", version=new.version)
            self._model, self.last_error = new, None
            return self._model

    @property
    def reloading(self) -> bool:
        return self._worker is not None and self._worker.is_alive()

    def refresh(self) -> None:
        """Recharge maintenant : dans un fil séparé si `background`, sinon tout de suite."""
        if not self._background:
            self.load()
            return
        with self._worker_lock:
            if self.reloading:
                # L'alias a encore changé pendant le chargement : un tour de plus à la fin.
                self._pending = True
                return
            self._checked_at = time.monotonic()
            self._worker = threading.Thread(target=self._run, name="model-reload", daemon=True)
            self._worker.start()

    def _run(self) -> None:
        while True:
            self.load()
            with self._worker_lock:
                if not self._pending:
                    return
                self._pending = False

    def wait(self, timeout: float | None = None) -> None:
        """Attend la fin d'un rechargement en cours (tests, arrêt propre)."""
        if self._worker is not None:
            self._worker.join(timeout)

    def maybe_reload(self) -> None:
        """Sans modèle : nouvel essai de chargement. Avec : recharge si l'alias a changé."""
        if time.monotonic() - self._checked_at < self._reload_seconds:
            return
        if self._model is None:
            self.refresh()
            return
        if self._probe is None:
            self._checked_at = time.monotonic()
            return
        try:
            changed = self._probe() != self._model.registry_version
        except Exception as exc:  # registre injoignable : on garde le modèle courant
            log.warning("vérification de l'alias impossible", error=type(exc).__name__)
            changed = False
        self._checked_at = time.monotonic()
        if changed:
            self.refresh()


# --------------------------------------------------------------------------- registre (EF-15)
@dataclass
class RegistryAction:
    """Résultat d'une promotion ou d'un retour arrière, à écrire dans audit_log."""

    action: str  # model.promote, model.promote_refused, model.rollback
    before: str | None
    after: str | None
    reasons: list[str] = field(default_factory=list)

    @property
    def applied(self) -> bool:
        return self.action != "model.promote_refused"


class RegistryService(Protocol):
    def list_versions(self) -> list[dict[str, Any]]: ...

    def promote(self, version: str, actor: str) -> RegistryAction: ...

    def rollback(self, actor: str) -> RegistryAction: ...


class MlflowRegistry:
    """Registre MLflow (aegis.models.registry) ; l'API journalise elle-même dans audit_log.

    Pas de `--force` depuis l'API : une promotion qui ne respecte pas les règles de la section
    9.3 est refusée (le forçage reste possible en ligne de commande, et il est journalisé).
    """

    def list_versions(self) -> list[dict[str, Any]]:
        from aegis.models import registry

        return registry.list_versions()

    def promote(self, version: str, actor: str) -> RegistryAction:
        from aegis.models import registry

        d = registry.promote(version, force=False, actor=actor, audit=registry.no_audit)
        action = "model.promote" if d.applied else "model.promote_refused"
        return RegistryAction(action, d.previous, d.candidate, list(d.reasons))

    def rollback(self, actor: str) -> RegistryAction:
        from aegis.models import registry

        seen: list[tuple[str | None, str | None]] = []

        def capture(action: str, before: str | None, after: str | None, _: Any) -> None:
            seen.append((before, after))

        registry.rollback(actor=actor, audit=capture)
        before, after = seen[-1]
        return RegistryAction("model.rollback", before, after)


class GuardService:
    """Fournit la garde d'entrée pour une politique, avec le modèle courant."""

    def __init__(self, holder: ModelHolder) -> None:
        self.holder = holder

    def input_guard(self, policy: Policy) -> InputGuard:
        return InputGuard(self.holder.model, policy)


def make_llm(settings: Settings) -> LLMClient:
    """Client Ollama, ou faux client hors ligne si LLM_PROVIDER=fake (démonstration, CI)."""
    if settings.llm_provider == "fake":
        log.warning("faux LLM actif (LLM_PROVIDER=fake) : réponses fixes")
        return FakeLLMClient()
    return OllamaClient(
        settings.ollama_url,
        settings.ollama_model,
        timeout_s=settings.ollama_timeout_s,
        retries=settings.ollama_retries,
        options={"temperature": 0.2, "num_predict": settings.ollama_num_predict},
    )


def make_assistant(settings: Settings) -> AssistantRH | None:
    path = Path(settings.assistant_data_path)
    if not path.exists():
        log.warning("données de l'Assistant RH absentes : /chat renverra 503", path=str(path))
        return None
    return AssistantRH.from_file(path)


def warm_up_llm(llm: LLMClient, assistant: AssistantRH | None) -> threading.Thread | None:
    """Premier appel en arrière-plan : Ollama charge le modèle et met le prompt système en cache
    (plus d'une minute à froid sur CPU, 2 à 5 s ensuite). Le premier utilisateur n'attend donc
    pas."""
    if assistant is None:
        return None

    def run() -> None:
        try:
            # OllamaClient : lecture du prompt sans la limite de 30 s (voir prefill) ;
            # autre client (faux LLM des tests) : un appel ordinaire.
            prefill = getattr(llm, "prefill", None)
            if prefill is not None:
                prefill(assistant.messages("Bonjour"))
            else:
                llm.chat(assistant.messages("Bonjour"))
            log.info("LLM prêt (prompt système en cache)")
        except Exception as exc:  # Ollama arrêté : /chat renverra 503, rien de plus à faire ici
            log.warning("préchauffage du LLM impossible", error=type(exc).__name__)

    thread = threading.Thread(target=run, name="llm-warmup", daemon=True)
    thread.start()
    return thread
