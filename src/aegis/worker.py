"""Worker (section 6.2) : tâches longues et planifiées, hors du chemin des requêtes.

Même image que l'API : purge des décisions de plus de 30 jours (ENF-11), alertes chaque minute
(section 15.3), dérive toutes les 6 h (15.4), comportement toutes les 15 min (9.4). Battement de
cœur pour le health check Docker ; métriques Prometheus sur le port 9100.

Usage : python -m aegis.worker
"""

from __future__ import annotations

import signal
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from types import FrameType

from prometheus_client import start_http_server
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from aegis.config import get_settings
from aegis.db import repositories as repo
from aegis.db.session import make_engine
from aegis.monitoring import alerts, behavior, drift
from aegis.monitoring.logging import configure_logging, get_logger
from aegis.monitoring.metrics import WORKER_METRICS_PORT

log = get_logger("aegis.worker")

HEARTBEAT = Path("/tmp/aegis-worker-heartbeat")  # noqa: S108  # nosec B108 : fichier d'état local
TICK_S = 30.0
DAY_S = 24 * 3600.0


@dataclass
class Job:
    name: str
    every_s: float
    action: Callable[[], object]
    next_at: float = 0.0  # 0 : première exécution au démarrage


@dataclass
class Scheduler:
    jobs: list[Job]
    clock: Callable[[], float] = time.monotonic
    stopped: bool = field(default=False)
    # Appelé avant chaque tâche : le battement de cœur reste frais même quand la première
    # tournée enchaîne toutes les tâches (dérive comprise, longue sur un CPU chargé).
    beat: Callable[[], None] = lambda: None

    def run_due(self) -> list[str]:
        """Lance les tâches arrivées à échéance ; une erreur n'arrête pas les autres."""
        done = []
        now = self.clock()
        for job in self.jobs:
            if now < job.next_at:
                continue
            job.next_at = now + job.every_s
            self.beat()
            try:
                result = job.action()
                log.info("tâche terminée", job=job.name, result=result)
                done.append(job.name)
            except Exception as exc:
                log.error("tâche en échec", job=job.name, error=type(exc).__name__)
        return done


@lru_cache
def _engine() -> Engine:
    """Un seul moteur pour toutes les tâches (sinon une réserve de connexions par minute)."""
    return make_engine(get_settings().sqlalchemy_url)


def purge_job() -> int:
    with Session(_engine()) as session:
        n = repo.purge_old_decisions(session)
        session.commit()
    return n


class AlertsJob:
    def __init__(self) -> None:
        self.last_run = datetime.now(UTC)

    def __call__(self) -> list[str]:
        settings = get_settings()
        started = datetime.now(UTC)
        with Session(_engine()) as session:
            created = alerts.run_checks(session, settings, self.last_run)
        self.last_run = started
        return created


def drift_job() -> object:
    settings = get_settings()
    with Session(_engine()) as session:
        result = drift.run_drift(session, settings)
        session.commit()
    return result


def behavior_job() -> str:
    model = behavior.load_production()
    if model is None:
        return "aucun modèle de comportement en production"
    with Session(_engine()) as session:
        flagged = behavior.score_users(session, model)
        session.commit()
    return f"{flagged} utilisateur(s) signalé(s)"


def heartbeat() -> None:
    """Battement lu par le health check Docker (docker-compose.yml, service worker)."""
    HEARTBEAT.write_text(str(time.time()), encoding="utf-8")


def main() -> None:
    configure_logging()
    start_http_server(WORKER_METRICS_PORT)
    scheduler = Scheduler(
        [
            Job("alertes", 60.0, AlertsJob()),
            Job("comportement", 15 * 60.0, behavior_job),
            Job("derive", 6 * 3600.0, drift_job),
            Job("purge_decisions", DAY_S, purge_job),
        ],
        beat=heartbeat,
    )

    def stop(_sig: int, _frame: FrameType | None) -> None:
        scheduler.stopped = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    log.info("worker démarré", jobs=[j.name for j in scheduler.jobs])
    while not scheduler.stopped:
        heartbeat()
        scheduler.run_due()
        time.sleep(TICK_S)
    log.info("worker arrêté")


if __name__ == "__main__":
    main()
