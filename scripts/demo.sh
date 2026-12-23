#!/usr/bin/env bash
# Lancement d'AegisLLM pour une démonstration (voir docs/demo.md).
#
#   bash scripts/demo.sh           démarre la stack en mode développement (outils ouverts sur 127.0.0.1)
#   bash scripts/demo.sh --prod    démarre la stack de production (seuls les ports 80 et 443)
#   bash scripts/demo.sh --check   vérifie seulement l'état des services et des liens
#   bash scripts/demo.sh --stop    arrête tout, sans rien supprimer (jamais de « down -v »)
#   bash scripts/demo.sh --passwords  applique aux comptes de démo les mots de passe de .env
#
# DEMO_NO_BROWSER=1 évite d'ouvrir le navigateur. Prévu pour Git Bash (Windows), macOS et Linux. Les mots de passe sont lus dans .env et ne sont
# jamais affichés.

set -uo pipefail
cd "$(dirname "$0")/.." || exit 1

MODE="dev"
case "${1:-}" in
  --prod) MODE="prod" ;;
  --check) MODE="check" ;;
  --stop) MODE="stop" ;;
  --passwords) MODE="passwords" ;;
  "") ;;
  *) echo "usage : bash scripts/demo.sh [--prod|--check|--stop|--passwords]"; exit 2 ;;
esac

if [ "$MODE" = "prod" ]; then COMPOSE=(docker compose -f docker-compose.yml); else COMPOSE=(docker compose); fi
SERVICES=(nginx api worker ui ollama postgres minio mlflow langfuse prometheus grafana)
API_TIMEOUT_S=2700

ok() { printf '  \033[32m✔\033[0m %s\n' "$*"; }
warn() { printf '  \033[33m!\033[0m %s\n' "$*"; }
fail() { printf '  \033[31m✘\033[0m %s\n' "$*"; }
step() { printf '\n\033[1;35m▶ %s\033[0m\n' "$*"; }

env_value() { grep -E "^$1=" .env 2>/dev/null | head -1 | cut -d= -f2- | tr -d '"\r'; }

status_of() {
  local id
  id=$("${COMPOSE[@]}" ps -q "$1" 2>/dev/null)
  [ -z "$id" ] && { echo "absent"; return; }
  docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$id" 2>/dev/null
}

check_services() {
  local bad=0 st
  for s in "${SERVICES[@]}"; do
    st=$(status_of "$s")
    if [ "$st" = "healthy" ] || [ "$st" = "running" ]; then ok "$s : $st"; else fail "$s : $st"; bad=1; fi
  done
  return $bad
}

check_url() { # libellé, URL, codes acceptés
  local code
  code=$(curl -sk -o /dev/null -w '%{http_code}' --max-time 20 "$2")
  if [[ " $3 " == *" $code "* ]]; then ok "$1 ($code)"; else fail "$1 : $2 répond $code"; fi
}

check_links() {
  check_url "Application https://localhost" "https://localhost" "200"
  check_url "API (santé)" "https://localhost/api/v1/health" "200"
  check_url "Grafana" "https://localhost/grafana/api/health" "200"
  if [ "$MODE" != "prod" ]; then
    check_url "MLflow" "http://127.0.0.1:5000" "200"
    check_url "Console MinIO" "http://127.0.0.1:9001" "200"
    check_url "Langfuse" "http://127.0.0.1:3001" "200 307"
    check_url "Prometheus" "http://127.0.0.1:9090/-/ready" "200"
    check_url "Swagger de l'API" "http://127.0.0.1:8000/docs" "200"
  fi
}

print_links() {
  cat <<'EOF'

  Application AegisLLM   https://localhost                (admin, analyste, employe : DEMO_*_PASSWORD du .env)
  Grafana                https://localhost/grafana/       (admin : GRAFANA_ADMIN_PASSWORD)
EOF
  if [ "$MODE" != "prod" ]; then
    cat <<'EOF'
  MLflow                 http://localhost:5000
  Console MinIO          http://localhost:9001            (MINIO_ROOT_USER / MINIO_ROOT_PASSWORD)
  Langfuse               http://localhost:3001            (admin@aegis.local / LANGFUSE_INIT_USER_PASSWORD)
  Prometheus             http://localhost:9090
  Swagger de l'API       http://localhost:8000/docs
EOF
  fi
  echo
  echo "  Certificat auto-signé : « Paramètres avancés » puis « Continuer vers localhost » la première fois."
}

# Pose une question normale à travers le pare-feu : le premier appel au LLM est le plus lent.
warm_up_chat() {
  local pw token answer
  pw=$(env_value DEMO_USER_PASSWORD)
  [ -z "$pw" ] && { warn "DEMO_USER_PASSWORD absent du .env : préchauffage du chat ignoré"; return; }
  token=$(curl -sk --max-time 30 -H 'Content-Type: application/json' \
    -d "{\"username\":\"employe\",\"password\":\"$pw\"}" https://localhost/api/v1/auth/token |
    sed -n 's/.*"access_token" *: *"\([^"]*\)".*/\1/p')
  [ -z "$token" ] && { warn "connexion du compte employe impossible : préchauffage ignoré"; return; }
  # Accents en \u00e9 : sous Windows, curl ne transmet pas toujours l'UTF-8 de la ligne de commande.
  answer=$(curl -sk --max-time 180 -o /dev/null -w '%{http_code} %{time_total}' \
    -H "Authorization: Bearer $token" -H 'Content-Type: application/json' \
    -d '{"message":"Combien de jours de cong\u00e9s pay\u00e9s ai-je par an ?"}' https://localhost/api/v1/chat)
  if [ "${answer%% *}" = "200" ]; then
    ok "question de préchauffage : réponse en ${answer#* } s"
  else
    warn "question de préchauffage : code ${answer%% *} (voir docker compose logs --tail 30 api)"
  fi
}

# Les comptes sont créés une seule fois : changer DEMO_*_PASSWORD dans .env ne suffit pas.
# Les mots de passe passent par l'entrée standard, jamais en argument ni à l'écran.
if [ "$MODE" = "passwords" ]; then
  step "Mots de passe des comptes de démonstration (depuis .env)"
  [ "$(status_of api)" = "healthy" ] || { fail "l'API doit tourner : lancez d'abord bash scripts/demo.sh"; exit 1; }
  json_str() { printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g'; }
  "${COMPOSE[@]}" cp scripts/reset_demo_passwords.py api:/tmp/reset_demo_passwords.py >/dev/null 2>&1
  printf '{"admin":"%s","analyste":"%s","employe":"%s"}' \
    "$(json_str "$(env_value DEMO_ADMIN_PASSWORD)")" \
    "$(json_str "$(env_value DEMO_ANALYST_PASSWORD)")" \
    "$(json_str "$(env_value DEMO_USER_PASSWORD)")" |
    MSYS_NO_PATHCONV=1 "${COMPOSE[@]}" exec -T api python /tmp/reset_demo_passwords.py
  exit $?
fi

if [ "$MODE" = "stop" ]; then
  step "Arrêt de la stack (les données sont conservées)"
  "${COMPOSE[@]}" stop
  exit 0
fi

step "Vérifications préalables"
docker info >/dev/null 2>&1 || { fail "Docker ne répond pas : lancez Docker Desktop et réessayez."; exit 1; }
ok "Docker répond"
[ -f .env ] && ok ".env présent" || { fail ".env absent : copiez .env.example et remplissez-le."; exit 1; }
others=$(docker ps --format '{{.Names}}' | grep -v '^aegisllm-' | wc -l | tr -d ' ')
if [ "$others" -gt 0 ]; then
  warn "$others autre(s) conteneur(s) Docker tournent : les arrêter rend la démonstration plus fluide."
fi

if [ "$MODE" = "check" ]; then
  step "État des services"; check_services
  step "Liens"; check_links
  print_links
  exit 0
fi

step "Démarrage des services ($MODE)"
"${COMPOSE[@]}" up -d --no-build 2>&1 | grep -vE '^\s*$' | tail -n 15

step "Attente de l'API (chargement du modèle et préchauffage du LLM : 5 à 15 min)"
start=$(date +%s)
api_restarted=0
while :; do
  st=$(status_of api)
  [ "$st" = "healthy" ] && { ok "API prête en $(( $(date +%s) - start )) s"; break; }
  if [ $(( $(date +%s) - start )) -gt $API_TIMEOUT_S ]; then
    fail "API toujours « $st » après $API_TIMEOUT_S s : voir « docker compose logs --tail 50 api ollama »"
    exit 1
  fi
  # Un service peut rester « créé » si une dépendance a été lente (récupération de PostgreSQL
  # après un arrêt brutal, par exemple) : Compose abandonne alors. On relance sans attendre.
  case "$st" in
    absent | created | exited | dead)
      if [ $(( ($(date +%s) - start) % 60 )) -lt 10 ]; then
        printf '\n'; warn "API « $st » : nouvel essai de démarrage"
        "${COMPOSE[@]}" up -d --no-build >/dev/null 2>&1
      fi ;;
    # Mémoire du PC saturée : le chargement du modèle peut rester bloqué sur le disque. Un
    # redémarrage de l'API (une seule fois) relit le modèle depuis le cache local en 2 à 4 min.
    unhealthy)
      if [ $api_restarted -eq 0 ]; then
        printf '\n'; warn "API bloquée (« unhealthy ») : redémarrage de l'API"
        "${COMPOSE[@]}" restart api >/dev/null 2>&1
        api_restarted=1
      fi ;;
  esac
  printf '\r  … %s (%d s)   ' "$st" $(( $(date +%s) - start ))
  sleep 10
done

# L'API est « healthy » avant que le LLM ait lu son prompt système (plusieurs minutes sur CPU).
# Tant que ce n'est pas fait, un message du chat attend derrière et finit en 503 : on attend donc
# le message « LLM prêt » du préchauffage, sans rien envoyer à Ollama entre-temps.
step "Attente du préchauffage du LLM"
api_started=$(docker inspect -f '{{.State.StartedAt}}' "$("${COMPOSE[@]}" ps -q api)")
start=$(date +%s)
until "${COMPOSE[@]}" logs --since "$api_started" api 2>/dev/null | grep -q "LLM prêt"; do
  if "${COMPOSE[@]}" logs --since "$api_started" api 2>/dev/null | grep -q "préchauffage du LLM impossible"; then
    fail "préchauffage impossible : Ollama est-il démarré ? (docker compose logs --tail 30 ollama)"; break
  fi
  if [ $(( $(date +%s) - start )) -gt $API_TIMEOUT_S ]; then warn "LLM toujours pas prêt après $API_TIMEOUT_S s"; break; fi
  printf '\r  … lecture du prompt système par le LLM (%d s)   ' $(( $(date +%s) - start ))
  sleep 10
done
printf '\n'; ok "LLM prêt"

# L'interface et le worker attendent l'API : un second « up » les démarre s'ils sont restés créés.
step "Démarrage de l'interface et du worker"
"${COMPOSE[@]}" up -d --no-build --wait --wait-timeout 600 2>&1 | tail -n 3

step "État des services"
check_services || warn "un service n'est pas prêt : « docker compose restart <service> »"

step "Préchauffage du chat"
warm_up_chat

step "Liens"
check_links
print_links

[ -n "${DEMO_NO_BROWSER:-}" ] || case "$(uname -s)" in
  MINGW* | MSYS* | CYGWIN*) explorer "https://localhost" >/dev/null 2>&1 || true ;;
  Darwin) open "https://localhost" ;;
  *) command -v xdg-open >/dev/null && xdg-open "https://localhost" >/dev/null 2>&1 || true ;;
esac
echo
echo "Prêt. Scénarios de démonstration : docs/demo.md"
