"""Métriques Prometheus (section 15.1).

L'API expose les siennes sur `/metrics` (réseau interne : Nginx ne relaie pas cette route) ; le
worker expose les siennes (dérive, comportement, file de revue, état des services) sur le port
`WORKER_METRICS_PORT`.
"""

from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram

WORKER_METRICS_PORT = 9100
_SCORE_BUCKETS = tuple(i / 10 for i in range(1, 11))

REQUESTS = Counter("aegis_requests_total", "Requêtes HTTP de l'API", ["endpoint", "status"])
DECISIONS = Counter(
    "aegis_decisions_total",
    "Décisions des gardes",
    ["stage", "decision", "category", "application"],
)
GUARD_LATENCY = Histogram(
    "aegis_guard_latency_seconds",
    "Durée des gardes",
    ["stage"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.15, 0.25, 0.5, 1, 2.5),
)
LLM_LATENCY = Histogram(
    "aegis_llm_latency_seconds",
    "Durée des appels au LLM",
    ["model"],
    buckets=(0.5, 1, 2, 5, 10, 20, 30, 60),
)
LLM_ERRORS = Counter("aegis_llm_errors_total", "Appels au LLM en échec", ["type"])
BLOCKED_USER_REQUESTS = Counter(
    "aegis_blocked_user_requests_total",
    "Requêtes refusées car le compte est bloqué après des attaques répétées (EF-23)",
)
DEGRADED = Counter("aegis_degraded_total", "Passages en mode dégradé (section 10.3)", ["component"])
RISK_SCORE = Histogram(
    "aegis_risk_score", "Score de risque des messages", ["application"], buckets=_SCORE_BUCKETS
)
MODEL_INFO = Gauge(
    "aegis_model_info", "Versions en service (valeur 1)", ["version", "policy_version"]
)

# Calculées par le worker.
DRIFT_SCORE = Gauge("aegis_drift_score", "Distance au jeu de référence", ["feature"])
REVIEW_QUEUE = Gauge("aegis_review_queue_size", "Messages en attente de revue")
USER_ANOMALY_SCORE = Histogram(
    "aegis_user_anomaly_score",
    "Score d'anomalie du comportement des utilisateurs",
    ["application"],
    buckets=_SCORE_BUCKETS,
)
USER_ANOMALIES = Counter(
    "aegis_user_anomalies_total", "Utilisateurs signalés pour comportement anormal", ["application"]
)
# Compléments pour les tableaux « Service » et « Sécurité ».
SERVICE_UP = Gauge("aegis_service_up", "1 si le service répond", ["service"])
BLOCKED_USERS = Gauge("aegis_blocked_users", "Utilisateurs bloqués en ce moment")

for _kind in ("timeout", "error"):  # séries présentes à 0 : les alertes voient la 1re erreur
    LLM_ERRORS.labels(_kind)
for _component in ("classifier", "output_guard"):
    DEGRADED.labels(_component)


def set_model_info(version: str | None, policy_version: str) -> None:
    """Une seule série : l'ancienne version disparaît après une promotion."""
    MODEL_INFO.clear()
    MODEL_INFO.labels(version or "aucun", policy_version).set(1)


def observe_input(
    application: str, decision: str, category: str | None, risk: float, latency_ms: float
) -> None:
    DECISIONS.labels("input", decision, category or "normal", application).inc()
    RISK_SCORE.labels(application).observe(risk)
    GUARD_LATENCY.labels("input").observe(latency_ms / 1000)


def observe_output(application: str, decision: str, latency_ms: float) -> None:
    category = "normal" if decision == "ALLOW" else "fuite"
    DECISIONS.labels("output", decision, category, application).inc()
    GUARD_LATENCY.labels("output").observe(latency_ms / 1000)
