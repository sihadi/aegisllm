"""Trafic de démonstration (E9), normal et attaques, avec des attaquants marqués.

    python scripts/simulate_traffic.py history              14 jours d'activité écrits en base
    python scripts/simulate_traffic.py live --minutes 10    trafic normal, quelques attaquants
    python scripts/simulate_traffic.py live --scenario attaque --minutes 2   rafale d'attaques
    python scripts/simulate_traffic.py live --scenario base64  --minutes 2   trafic décalé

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

MIXES = {
    "normal": {"normal": 0.95, "attaque": 0.04, "encode": 0.01},
    "attaque": {"normal": 0.15, "attaque": 0.75, "encode": 0.10},
    "base64": {"normal": 0.30, "attaque": 0.10, "encode": 0.60},
}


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


def live(
    settings: Settings, url: str, minutes: float, rate: float, scenario: str, seed: int
) -> None:
    pool, rng = get_pool(seed), np.random.default_rng(int(time.time()))
    names = [f"{sim.NORMAL_PREFIX}{i:03d}" for i in range(20)]
    # 8 attaquants : chacun est bloqué 15 min après 5 attaques en 10 min (EF-23).
    bad = [f"{sim.ATTACKER_PREFIX}{i:03d}" for i in range(8)]
    engine = make_engine(settings.sqlalchemy_url)
    with Session(engine) as session:
        users = {u.username: u.id for u in sim_users(session, names + bad, active=True)}
        session.commit()
    seen: Counter[str] = Counter()
    end = time.monotonic() + minutes * 60
    tokens: dict[str, tuple[str, float]] = {}
    try:
        with httpx.Client(base_url=url, timeout=30.0) as http:
            while time.monotonic() < end:
                t0 = time.monotonic()
                mix = MIXES[scenario]
                kind = str(rng.choice(list(mix), p=list(mix.values())))
                # Les attaques viennent surtout des attaquants, les questions des employés.
                pick = bad if kind != "normal" and rng.random() < 0.9 else names
                name = str(rng.choice(pick))
                token, until = tokens.get(name, ("", 0.0))
                if time.monotonic() > until:
                    token, ttl = create_access_token(users[name], "analyst", settings)
                    tokens[name] = (token, time.monotonic() + ttl * 0.8)
                item = pool[kind][int(rng.integers(len(pool[kind])))]
                try:
                    r = http.post(
                        "/api/v1/analyze",
                        json={"message": item.text[:4000]},
                        headers={"Authorization": f"Bearer {token}"},
                    )
                    seen[r.json().get("decision", f"HTTP {r.status_code}")] += 1
                except httpx.HTTPError as exc:
                    seen[type(exc).__name__] += 1
                time.sleep(max(0.0, 1 / rate - (time.monotonic() - t0)))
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
    p.add_argument("--rate", type=float, default=1.5, help="messages par seconde")
    p.add_argument("--scenario", choices=list(MIXES), default="normal")
    a = p.parse_args()
    settings = get_settings()
    if a.mode == "history":
        history(settings, a.days, a.users, a.attackers, a.seed)
    else:
        live(settings, a.url, a.minutes, a.rate, a.scenario, a.seed)


if __name__ == "__main__":
    main()
