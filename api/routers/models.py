"""Registre des modèles (EF-15) : liste, promotion et retour arrière, admin seulement.

Chaque action est écrite dans audit_log, même une promotion refusée. Après une promotion ou un
retour arrière, la garde recharge aussitôt le modèle `production`, sans redémarrer l'API
(section 9.3, point 4 : « sur appel admin »).
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Request

from aegis.db import repositories as repo
from aegis.models.registry import RegistryError
from aegis.monitoring.logging import get_logger
from api.deps import DbSession, Principal, require_role
from api.errors import ApiError
from api.schemas import ERRORS, ModelActionResponse, ModelsResponse, ModelVersionOut
from api.services import RegistryAction, RegistryService

router = APIRouter(prefix="/models", tags=["modèles"])
log = get_logger("aegis.api.models")

AdminOnly = Annotated[Principal, Depends(require_role("admin"))]
VersionPath = Annotated[str, Path(pattern=r"^[0-9]{1,6}$", examples=["3"])]


def _registry(request: Request) -> RegistryService:
    registry: RegistryService = request.app.state.registry
    return registry


def _serving(request: Request) -> str | None:
    model = request.app.state.guards.holder.model
    return str(model.version) if model else None


def _call(fn: Any, *args: Any) -> Any:
    """Appel au registre : règle non respectée -> 409, registre injoignable -> 503."""
    try:
        return fn(*args)
    except RegistryError as exc:
        raise ApiError(409, f"Action impossible : {exc}.", code="registry_conflict") from exc
    except ApiError:
        raise
    except Exception as exc:
        log.error("registre indisponible", error=type(exc).__name__)
        raise ApiError(
            503, "Registre des modèles indisponible.", code="registry_unavailable"
        ) from exc


def _audit(db: DbSession, principal: Principal, result: RegistryAction) -> None:
    repo.write_audit(
        db,
        actor_id=principal.user_id,
        action=result.action,
        target_type="model",
        target_id=result.after,
        before={"production": result.before},
        after={"production": result.after if result.applied else result.before}
        | ({"reasons": result.reasons} if result.reasons else {}),
    )
    db.commit()


@router.get(
    "",
    response_model=ModelsResponse,
    responses={k: ERRORS[k] for k in (401, 403, 503)},
    summary="Versions du classifieur, métriques et alias",
)
def list_models(request: Request, _: AdminOnly) -> ModelsResponse:
    rows = _call(_registry(request).list_versions)
    versions = [ModelVersionOut(**row) for row in sorted(rows, key=lambda r: -int(r["version"]))]
    return ModelsResponse(
        serving=_serving(request),
        loading=request.app.state.guards.holder.reloading,
        versions=versions,
    )


@router.post(
    "/{version}/promote",
    response_model=ModelActionResponse,
    responses={k: ERRORS[k] for k in (401, 403, 409, 503)},
    summary="Promouvoir une version en production (règles de la section 9.3)",
)
def promote_model(
    request: Request, db: DbSession, principal: AdminOnly, version: VersionPath
) -> ModelActionResponse:
    actor = principal.user.username if principal.user else "admin"
    result: RegistryAction = _call(_registry(request).promote, version, actor)
    _audit(db, principal, result)
    if not result.applied:
        raise ApiError(
            409, "Promotion refusée : " + " ; ".join(result.reasons) + ".", code="promotion_refused"
        )
    request.app.state.guards.holder.refresh()
    return ModelActionResponse(
        action=result.action,
        version=version,
        previous=result.before,
        reasons=result.reasons,
        serving=_serving(request),
        loading=request.app.state.guards.holder.reloading,
    )


@router.post(
    "/rollback",
    response_model=ModelActionResponse,
    responses={k: ERRORS[k] for k in (401, 403, 409, 503)},
    summary="Remettre en production la version précédente",
)
def rollback_model(request: Request, db: DbSession, principal: AdminOnly) -> ModelActionResponse:
    actor = principal.user.username if principal.user else "admin"
    result: RegistryAction = _call(_registry(request).rollback, actor)
    _audit(db, principal, result)
    request.app.state.guards.holder.refresh()
    return ModelActionResponse(
        action=result.action,
        version=str(result.after),
        previous=result.before,
        serving=_serving(request),
        loading=request.app.state.guards.holder.reloading,
    )
