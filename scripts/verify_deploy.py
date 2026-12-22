"""Vérifie les critères d'acceptation d'E8 sur la stack lancée par `make up` (ENF-06, ENF-08).

1. Tous les services sont « healthy » (ou terminés avec succès pour minio-init).
2. Seuls les ports 80 et 443 sont publiés sur l'hôte.
3. Le port 80 redirige vers HTTPS ; les en-têtes de sécurité sont présents ; l'API répond
   derrière Nginx et /metrics n'est pas relayée.
4. Un service tué à la main redémarre seul (option --restart, qui tue l'interface).

Usage : python scripts/verify_deploy.py [--restart] [--project aegisllm]
"""

from __future__ import annotations

import argparse
import json
import subprocess  # nosec B404 : commandes docker fixes
import sys
import time
from typing import Any

import httpx

HEADERS = (
    "strict-transport-security",
    "x-content-type-options",
    "x-frame-options",
    "content-security-policy",
)
ONE_SHOT = {"minio-init"}
OK, KO = "OK ", "ÉCHEC"


def docker(*args: str) -> str:
    out = subprocess.run(  # noqa: S603  # nosec B603 B607 : arguments fixes
        ["docker", *args],  # noqa: S607
        capture_output=True,
        text=True,
        encoding="utf-8",  # Docker écrit en UTF-8 ; la console Windows lirait en cp1252
        errors="replace",
        check=True,
        timeout=120,
    )
    return out.stdout


def services(project: str) -> list[dict[str, object]]:
    raw = docker(
        "compose", "-p", project, "-f", "docker-compose.yml", "ps", "-a", "--format", "json"
    )
    # Selon la version de Docker : un tableau JSON, ou un objet par ligne.
    raw = raw.strip()
    rows = json.loads(raw) if raw.startswith("[") else [json.loads(x) for x in raw.splitlines()]
    return rows


def check_health(project: str) -> bool:
    good = True
    for s in sorted(services(project), key=lambda s: str(s["Service"])):
        name, state, health = s["Service"], s["State"], s.get("Health") or "-"
        if name in ONE_SHOT:
            ok = state == "exited" and s.get("ExitCode") == 0
        else:
            ok = state == "running" and health == "healthy"
        good &= ok
        print(f"  [{OK if ok else KO}] {name:<12} {state} / {health}")
    return good


def check_ports(project: str) -> bool:
    published = set()
    for s in services(project):
        publishers: list[dict[str, Any]] = s.get("Publishers") or []  # type: ignore[assignment]
        for p in publishers:
            if p.get("PublishedPort"):
                published.add(int(p["PublishedPort"]))
    ok = published == {80, 443}
    print(f"  [{OK if ok else KO}] ports publiés : {sorted(published)}")
    return ok


def check_http(host: str) -> bool:
    good = True
    with httpx.Client(verify=False, timeout=15.0) as http:  # noqa: S501  # nosec B501 : auto-signé
        r = http.get(f"http://{host}/", follow_redirects=False)
        ok = r.status_code == 301 and r.headers.get("location", "").startswith("https://")
        good &= ok
        print(f"  [{OK if ok else KO}] http → {r.status_code} {r.headers.get('location')}")
        r = http.get(f"https://{host}/api/v1/health")
        missing = [h for h in HEADERS if h not in r.headers]
        # server_tokens off : « Server: nginx » sans numéro de version, et rien d'uvicorn.
        ok = r.status_code == 200 and not missing and r.headers.get("server", "nginx") == "nginx"
        good &= ok
        print(f"  [{OK if ok else KO}] https /api/v1/health {r.status_code}, en-têtes manquants : "
              f"{missing or 'aucun'}")  # fmt: skip
        r = http.get(f"https://{host}/metrics")
        ok = "aegis_requests_total" not in r.text
        good &= ok
        print(f"  [{OK if ok else KO}] /metrics non relayée par Nginx")
    return good


def check_restart(project: str, service: str = "ui") -> bool:
    container = docker("compose", "-p", project, "-f", "docker-compose.yml", "ps", "-q", service)
    cid = container.strip()
    before = docker("inspect", "-f", "{{.RestartCount}}", cid).strip()
    # Panne simulée : le processus principal est tué de l'extérieur (SIGKILL). `docker kill`
    # ou `docker stop` compteraient comme un arrêt manuel, que `restart: unless-stopped`
    # respecte : Docker ne redémarre pas un conteneur arrêté par l'utilisateur.
    pid = docker("inspect", "-f", "{{.State.Pid}}", cid).strip()
    docker("run", "--rm", "--pid=host", "postgres:17-alpine", "kill", "-9", pid)
    print(
        f"  {service} : processus {pid} tué (redémarrages avant : {before}), attente…", flush=True
    )
    for _ in range(60):
        time.sleep(5)
        state = docker("inspect", "-f", "{{.RestartCount}} {{.State.Status}}", cid).split()
        if int(state[0]) > int(before) and state[1] == "running":
            print(f"  [{OK}] {service} a redémarré seul ({state[0]} redémarrage(s))")
            return True
    print(f"  [{KO}] {service} n'a pas redémarré")
    return False


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--project", default="aegisllm")
    p.add_argument("--host", default="localhost")
    p.add_argument("--restart", action="store_true", help="tue l'interface et attend son retour")
    a = p.parse_args()
    results = []
    print("Services :")
    results.append(check_health(a.project))
    print("Ports :")
    results.append(check_ports(a.project))
    print("Nginx :")
    results.append(check_http(a.host))
    if a.restart:
        print("Redémarrage automatique :")
        results.append(check_restart(a.project))
    print("Résultat :", "tout est conforme" if all(results) else "au moins un critère échoue")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
