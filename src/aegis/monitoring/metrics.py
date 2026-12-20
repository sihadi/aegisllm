"""Métriques Prometheus (section 15). La route /metrics et les tableaux Grafana arrivent en E9 ;
les compteurs sont déjà incrémentés par l'API depuis E5."""

from __future__ import annotations

from prometheus_client import Counter, Histogram

LLM_REQUESTS = Counter(
    "aegis_llm_requests_total", "Appels au LLM par résultat", ["endpoint", "status"]
)
LLM_LATENCY = Histogram(
    "aegis_llm_latency_seconds",
    "Durée des appels au LLM",
    buckets=(0.5, 1, 2, 5, 10, 20, 30, 60),
)
DEGRADED = Counter("aegis_degraded_total", "Passages en mode dégradé (section 10.3)", ["component"])
DECISIONS = Counter(
    "aegis_decisions_total", "Décisions des gardes", ["endpoint", "stage", "decision"]
)
