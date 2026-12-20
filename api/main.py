"""Application FastAPI d'AegisLLM. Toutes les routes sont préfixées par /api/v1.

Lancement : uvicorn api.main:build --factory --host 0.0.0.0 --port 8000
Documentation interactive : /docs (Swagger), /redoc.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session, sessionmaker

import aegis
from aegis.config import Settings, get_settings
from aegis.db.session import make_engine
from aegis.monitoring.logging import configure_logging, get_logger
from api.errors import install_error_handlers
from api.limits import limiter
from api.middleware import RequestContextMiddleware
from api.routers import analyze, audit, auth, feedback, health
from api.services import GuardService, ModelHolder, default_loader, default_probe

API_PREFIX = "/api/v1"
# Tous les routeurs de l'API : le test de contrôle d'accès parcourt leurs routes.
ROUTERS = (auth.router, analyze.router, feedback.router, health.router, audit.router)
log = get_logger("aegis.api")

DESCRIPTION = """
Pare-feu pour applications LLM : garde d'entrée (règles + classifieur), garde de sortie
(canary, données personnelles), journal des décisions et d'audit.

**Authentification** : `POST /api/v1/auth/token` renvoie un JWT à passer dans
`Authorization: Bearer …` (bouton *Authorize*). Les applications utilisent `X-API-Key`.

**Erreurs** : format unique `{"error": {"code", "message", "request_id"}}`.
"""


def create_app(
    settings: Settings | None = None,
    session_factory: sessionmaker[Session] | None = None,
    model_holder: ModelHolder | None = None,
    load_model_on_startup: bool = True,
) -> FastAPI:
    settings = settings or get_settings()
    holder = model_holder or ModelHolder(
        default_loader(settings), settings.model_reload_seconds, default_probe(settings)
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if load_model_on_startup:
            holder.load()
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
    return app


def build() -> FastAPI:
    """Point d'entrée de production (uvicorn --factory) : logs JSON puis application."""
    configure_logging()
    return create_app()
