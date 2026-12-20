"""Traces Langfuse : lot d'ingestion, authentification, et aucune panne propagée."""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime

import httpx
import pytest

from aegis.monitoring.tracing import LangfuseTracer, NoopTracer, build_batch, make_tracer

KWARGS = {
    "name": "aegis.chat",
    "messages": [{"role": "system", "content": "[CANARY]"}, {"role": "user", "content": "Bonjour"}],
    "output": "Réponse",
    "model": "llama3.2:3b",
    "latency_ms": 1500.0,
    "decision_id": "91ac2b6e3c1f4d7a9b1e2f3a4b5c6d7e",
}


@pytest.mark.req("ENF-16")
def test_batch_links_trace_and_generation_to_decision() -> None:
    now = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)
    trace, gen = build_batch(**KWARGS, metadata={"policy_version": "standard-v1"}, now=now)["batch"]
    assert trace["type"] == "trace-create" and gen["type"] == "generation-create"
    assert trace["body"]["id"] == KWARGS["decision_id"] == gen["body"]["traceId"]
    assert trace["body"]["input"] == "Bonjour" and gen["body"]["input"] == KWARGS["messages"]
    assert gen["body"]["model"] == "llama3.2:3b"
    assert gen["body"]["startTime"] == "2026-12-20T11:59:58.500000Z"
    assert gen["body"]["endTime"] == "2026-12-20T12:00:00Z"
    assert trace["body"]["metadata"] == {
        "decision_id": KWARGS["decision_id"],
        "policy_version": "standard-v1",
    }


@pytest.mark.req("ENF-16")
def test_langfuse_tracer_posts_with_basic_auth() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(207, json={"successes": [], "errors": []})

    tracer = LangfuseTracer("http://langfuse:3000/", "pk-lf-x", "sk-lf-y",
                            transport=httpx.MockTransport(handler), background=False)  # fmt: skip
    tracer.trace_llm(**KWARGS)
    [req] = seen
    assert str(req.url) == "http://langfuse:3000/api/public/ingestion"
    assert req.headers["authorization"] == "Basic " + base64.b64encode(b"pk-lf-x:sk-lf-y").decode()
    assert len(json.loads(req.content)["batch"]) == 2


def test_langfuse_down_never_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refusé", request=request)

    tracer = LangfuseTracer("http://x", "pk", "sk", transport=httpx.MockTransport(handler))
    future = tracer.trace_llm(**KWARGS)  # en arrière-plan
    assert future is not None
    future.result(timeout=5)  # terminé sans exception
    unauthorized = httpx.MockTransport(lambda _: httpx.Response(401))
    refused = LangfuseTracer("http://x", "pk", "sk", transport=unauthorized, background=False)
    refused.trace_llm(**KWARGS)


def test_make_tracer_without_keys_is_noop() -> None:
    assert isinstance(make_tracer("http://x", "", ""), NoopTracer)
    assert isinstance(make_tracer("http://x", "pk", "sk"), LangfuseTracer)
    assert NoopTracer().trace_llm(**KWARGS) is None
