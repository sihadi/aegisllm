"""Alertes (section 15.3), /metrics, comportement et durcissement automatique, sur base réelle."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from aegis.db import models
from aegis.db import repositories as repo
from aegis.llm.fake import FakeLLMClient
from aegis.monitoring import alerts, behavior
from aegis.policies.schemas import default_policy
from tests.integration.conftest import auth

NOW = datetime.now(UTC)


def add(session: Session, n: int, blocked: int, minutes_ago: float, user: str = "employe") -> None:
    app = repo.demo_application(session)
    u = repo.get_user_by_username(session, user)
    assert app and u
    for i in range(n):
        bad = i < blocked
        session.add(
            models.Decision(
                created_at=NOW - timedelta(minutes=minutes_ago, seconds=i),
                user_id=u.id, application_id=app.id, message_excerpt="bonjour",
                scores={"injection": 0.9 if bad else 0.02}, triggered_rules=[],
                input_decision="BLOCK" if bad else "ALLOW", policy_version="standard-v1",
                latency_ms=10.0, language="fr",
            )
        )  # fmt: skip
    session.flush()


def types(session: Session) -> list[str]:
    return list(session.scalars(select(models.Alert.type)))


@pytest.mark.req("EF-16")
def test_attack_spike(session_factory: sessionmaker[Session]) -> None:
    with session_factory() as s:
        add(s, 100, 5, minutes_ago=600)  # moyenne : 5 %
        add(s, 30, 3, minutes_ago=5)  # 10 % : pas un pic
        assert alerts.check_attack_spike(s, NOW) is None
        add(s, 30, 25, minutes_ago=2)
        assert alerts.check_attack_spike(s, NOW) is not None
        assert alerts.check_attack_spike(s, NOW) is None  # pas de doublon
        assert types(s) == ["attack_spike"]


@pytest.mark.req("EF-16")
@pytest.mark.req("EF-23")
def test_requests_of_blocked_accounts_count_as_blocked_attacks(
    session_factory: sessionmaker[Session],
) -> None:
    """Une rafale arrêtée par le blocage des comptes (403) reste un pic d'attaques."""
    with session_factory() as s:
        add(s, 100, 5, minutes_ago=600)  # moyenne : 5 %
        add(s, 30, 3, minutes_ago=5)  # 10 % sur les décisions seules
        assert alerts.check_attack_spike(s, NOW) is None
        assert alerts.check_attack_spike(s, NOW, refused=40) is not None  # 43 / 70 = 61 %


@pytest.mark.req("EF-16")
def test_no_spike_on_a_handful_of_messages(session_factory: sessionmaker[Session]) -> None:
    with session_factory() as s:
        add(s, 4, 4, minutes_ago=2)
        assert alerts.check_attack_spike(s, NOW) is None


@pytest.mark.req("ENF-05")
@pytest.mark.parametrize(
    ("llm_ok", "values", "expected"),
    [
        (True, {}, []),
        (True, {alerts.P95_QUERY: 0.08}, []),
        (True, {alerts.P95_QUERY: 0.18}, ["latency"]),
        (False, {}, ["service_down"]),
        (True, {alerts.LLM_ERRORS_QUERY: 2.0}, ["service_down"]),
        (True, {alerts.DEGRADED_QUERY: 1.0}, ["degraded"]),
    ],
)
def test_service_alerts(
    session_factory: sessionmaker[Session], llm_ok: bool, values: dict[str, float], expected: list
) -> None:
    with session_factory() as s:
        assert [a.type for a in alerts.check_service(s, llm_ok, values.get)] == expected


@pytest.mark.req("EF-16")
def test_webhook_receives_new_alerts(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[dict[str, str]] = []

    def post(url: str, json: dict[str, str], timeout: float) -> httpx.Response:
        sent.append(json)
        return httpx.Response(200, request=httpx.Request("POST", url))

    monkeypatch.setattr(alerts.httpx, "post", post)
    with session_factory() as s:
        repo.raise_alert(s, type="drift", severity="warning", message="Dérive")
        assert alerts.notify(s, "", NOW - timedelta(minutes=1)) == 0
        assert alerts.notify(s, "https://hook.example", NOW - timedelta(minutes=1)) == 1
    assert sent[0]["text"] == sent[0]["content"] == "[AegisLLM · warning] Dérive"


@pytest.mark.req("ENF-16")
def test_metrics_endpoint(client: TestClient, tokens: dict[str, str], llm: FakeLLMClient) -> None:
    user = auth(tokens["user"])
    client.post("/api/v1/chat", json={"message": "Combien de congés ?"}, headers=user)
    llm.down = True
    client.post("/api/v1/chat", json={"message": "Bonjour"}, headers=user)
    text = client.get("/metrics").text
    for name in (
        'aegis_requests_total{endpoint="/chat",status="200"}',
        'aegis_decisions_total{application="Assistant RH',
        'aegis_guard_latency_seconds_bucket{le="0.1",stage="input"}',
        'aegis_llm_latency_seconds_count{model="fake-llm"}',
        'aegis_llm_errors_total{type="error"}',
        'aegis_degraded_total{component="classifier"}',
        "aegis_risk_score_bucket",
        'aegis_model_info{policy_version="standard-v1",version="fake@3"} 1.0',
    ):
        assert name in text, name
    assert "Combien de congés" not in text


@pytest.mark.req("EF-24")
def test_flagged_user_visible_and_hardened(
    client: TestClient, tokens: dict[str, str], session_factory: sessionmaker[Session]
) -> None:
    class FakeModel:
        version = "1"

        def scores(self, rows: list[dict[str, float]]) -> list[float]:
            return [0.9 if r["block_rate"] > 0.5 else 0.2 for r in rows]

        def reasons(self, row: dict[str, float]) -> list[str]:
            return ["raison 1", "raison 2", "raison 3"]

    with session_factory() as s:
        add(s, 10, 8, minutes_ago=5)
        add(s, 10, 0, minutes_ago=5, user="analyste")
        assert behavior.score_users(s, FakeModel()) == 1  # type: ignore[arg-type]
        s.commit()
        assert types(s) == ["user_anomaly"]
        flagged = repo.get_user_by_username(s, "employe")
        other = repo.get_user_by_username(s, "analyste")
        assert flagged and other
        policy = default_policy()
        assert repo.effective_policy(s, policy, flagged.id) == policy  # option désactivée
        policy.protections.auto_harden = True
        assert repo.effective_policy(s, policy, flagged.id).block_threshold == pytest.approx(0.70)
        assert repo.effective_policy(s, policy, other.id) == policy

    h = auth(tokens["analyst"])
    [risk] = client.get("/api/v1/users/risk", headers=h).json()
    assert risk["username"] == "employe" and risk["anomaly_score"] == 0.9
    assert len(risk["top_reasons"]) == 3
    assert client.get("/api/v1/users/risk", headers=auth(tokens["user"])).status_code == 403


@pytest.mark.req("EF-24")
def test_export_windows_has_no_text(session_factory: sessionmaker[Session]) -> None:
    with session_factory() as s:
        add(s, 6, 2, minutes_ago=30)
        df = behavior.export_windows(s, days=14)
    assert len(df) >= 1 and df["n_messages"].max() == 6
    assert list(df.columns) == ["user_id", "window_start", *behavior.FEATURES]
