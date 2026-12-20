# ADR 0001 — Choix de la stack et de l'outillage

- **Statut :** accepté
- **Date :** 2026-12-19
- **Étape :** E0

## Contexte

Le cahier des charges (section 5) impose la stack principale : Python 3.11, FastAPI, PostgreSQL,
MLflow, DVC, Ollama, Streamlit, Prometheus/Grafana, Docker Compose, GitHub Actions. Il laisse
quelques choix ouverts (outil de verrouillage, backend de packaging, bibliothèque JWT, etc.) et
contient une ambiguïté sur la priorité d'EF-22. La règle 1.1-7 demande de choisir l'option la plus
simple et la plus sûre, puis de l'expliquer ici.

## Décisions

| Sujet | Choix | Raison |
|---|---|---|
| Packaging | `pyproject.toml` + **hatchling**, disposition `src/` | Standard moderne, configuration minimale, évite d'importer le code non installé. |
| Verrouillage | **uv** (`uv.lock`) | Un seul outil pour installer Python 3.11, résoudre et verrouiller ; très rapide en CI. |
| Groupes de dépendances | cœur + extras `ml`, `ui`, `dev` | La CI des tests n'installe pas PyTorch/MLflow (gain de plusieurs minutes) ; les images Docker n'embarquent que le nécessaire. |
| JWT | **PyJWT** | Maintenu activement ; `python-jose` n'a plus de version récente et a eu des CVE. |
| Hachage | **passlib[bcrypt]** avec `bcrypt<5` | Imposé par le cahier ; passlib 1.7.4 n'est pas compatible avec bcrypt 5 (erreur sur la détection du bogue « wrap »). |
| Lint / format | **Ruff** (lint + format) | Remplace flake8, isort et black ; règles `S` (bandit) actives dès le départ. |
| Typage | **mypy** sur `src/` | Exigé par ENF-14. |
| Secrets | **gitleaks** en pre-commit et en CI | Exigé par ENF-09. |
| Gradient boosting (v2) | **LightGBM** | Plus rapide que XGBoost sur CPU pour ce volume. |
| EF-22 (scan de documents) | **Optionnel** | Le tableau de la section 3 la marque « Obligatoire », mais les sections 2.4 et 20 la décrivent comme extension optionnelle. On retient la lecture la plus simple ; à réévaluer si le temps le permet. |

## Alternatives écartées

- **pip-tools** : nécessite un Python 3.11 déjà installé et un fichier par groupe de dépendances.
- **setuptools** : fonctionne aussi, mais demande plus de configuration pour la disposition `src/`.
- **python-jose** : voir plus haut.
- **XGBoost** : équivalent fonctionnel, plus lent sur CPU.

## Conséquences

- Installation : `uv sync --extra dev` (développement) ; `uv sync --extra dev --extra ml --extra ui` (tout).
- `pip install -e .` reste possible (critère E0) car hatchling est un backend PEP 517.
- Sur le poste de développement Windows, Smart App Control bloque les DLL compilées de mypy :
  `[tool.uv] no-binary-package = ["mypy"]` installe la version Python pure (un peu plus lente).
- Smart App Control bloque aussi les lanceurs `.exe` que pre-commit génère dans son cache : les
  hooks de base (`pre-commit-hooks`) et Ruff sont donc déclarés en hooks `local` lancés par
  `uv run` (modules Python, versions épinglées dans `uv.lock`) ; gitleaks tourne dans Docker.
  Bénéfice : les hooks utilisent exactement les mêmes versions que la CI.
