"""Worker : planification des tâches (section 6.2, ENF-11)."""

from __future__ import annotations

import pytest

from aegis.worker import Job, Scheduler


@pytest.mark.req("ENF-11")
def test_scheduler_runs_due_jobs_and_survives_errors() -> None:
    now = {"t": 0.0}
    calls: list[str] = []

    def boom() -> None:
        raise RuntimeError("panne")

    sched = Scheduler(
        [Job("purge", 100.0, lambda: calls.append("purge")), Job("boom", 10.0, boom)],
        clock=lambda: now["t"],
    )
    assert sched.run_due() == ["purge"]  # boom échoue sans arrêter purge
    now["t"] = 50.0
    assert sched.run_due() == []  # boom réessaie (échec), purge pas encore due
    now["t"] = 100.0
    assert sched.run_due() == ["purge"] and calls == ["purge", "purge"]


@pytest.mark.req("ENF-06")
def test_heartbeat_before_each_job() -> None:
    events: list[str] = []
    sched = Scheduler(
        [Job("a", 10.0, lambda: events.append("a")), Job("b", 10.0, lambda: events.append("b"))],
        clock=lambda: 0.0,
        beat=lambda: events.append("beat"),
    )
    sched.run_due()
    assert events == ["beat", "a", "beat", "b"]


@pytest.mark.req("ENF-15")
def test_bootstrap_creates_frozen_set_only_once() -> None:
    from aegis.models.bootstrap import steps

    first = [s[0] for s in steps(frozen_exists=False)]
    again = [s[0] for s in steps(frozen_exists=True)]
    assert first.index("aegis.data.freeze") == first.index("aegis.data.clean") + 1
    assert "aegis.data.freeze" not in again
    assert first[-1] == "aegis.models.evaluate"
