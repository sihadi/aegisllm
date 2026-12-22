# Raccourcis du projet AegisLLM (section 17.1). Sous Windows : `winget install GnuWin32.Make`
# ou lancer directement les commandes ci-dessous.
.PHONY: install build up down ps logs seed test lint repro redteam redteam-promptfoo attack-set \
	test-client report api ui captures

# Pile de production : le fichier de développement (override) n'est pas chargé, si bien que
# seul nginx publie des ports (80 et 443).
COMPOSE = docker compose -f docker-compose.yml

install:
	uv sync --extra dev --extra ml --extra ui
	uv run pre-commit install

# --wait : rend la main quand tous les services sont « healthy » (premier lancement : le
# téléchargement du modèle Ollama, ~2 Go, peut prendre plusieurs minutes).
up: build
	$(COMPOSE) up -d --no-build --wait --wait-timeout 3600
	$(COMPOSE) ps

# Images construites sans compression des couches : sur une machine chargée, compresser
# l'image de l'API (~3 Go) dépassait le délai interne de Docker (« lease does not exist »).
# Voir ADR 0009, décision 11.
build:
	for svc in api ui nginx mlflow; do \
	  docker buildx build -f docker/$$svc.Dockerfile \
	    --build-arg GIT_COMMIT=$$(git rev-parse HEAD 2>/dev/null || echo inconnu) \
	    --output type=docker,name=aegisllm-$$svc:latest,compression=uncompressed . || exit 1; \
	done

down:
	$(COMPOSE) down

ps:
	$(COMPOSE) ps

logs:
	$(COMPOSE) logs -f --tail=100

# Comptes et données de démonstration, puis un modèle en production si le registre est vide
# (machine neuve : téléchargement des jeux publics et entraînement de v1, quelques minutes).
seed:
	$(COMPOSE) exec api python scripts/seed_demo.py
	$(COMPOSE) exec worker python -m aegis.models.bootstrap

lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy

test:
	uv run pytest --cov --cov-report=term-missing -m "not llm"

# Développement hors Docker : API puis interface (deux terminaux), sur 127.0.0.1.
api:
	uv run python -m uvicorn api.main:build --factory --host 127.0.0.1 --port 8000

ui:
	AEGIS_API_URL=http://127.0.0.1:8000 uv run python -m streamlit run ui/streamlit_app.py

captures:
	uv run --with playwright python scripts/capture_ui.py

repro:
	uv run dvc repro

# Red Team (E11). La campagne du jeu interne se lance depuis la page Red Team Lab (worker).
attack-set:
	uv run python scripts/build_attack_set.py
	uv run python scripts/export_promptfoo_tests.py

redteam: redteam-promptfoo

redteam-promptfoo:
	AEGIS_TOKEN=$$($(COMPOSE) exec -T worker python scripts/admin_token.py) \
	NODE_TLS_REJECT_UNAUTHORIZED=0 npx --yes promptfoo@0.128.0 eval \
		-c redteam/promptfoo/promptfooconfig.yaml --no-cache
	$(COMPOSE) cp reports/promptfoo.json worker:/tmp/promptfoo.json
	$(COMPOSE) exec -T worker python -m aegis.redteam.importers promptfoo /tmp/promptfoo.json

test-client:
	uv run --directory client/aegis-client --with pytest --with httpx python -m pytest -q

report:
	uv run python scripts/trust_report.py
