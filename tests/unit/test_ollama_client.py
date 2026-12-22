"""Client Ollama : délai, nouvelles tentatives avec attente exponentielle, erreurs claires."""

from __future__ import annotations

import json

import httpx
import pytest

from aegis.llm.ollama_client import LLMUnavailable, OllamaClient

MESSAGES = [{"role": "user", "content": "Bonjour"}]


def make_client(handler: object, retries: int = 2) -> tuple[OllamaClient, list[float]]:
    sleeps: list[float] = []
    client = OllamaClient(
        "http://ollama:11434/",
        "llama3.2:3b",
        retries=retries,
        transport=httpx.MockTransport(handler),  # type: ignore[arg-type]
        sleep=sleeps.append,
    )
    return client, sleeps


def ok(text: str = "Réponse") -> httpx.Response:
    return httpx.Response(200, json={"message": {"role": "assistant", "content": text}})


@pytest.mark.req("ENF-05")
def test_success_sends_expected_payload() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return ok("18 jours")

    client, sleeps = make_client(handler)
    reply = client.chat(MESSAGES)
    assert reply.text == "18 jours" and reply.model == "llama3.2:3b" and reply.attempts == 1
    assert sleeps == []
    payload = json.loads(seen[0].content)
    assert str(seen[0].url) == "http://ollama:11434/api/chat"
    assert payload["stream"] is False and payload["messages"] == MESSAGES
    assert payload["options"]["num_predict"] == 40
    assert "keep_alive" not in payload  # durée de maintien choisie par le serveur


@pytest.mark.req("ENF-05")
def test_retries_with_exponential_backoff_then_succeeds() -> None:
    calls = iter([httpx.Response(500), httpx.Response(503), ok()])
    client, sleeps = make_client(lambda _: next(calls))
    reply = client.chat(MESSAGES)
    assert reply.attempts == 3
    assert sleeps == [0.5, 1.0]


@pytest.mark.req("ENF-05")
def test_timeout_after_all_attempts_raises() -> None:
    count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal count
        count += 1
        raise httpx.ReadTimeout("trop lent", request=request)

    client, sleeps = make_client(handler)
    with pytest.raises(LLMUnavailable, match="3 essais"):
        client.chat(MESSAGES)
    assert count == 3 and sleeps == [0.5, 1.0]


@pytest.mark.req("ENF-05")
def test_missing_model_not_retried() -> None:
    count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal count
        count += 1
        return httpx.Response(404, json={"error": "model not found"})

    client, _ = make_client(handler)
    with pytest.raises(LLMUnavailable, match="absent"):
        client.chat(MESSAGES)
    assert count == 1


def test_client_error_not_retried() -> None:
    client, sleeps = make_client(lambda _: httpx.Response(400))
    with pytest.raises(LLMUnavailable, match="400"):
        client.chat(MESSAGES)
    assert sleeps == []


def test_malformed_body_is_retried() -> None:
    calls = iter([httpx.Response(200, json={"oops": 1}), ok("bien")])
    client, _ = make_client(lambda _: next(calls))
    assert client.chat(MESSAGES).text == "bien"


@pytest.mark.req("ENF-05")
def test_real_connection_refused() -> None:
    client = OllamaClient("http://127.0.0.1:9", "m", timeout_s=1, retries=1, sleep=lambda _: None)
    with pytest.raises(LLMUnavailable):
        client.chat(MESSAGES)
    assert client.status()[0] == "down"


@pytest.mark.req("EF-21")
@pytest.mark.parametrize(
    ("models", "expected"),
    [(["llama3.2:3b"], "ok"), (["mistral:latest"], "degraded")],
)
def test_status(models: list[str], expected: str) -> None:
    body = {"models": [{"name": m} for m in models]}
    client, _ = make_client(lambda _: httpx.Response(200, json=body))
    assert client.status()[0] == expected


def test_status_model_without_tag() -> None:
    client = OllamaClient(
        "http://x",
        "llama3",
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"models": [{"name": "llama3:latest"}]})
        ),
    )
    assert client.status() == ("ok", "llama3")


@pytest.mark.req("ENF-05")
def test_prefill_ignores_the_normal_timeout_and_generates_one_token() -> None:
    """Préchauffage : un seul essai, délai long, un seul token (le cache du prompt suffit)."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return ok("B")

    client, sleeps = make_client(handler)
    client.prefill(MESSAGES, timeout_s=600.0)
    assert len(seen) == 1 and sleeps == []
    body = json.loads(seen[0].content)
    assert body["options"]["num_predict"] == 1
    assert body["messages"] == MESSAGES
    assert seen[0].extensions["timeout"]["read"] == 600.0
