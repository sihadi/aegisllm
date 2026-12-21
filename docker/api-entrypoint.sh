#!/bin/sh
# API : migrations de la base puis serveur. Le worker passe une autre commande (« worker »).
set -eu
case "${1:-api}" in
  api)
    alembic upgrade head
    # --proxy-headers : l'adresse du client vient de X-Forwarded-For posé par Nginx (limites
    # de débit par IP). Seul Nginx joint l'API sur le réseau interne.
    exec uvicorn api.main:build --factory --host 0.0.0.0 --port 8000 \
      --proxy-headers --forwarded-allow-ips="*" --no-server-header
    ;;
  api-dev)
    # Développement (docker-compose.override.yml) : code monté, rechargement automatique.
    alembic upgrade head
    exec uvicorn api.main:build --factory --host 0.0.0.0 --port 8000 \
      --proxy-headers --forwarded-allow-ips="*" --reload --reload-dir src --reload-dir api
    ;;
  worker)
    exec python -m aegis.worker
    ;;
  *)
    exec "$@"
    ;;
esac
