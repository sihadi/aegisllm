"""État du système (EF-21) : GET /health (public) et GET /health/details (analyst, admin)."""

from __future__ import annotations

from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Request
from sqlalchemy import text

import aegis
from aegis.db import repositories as repo
from api.deps import DbSession, Principal, public, require_role
from api.schemas import ERRORS, HealthDetailsResponse, HealthResponse, ServiceStatus

router = APIRouter(prefix="/health", tags=["santé"])


@router.get(
    "",
    response_model=HealthResponse,
    dependencies=[Depends(public)],
    summary="État simple (utilisé par le health check Docker)",
)
def health() -> HealthResponse:
    return HealthResponse()


def _check_db(db: DbSession) -> ServiceStatus:
    try:
        db.execute(text("SELECT 1"))
        return ServiceStatus(status="ok")
    except Exception as exc:
        return ServiceStatus(status="down", detail=type(exc).__name__)


def _check_http(url: str, path: str) -> ServiceStatus:
    try:
        r = httpx.get(url.rstrip("/") + path, timeout=2.0)
        return ServiceStatus(status="ok" if r.status_code < 500 else "degraded")
    except httpx.HTTPError as exc:
        return ServiceStatus(status="down", detail=type(exc).__name__)


def _check_llm(request: Request) -> ServiceStatus:
    status, detail = request.app.state.llm.status()
    return ServiceStatus(status=status, detail=detail)


@router.get(
    "/details",
    response_model=HealthDetailsResponse,
    responses={k: ERRORS[k] for k in (401, 403)},
    summary="État de chaque service et versions en service",
)
def health_details(
    request: Request,
    db: DbSession,
    _: Annotated[Principal, Depends(require_role("analyst", "admin"))],
) -> HealthDetailsResponse:
    settings = request.app.state.settings
    holder = request.app.state.guards.holder
    model = holder.model
    services = {
        "api": ServiceStatus(status="ok"),
        "postgres": _check_db(db),
        "mlflow": _check_http(settings.mlflow_tracking_uri, "/health"),
        "model": ServiceStatus(status="ok")
        if model
        else ServiceStatus(status="down", detail=holder.last_error),
        "ollama": _check_llm(request),
    }
    app = repo.demo_application(db)
    policy = repo.application_policy(db, app).version if app else None
    worst = {"down", "degraded"}
    degraded = any(s.status in worst for s in services.values())
    return HealthDetailsResponse(
        status="degraded" if degraded else "ok",
        services=services,
        model_version=model.version if model else None,
        policy_version=policy,
        api_version=aegis.__version__,
    )
