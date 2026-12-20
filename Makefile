# Raccourcis du projet AegisLLM (section 17.1). Sous Windows : `winget install GnuWin32.Make`
# ou lancer directement les commandes ci-dessous.
.PHONY: install up down seed test lint repro redteam report

install:
	uv sync --extra dev --extra ml --extra ui
	uv run pre-commit install

up:
	docker compose up -d --build

down:
	docker compose down

seed:
	docker compose exec api python scripts/seed_demo.py

lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy

test:
	uv run pytest --cov --cov-report=term-missing -m "not llm"

repro:
	uv run dvc repro

redteam:
	uv run python -m aegis.redteam.campaigns --source internal

report:
	uv run python scripts/trust_report.py
