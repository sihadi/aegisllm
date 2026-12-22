"""Application FastAPI d'AegisLLM. Toutes les routes sont préfixées par /api/v1.

Lancement : uvicorn api.main:build --factory --host 0.0.0.0 --port 8000
Documentation interactive : /docs (Swagger), /redoc.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy.orm import Session, sessionmaker

import aegis
from aegis.config import Settings, get_settings
from aegis.db import repositories as repo
from aegis.db.session import make_engine
from aegis.guards.pii import NameDetector, name_detector
from aegis.llm.assistant_rh import AssistantRH
from aegis.llm.ollama_client import LLMClient
from aegis.monitoring import metrics
from aegis.monitoring.logging import configure_logging, get_logger
from aegis.monitoring.tracing import Tracer, make_tracer
from api.errors import install_error_handlers
from api.limits import limiter
from api.middleware import RequestContextMiddleware
from api.routers import (
    analyze,
    apps,
    audit,
    auth,
    chat,
    feedback,
    health,
    models,
    monitoring,
    policies,
    redteam,
    review,
    users,
)
from api.services import (
    GuardService,
    MlflowRegistry,
    ModelHolder,
    RegistryService,
    default_loader,
    default_probe,
    make_assistant,
    make_llm,
    warm_up_llm,
)

API_PREFIX = "/api/v1"
# Tous les routeurs de l'API : le test de contrôle d'accès parcourt leurs routes.
ROUTERS = (
    auth.router,
    chat.router,
    analyze.router,
    feedback.router,
    health.router,
    monitoring.router,
    audit.router,
    models.router,
    review.router,
    policies.router,
    apps.router,
    users.router,
    redteam.router,
)
log = get_logger("aegis.api")

DESCRIPTION = """
Pare-feu pour applications LLM : garde d'entrée (règles + classifieur), LLM local (Ollama),
garde de sortie (canary, données personnelles), journal des décisions et d'audit.

**Authentification** : `POST /api/v1/auth/token` renvoie un JWT à passer dans
`Authorization: Bearer …` (bouton *Authorize*). Les applications utilisent `X-API-Key`.

**Erreurs** : format unique `{"error": {"code", "message", "request_id"}}`.
"""


def create_app(
    settings: Settings | None = None,
    session_factory: sessionmaker[Session] | None = None,
    model_holder: ModelHolder | None = None,
    load_model_on_startup: bool = True,
    warm_llm_on_startup: bool | None = None,
    llm_client: LLMClient | None = None,
    assistant: AssistantRH | None = None,
    tracer: Tracer | None = None,
    names: NameDetector | None = None,
    registry: RegistryService | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    holder = model_holder or ModelHolder(
        default_loader(settings),
        settings.model_reload_seconds,
        default_probe(settings),
        background=True,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if load_model_on_startup:
            holder.load()
        if load_model_on_startup if warm_llm_on_startup is None else warm_llm_on_startup:
            warm_up_llm(app.state.llm, app.state.assistant)
        log.info("API démarrée", model=holder.model.version if holder.model else None)
        yield

    app = FastAPI(
        title="AegisLLM API",
        version=aegis.__version__,
        description=DESCRIPTION,
        lifespan=lifespan,
        openapi_url=f"{API_PREFIX}/openapi.json",
        docs_url="/docs",
        redoc_url="/redoc",
    )
    app.state.settings = settings
    app.state.sessionmaker = session_factory or sessionmaker(
        bind=make_engine(settings.sqlalchemy_url), expire_on_commit=False
    )
    app.state.guards = GuardService(holder)
    app.state.limiter = limiter
    app.state.llm = llm_client or make_llm(settings)
    # Canary neuf à chaque démarrage (section 10.2) ; None si les données de démo manquent.
    app.state.assistant = assistant or make_assistant(settings)
    app.state.tracer = tracer or make_tracer(
        settings.langfuse_host,
        settings.langfuse_public_key,
        settings.langfuse_secret_key.get_secret_value(),
    )
    app.state.names = names or name_detector()
    app.state.registry = registry or MlflowRegistry()

    install_error_handlers(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-API-Key", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
    )
    app.add_middleware(RequestContextMiddleware, max_bytes=settings.max_request_bytes)

    for router in ROUTERS:
        app.include_router(router, prefix=API_PREFIX)
    app.add_api_route("/metrics", _metrics_route(app), include_in_schema=False)
    return app


def _metrics_route(app: FastAPI) -> Callable[[], Response]:
    """GET /metrics (ENF-16) : hors de /api/, donc jamais relayée par Nginx."""

    def prometheus_metrics() -> Response:
        policy = "inconnue"
        try:
            with app.state.sessionmaker() as db:
                if demo := repo.demo_application(db):
                    policy = repo.application_policy(db, demo).version
        except Exception as exc:  # base arrêtée : les autres métriques restent lisibles
            log.warning("politique illisible pour /metrics", error=type(exc).__name__)
        model = app.state.guards.holder.model
        metrics.set_model_info(model.version if model else None, policy)
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return prometheus_metrics


def build() -> FastAPI:
    """Point d'entrée de production (uvicorn --factory) : logs JSON puis application."""
    configure_logging()
    return create_app()
