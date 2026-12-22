# AegisLLM

**Pare-feu pour applications LLM.** AegisLLM se place entre l'utilisateur et le modèle de langage :
il analyse chaque message *avant* le LLM (garde d'entrée : injection de prompt, jailbreak,
tentative d'extraction) et chaque réponse *après* le LLM (garde de sortie : fuite du prompt système,
des secrets ou de données personnelles).

Pour la démonstration, il protège l'« Assistant RH » de l'entreprise fictive **Atlas SA**, dont le
prompt système contient un secret. Toutes les données de démonstration sont fictives (Faker).
Tout tourne en local, sur CPU, avec 16 Go de mémoire (LLM `llama3.2:3b` via Ollama).

Projet 5IAD (EMSI) — Aya Sihadi, Mohamed Amine Lasri, Mohamed Omari Bettahi ; encadré par
Pr. Soukaina Gouraguine.

## Résultats principaux

| Mesure | Résultat |
|---|---|
| Modèle en production (v3, DistilBERT multilingue en ONNX) | rappel 93,9 % sur le jeu gelé, 0 % de faux blocages |
| Rappel par langue (v3) | anglais 94,6 %, français 91,4 %, darija 87,5 % |
| Campagne Red Team de référence (432 attaques jamais vues) | **0 fuite** du canary ou du secret |
| CI GitHub Actions | Ruff, mypy, 452 tests, couverture 82 % (gardes 95 %) |
| Déploiement | 12 services Docker Compose, HTTPS, seuls les ports 80 et 443 en production |

## Lancer l'application (Docker)

Prérequis : Docker Desktop (WSL 2), Git Bash sous Windows, un fichier `.env` rempli à partir de
`.env.example`. Les images se construisent une fois avec `make up` (ou `docker compose build`).

```bash
bash scripts/demo.sh            # démarre tout, attend que le LLM soit prêt, vérifie chaque lien
bash scripts/demo.sh --check    # vérifie seulement l'état des services et des liens (quelques secondes)
bash scripts/demo.sh --stop     # arrête tout sans rien supprimer
```

Durées mesurées (CPU 4 cœurs, 16 Go) : environ 24 min au premier démarrage à froid (chargement du
LLM et des modèles sur CPU), environ 2 min si la stack tourne déjà, par exemple après une mise en
veille du PC. Procédure du jour de la démonstration : [docs/demo.md](docs/demo.md).

| Service | Adresse |
|---|---|
| Application AegisLLM | https://localhost (comptes `admin`, `analyste`, `employe`) |
| Grafana | https://localhost/grafana/ |
| MLflow · MinIO · Langfuse · Prometheus | http://localhost:5000 · :9001 · :3001 · :9090 |
| Swagger de l'API | http://localhost:8000/docs |

Scénarios de démonstration, rôle de chaque page et dépannage : [`docs/demo.md`](docs/demo.md).
Ne jamais lancer `docker compose down -v` : cela efface les données et les modèles.

## Développement

Prérequis : [uv](https://docs.astral.sh/uv/), Git.

```bash
uv python install 3.11
uv sync --all-extras           # cœur, ML, interface et outils de qualité (versions verrouillées)
uv run pre-commit install      # hooks Ruff, mypy, gitleaks
uv run pytest -m "not llm"     # tests
dvc repro                      # pipeline de données et d'entraînement
```

## Organisation du dépôt

| Dossier | Contenu |
|---|---|
| `src/aegis/` | Package principal : données, modèles, gardes, LLM, politiques, Red Team, surveillance, base de données |
| `api/` | API FastAPI |
| `ui/` | Interface Streamlit (12 pages selon le rôle, thème clair et sombre) |
| `client/aegis-client/` | Client Python pour les applications protégées |
| `redteam/` | Jeu d'attaques interne, configuration promptfoo et garak |
| `monitoring/` | Prometheus, alertes et tableaux de bord Grafana |
| `docker/`, `docker-compose*.yml` | Images et déploiement |
| `tests/` | Tests unitaires, intégration, données, modèle, sécurité, charge, LLM |
| `docs/` | Journal, ADR, matrice de traçabilité, sécurité, démonstration, rapport et soutenance |

## Documentation

- Rapport de projet (LaTeX) : [`docs/rapport/`](docs/rapport/) — compilation : `tectonic -X compile main.tex`.
- Présentation de soutenance : [`docs/soutenance/`](docs/soutenance/) et script oral.
- Journal de développement : [`docs/JOURNAL.md`](docs/JOURNAL.md).
- Décisions d'architecture : [`docs/adr/`](docs/adr/).
- Matrice exigence → étape → fichiers → tests : [`docs/TRACABILITE.md`](docs/TRACABILITE.md).
- Sécurité (OWASP API Top 10, LLM01, LLM02, LLM07) : [`docs/securite.md`](docs/securite.md).
- Commits au format Conventional Commits avec les identifiants d'exigences, un tag `etape-Exx` par
  étape, version livrée : `v1.0.0`.
