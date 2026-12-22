"""Gestion des utilisateurs (EF-19), admin seulement : liste, création, rôle, désactivation.

Un administrateur ne peut ni se désactiver ni retirer son propre rôle admin : l'application
ne doit jamais se retrouver sans administrateur par erreur.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select

from aegis.db import models
from aegis.db import repositories as repo
from api.deps import DbSession, Principal, require_role
from api.errors import ApiError
from api.schemas import ERRORS, UserCreate, UserOut, UserUpdate
from api.security import WeakPasswordError, hash_password

router = APIRouter(prefix="/users", tags=["utilisateurs"])
Admin = Annotated[Principal, Depends(require_role("admin"))]


def _state(u: models.User) -> dict[str, object]:
    return {
        "username": u.username,
        "role": u.role,
        "is_active": u.is_active,
        "blocked_until": u.blocked_until.isoformat() if u.blocked_until else None,
    }


@router.get(
    "",
    response_model=list[UserOut],
    responses={k: ERRORS[k] for k in (401, 403)},
    summary="Liste des utilisateurs (sans mot de passe)",
)
def list_users(db: DbSession, _: Admin) -> list[models.User]:
    return list(db.scalars(select(models.User).order_by(models.User.username)))


@router.post(
    "",
    response_model=UserOut,
    status_code=201,
    responses={k: ERRORS[k] for k in (400, 401, 403, 409)},
    summary="Crée un utilisateur",
)
def create_user(body: UserCreate, db: DbSession, principal: Admin) -> models.User:
    if repo.get_user_by_username(db, body.username):
        raise ApiError(409, "Cet identifiant existe déjà.", code="conflict")
    try:
        password_hash = hash_password(body.password)
    except WeakPasswordError as exc:
        raise ApiError(400, str(exc), code="validation_error") from exc
    user = models.User(username=body.username, password_hash=password_hash, role=body.role)
    db.add(user)
    db.flush()
    repo.write_audit(
        db,
        actor_id=principal.user_id,
        action="user.create",
        target_type="user",
        target_id=str(user.id),
        after=_state(user),
    )
    db.commit()
    return user


@router.patch(
    "/{user_id}",
    response_model=UserOut,
    responses={k: ERRORS[k] for k in (400, 401, 403, 404)},
    summary="Change le rôle, désactive ou réactive, lève un blocage",
)
def update_user(
    user_id: uuid.UUID, body: UserUpdate, db: DbSession, principal: Admin
) -> models.User:
    user = db.get(models.User, user_id)
    if user is None:
        raise ApiError(404, "Utilisateur introuvable.")
    if user.id == principal.user_id and (
        body.is_active is False or (body.role is not None and body.role != "admin")
    ):
        raise ApiError(
            400, "Vous ne pouvez ni vous désactiver ni retirer votre rôle admin.", code="self_lock"
        )
    before = _state(user)
    if body.role is not None:
        user.role = body.role  # les jetons émis avec l'ancien rôle sont refusés (api/deps.py)
    if body.is_active is not None:
        user.is_active = body.is_active
    if body.unblock:
        user.blocked_until = None
    repo.write_audit(
        db,
        actor_id=principal.user_id,
        action="user.update",
        target_type="user",
        target_id=str(user.id),
        before=before,
        after=_state(user),
    )
    db.commit()
    return user
