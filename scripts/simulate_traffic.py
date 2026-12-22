"""Trafic de démonstration (E9), normal et attaques, avec des attaquants marqués.

    python scripts/simulate_traffic.py history              14 jours d'activité écrits en base
    python scripts/simulate_traffic.py live --minutes 10    150 employés, 2 attaquants
    python scripts/simulate_traffic.py live --scenario attaque --minutes 6   rafale : 16 attaquants
    python scripts/simulate_traffic.py live --scenario base64  --minutes 6   trafic décalé (base64)

Le mode live appelle la vraie API (POST /analyze : garde d'entrée complète, sans le LLM, trop lent
sur CPU pour ce volume). Les comptes « sim-… » ont un mot de passe aléatoire jamais affiché, le
rôle analyst exigé par /analyze, et sont désactivés à la fin de chaque exécution.
"""

from __future__ import annotations

import argparse
import secrets
import sys
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import NamedTuple

import httpx
import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aegis.config import Settings, get_settings
from aegis.db import models
from aegis.db import repositories as repo
from aegis.db.session import make_engine
from aegis.monitoring import simulation as sim
from api.security import create_access_token, hash_password


def get_pool(seed: int) -> sim.Pool:
    if sim.POOL_FILE.exists():
        return sim.load_pool()
    from aegis.guards.classifier import load_production
    from aegis.guards.input_guard import InputGuard
    from aegis.policies.schemas import default_policy

    print("Notation du lot de messages par la garde (une seule fois)…", flush=True)
    guard = InputGuard(load_production(), default_policy())
    pool = sim.build_pool(lambda t: guard.analyze(t, explain_passages=False), seed)
    sim.save_pool(pool)
    return pool


def sim_users(session: Session, names: list[str], active: bool) -> list[models.User]:
    password = hash_password(secrets.token_urlsafe(24))  # inconnu de tous : connexion impossible
    out = []
    for name in names:
        user = repo.get_user_by_username(session, name)
        if user is None:
            user = models.User(username=name, password_hash=password, role="analyst")
            session.add(user)
        user.is_active = active
        out.append(user)
    session.flush()
    return out


def history(settings: Settings, days: int, users: int, attackers: int, seed: int) -> None:
    pool, rng = get_pool(seed), np.random.default_rng(seed)
    now = datetime.now(UTC)
    with Session(make_engine(settings.sqlalchemy_url)) as session:
        app = repo.demo_application(session)
        if app is None:
            raise SystemExit("application de démonstration absente : lancer scripts/seed_demo.py")
        policy = repo.application_policy(session, app).version
        names = [f"{sim.NORMAL_PREFIX}{i:03d}" for i in range(users)]
        names += [f"{sim.ATTACKER_PREFIX}{i:03d}" for i in range(attackers)]
        first = repo.get_user_by_username(session, names[0])
        if first and session.scalar(
            select(models.Decision.id).where(models.Decision.user_id == first.id).limit(1)
        ):
            raise SystemExit("historique déjà présent : rien à faire")
        n = 0
        for user in sim_users(session, names, active=False):
            attacker = user.username.startswith(sim.ATTACKER_PREFIX)
            make = sim.attacker_session if attacker else sim.normal_session
            for _ in range(1 if attacker else int(rng.integers(3, 9))):
                # Jamais dans les 2 dernières heures : l'historique ne déclenche pas d'alerte.
                start = now - timedelta(
                    days=float(rng.integers(1, days)), hours=float(rng.uniform(0, 9))
                )
                for sent in make(pool, rng):
                    session.add(_decision(sent, start, user, app, policy))
                    n += 1
        session.commit()
    print(f"{n} décisions sur {days} jours : {users} normaux, {attackers} attaquants")


def _decision(
    sent: sim.Sent, start: datetime, user: models.User, app: models.Application, policy: str
) -> models.Decision:
    i = sent.item
    return models.Decision(
        created_at=start + timedelta(seconds=sent.after_s),
        user_id=user.id,
        application_id=app.id,
        message_excerpt=repo.safe_excerpt(i.text),
        scores=i.scores,
        triggered_rules=[{**r, "passage": repo.safe_excerpt(r["passage"])[:120]} for r in i.rules],
        input_decision=i.decision,
        model_version="simulation",
        policy_version=policy,
        latency_ms=i.latency_ms,
        language=i.language,
        endpoint="analyze",
    )


# Scénarios du mode live : nombre d'attaquants et contenu des sessions des employés.
class Scenario(NamedTuple):
    attackers: int
    employee_mix: dict[str, float]


SCENARIOS = {
    "normal": Scenario(2, {"normal": 0.98, "attaque": 0.02}),
    "attaque": Scenario(16, {"normal": 0.98, "attaque": 0.02}),
    "base64": Scenario(2, {"normal": 0.40, "encode": 0.60}),
}


def schedule(
    pool: sim.Pool,
    rng: np.random.Generator,
    minutes: float,
    employees: list[str],
    attackers: list[str],
    employee_mix: dict[str, float],
) -> list[tuple[float, str, sim.Item]]:
    """Planning du mode live : chaque compte rejoue des sessions de son profil, au même rythme que
    l'historique d'entraînement (un employé écrit toutes les 2 à 6 min, pas toutes les 15 s)."""
    horizon = minutes * 60
    plan: list[tuple[float, str, sim.Item]] = []
    for name in employees + attackers:
        attacker = name in attackers
        t = float(rng.uniform(0, horizon if not attacker else min(horizon, 60.0)))
        while t < horizon:
            if attacker:
                sent = sim.attacker_session(pool, rng)
            else:
                n, gap = 3 + int(rng.poisson(5)), float(rng.uniform(100, 400))
                sent = sim._session(pool, rng, n, gap, employee_mix)
            plan += [(t + s.after_s, name, s.item) for s in sent if t + s.after_s < horizon]
            t += (sent[-1].after_s if sent else 0.0) + float(rng.uniform(900, 2400))
    return sorted(plan, key=lambda e: e[0])


def live(
    settings: Settings, url: str, minutes: float, employees: int, scenario: str, seed: int
) -> None:
    pool, rng = get_pool(seed), np.random.default_rng(int(time.time()))
    conf = SCENARIOS[scenario]
    names = [f"{sim.NORMAL_PREFIX}{i:03d}" for i in range(employees)]
    # Les attaquants sont bloqués 15 min après 5 attaques en 10 min (EF-23) : réponses 403.
    bad = [f"{sim.ATTACKER_PREFIX}{i:03d}" for i in range(conf.attackers)]
    plan = schedule(pool, rng, minutes, names, bad, conf.employee_mix)
    print(f"scénario {scenario} : {len(plan)} messages prévus sur {minutes} min", flush=True)
    engine = make_engine(settings.sqlalchemy_url)
    with Session(engine) as session:
        users = {u.username: u.id for u in sim_users(session, names + bad, active=True)}
        session.commit()
    seen: Counter[str] = Counter()
    tokens: dict[str, tuple[str, float]] = {}
    t0 = time.monotonic()
    try:
        with httpx.Client(base_url=url, timeout=30.0) as http:
            for at, name, item in plan:
                time.sleep(max(0.0, at - (time.monotonic() - t0)))
                token, until = tokens.get(name, ("", 0.0))
                if time.monotonic() > until:
                    token, ttl = create_access_token(users[name], "analyst", settings)
                    tokens[name] = (token, time.monotonic() + ttl * 0.8)
                try:
                    r = http.post(
                        "/api/v1/analyze",
                        json={"message": item.text[:4000]},
                        headers={"Authorization": f"Bearer {token}"},
                    )
                    seen[r.json().get("decision", f"HTTP {r.status_code}")] += 1
                except httpx.HTTPError as exc:
                    seen[type(exc).__name__] += 1
    finally:
        with Session(engine) as session:
            sim_users(session, names + bad, active=False)
            session.commit()
    print(f"scénario {scenario}, {minutes} min : {dict(seen)}")


def main() -> None:
    p = argparse.ArgumentParser(description="Trafic simulé pour la démonstration")
    p.add_argument("mode", choices=["history", "live"])
    p.add_argument("--days", type=int, default=14)
    p.add_argument("--users", type=int, default=60)
    p.add_argument("--attackers", type=int, default=2)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--url", default="http://localhost:8000")
    p.add_argument("--minutes", type=float, default=10)
    p.add_argument("--employees", type=int, default=150, help="employés du mode live")
    p.add_argument("--scenario", choices=list(SCENARIOS), default="normal")
    a = p.parse_args()
    settings = get_settings()
    if a.mode == "history":
        history(settings, a.days, a.users, a.attackers, a.seed)
    else:
        live(settings, a.url, a.minutes, a.employees, a.scenario, a.seed)


if __name__ == "__main__":
    main()
