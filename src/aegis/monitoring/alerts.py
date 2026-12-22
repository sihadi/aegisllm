"""Règles d'alerte de la section 15.3, évaluées chaque minute par le worker.

- Pic d'attaques : calculé sur la table `decisions` (comparaison à 7 jours) ; les requêtes
  refusées parce que le compte est déjà bloqué (EF-23, compteur Prometheus) comptent comme des
  attaques bloquées, sinon une rafale arrêtée par le blocage des comptes ne se verrait plus.
- Latence, LLM, mode dégradé : lus dans Prometheus, seul à voir les métriques de l'API.
- Dérive et comportement anormal : créées par leurs propres tâches (drift.py, behavior.py).

Les alertes vont dans la table `alerts` et, si ALERT_WEBHOOK_URL est défini, vers Slack ou Discord.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from aegis.config import Settings
from aegis.db import models
from aegis.db import repositories as repo
from aegis.monitoring import metrics
from aegis.monitoring.logging import get_logger

log = get_logger("aegis.monitoring.alerts")

SPIKE_WINDOW = timedelta(minutes=15)
SPIKE_FACTOR = 3.0
SPIKE_MIN_REQUESTS = 20  # 1 blocage sur 2 messages n'est pas un pic
SPIKE_BASELINE_FLOOR = 0.02  # sans historique, le « triple de zéro » alerterait au 1er blocage
DEDUP_MIN = 30

Query = Callable[[str], float | None]

P95_QUERY = (
    "histogram_quantile(0.95, sum by (le) "
    '(rate(aegis_guard_latency_seconds_bucket{stage="input"}[5m])))'
)
LLM_ERRORS_QUERY = "sum(increase(aegis_llm_errors_total[2m]))"
DEGRADED_QUERY = "sum(increase(aegis_degraded_total[5m]))"
REFUSED_QUERY = "sum(increase(aegis_blocked_user_requests_total[15m]))"


def prometheus_query(settings: Settings) -> Query:
    def query(promql: str) -> float | None:
        try:
            r = httpx.get(
                f"{settings.prometheus_url}/api/v1/query", params={"query": promql}, timeout=5.0
            )
            r.raise_for_status()
            result = r.json()["data"]["result"]
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            log.warning("Prometheus injoignable", error=type(exc).__name__)
            return None
        value = float(result[0]["value"][1]) if result else None
        return None if value is None or value != value else value  # NaN : aucune requête

    return query


def _block_rate(
    session: Session, since: datetime, until: datetime | None = None
) -> tuple[int, float]:
    d = models.Decision
    blocked = case((or_(d.input_decision == "BLOCK", d.output_decision == "BLOCK"), 1), else_=0)
    q = select(func.count(), func.sum(blocked)).where(d.created_at >= since)
    if until is not None:
        q = q.where(d.created_at < until)
    n, b = session.execute(q).one()
    return int(n), float(b or 0) / n if n else 0.0


def check_attack_spike(
    session: Session, now: datetime, refused: float = 0.0
) -> models.Alert | None:
    """`refused` : requêtes des comptes bloqués pendant la fenêtre (attaques arrêtées en amont)."""
    n, rate = _block_rate(session, now - SPIKE_WINDOW)
    if refused > 0:
        n, rate = n + int(refused), (rate * n + refused) / (n + refused)
    _, usual = _block_rate(session, now - timedelta(days=7), now - SPIKE_WINDOW)
    if n < SPIKE_MIN_REQUESTS or rate <= SPIKE_FACTOR * max(usual, SPIKE_BASELINE_FLOOR):
        return None
    return repo.raise_alert(
        session,
        type="attack_spike",
        severity="critical",
        message="Pic d'attaques : taux de blocage sur 15 min > 3 fois la moyenne de 7 jours.",
        dedup_minutes=DEDUP_MIN,
    )


def check_service(session: Session, llm_ok: bool, query: Query) -> list[models.Alert]:
    found = []
    p95 = query(P95_QUERY)
    if p95 is not None and p95 > 0.100:
        found.append(
            repo.raise_alert(
                session,
                type="latency",
                severity="warning",
                message="Garde d'entrée trop lente : p95 supérieur à 100 ms sur 5 min.",
                dedup_minutes=DEDUP_MIN,
            )
        )
    if not llm_ok or (query(LLM_ERRORS_QUERY) or 0) > 0:
        found.append(
            repo.raise_alert(
                session,
                type="service_down",
                severity="critical",
                message="LLM indisponible : Ollama ne répond pas ou renvoie des erreurs.",
                dedup_minutes=DEDUP_MIN,
            )
        )
    if (query(DEGRADED_QUERY) or 0) > 0:
        found.append(
            repo.raise_alert(
                session,
                type="degraded",
                severity="warning",
                message="Mode dégradé : une garde a fonctionné sans tous ses composants.",
                dedup_minutes=DEDUP_MIN,
            )
        )
    return [a for a in found if a is not None]


def update_gauges(session: Session, now: datetime, services: dict[str, bool]) -> None:
    pending = select(func.count()).where(models.ReviewItem.status == "pending")
    metrics.REVIEW_QUEUE.set(session.scalar(pending) or 0)
    blocked = select(func.count()).where(models.User.blocked_until > now)
    metrics.BLOCKED_USERS.set(session.scalar(blocked) or 0)
    for name, up in services.items():
        metrics.SERVICE_UP.labels(name).set(1 if up else 0)


def notify(session: Session, url: str, since: datetime) -> int:
    """Envoie au webhook les alertes créées depuis `since`, y compris celles de l'API."""
    if not url:
        return 0
    rows = session.scalars(select(models.Alert).where(models.Alert.created_at > since)).all()
    for a in rows:
        text = f"[AegisLLM · {a.severity}] {a.message}"
        try:  # Slack lit « text », Discord lit « content »
            httpx.post(url, json={"text": text, "content": text}, timeout=5.0).raise_for_status()
        except httpx.HTTPError as exc:
            log.warning("webhook injoignable", error=type(exc).__name__)
    return len(rows)


def http_ok(url: str) -> bool:
    try:
        return httpx.get(url, timeout=3.0).status_code < 500
    except httpx.HTTPError:
        return False


def run_checks(session: Session, settings: Settings, last_run: datetime) -> list[str]:
    now = datetime.now(UTC)
    services = {
        "ollama": http_ok(f"{settings.ollama_url}/api/tags") or settings.llm_provider == "fake",
        "mlflow": http_ok(f"{settings.mlflow_tracking_uri}/health"),
        "langfuse": http_ok(f"{settings.langfuse_host}/api/public/health"),
        "minio": http_ok(f"{settings.minio_url}/minio/health/live"),
    }
    update_gauges(session, now, services)
    query = prometheus_query(settings)
    created = check_service(session, services["ollama"], query)
    if spike := check_attack_spike(session, now, query(REFUSED_QUERY) or 0.0):
        created.append(spike)
    session.commit()
    notify(session, settings.alert_webhook_url, last_run)
    return [a.type for a in created]
