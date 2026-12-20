"""Journal d'audit (EF-17) : GET /audit (filtres) et GET /audit/export (CSV), admin seulement."""

from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from aegis.db import repositories as repo
from api.deps import DbSession, Principal, require_role
from api.schemas import ERRORS, AuditEntry

router = APIRouter(prefix="/audit", tags=["audit"])


def _cell(value: object) -> str:
    """Neutralise l'injection de formule dans un tableur (=, +, -, @ en début de cellule)."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in {"=", "+", "-", "@", "\t", "\r"} else text


AdminOnly = Annotated[Principal, Depends(require_role("admin"))]


class AuditFilters:
    def __init__(
        self,
        action: Annotated[str | None, Query(max_length=64, examples=["auth.login"])] = None,
        actor_id: uuid.UUID | None = None,
        target_type: Annotated[str | None, Query(max_length=32)] = None,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> None:
        self.action, self.actor_id, self.target_type = action, actor_id, target_type
        self.since, self.until = since, until

    def kwargs(self) -> dict[str, object]:
        return vars(self)


@router.get(
    "",
    response_model=list[AuditEntry],
    responses={k: ERRORS[k] for k in (400, 401, 403)},
    summary="Entrées du journal d'audit, les plus récentes d'abord",
)
def list_audit(
    db: DbSession,
    _: AdminOnly,
    filters: Annotated[AuditFilters, Depends()],
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[AuditEntry]:
    rows = repo.list_audit(db, limit=limit, offset=offset, **filters.kwargs())  # type: ignore[arg-type]
    return [AuditEntry.model_validate(r) for r in rows]


@router.get(
    "/export",
    responses={200: {"content": {"text/csv": {}}}, **{k: ERRORS[k] for k in (400, 401, 403)}},
    summary="Export CSV du journal d'audit (mêmes filtres)",
)
def export_audit(
    db: DbSession, _: AdminOnly, filters: Annotated[AuditFilters, Depends()]
) -> StreamingResponse:
    rows = repo.list_audit(db, limit=100_000, **filters.kwargs())  # type: ignore[arg-type]
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        ["created_at", "actor_id", "action", "target_type", "target_id", "before", "after"]
    )
    for r in rows:
        values = [
            r.created_at.isoformat(),
            r.actor_id,
            r.action,
            r.target_type,
            r.target_id,
            json.dumps(r.before, ensure_ascii=False) if r.before else "",
            json.dumps(r.after, ensure_ascii=False) if r.after else "",
        ]
        writer.writerow([_cell(v) for v in values])
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="audit.csv"'},
    )
