# AegisLLM

**Pare-feu pour applications LLM.** AegisLLM se place entre l'utilisateur et le modèle de langage :
il analyse chaque message *avant* le LLM (garde d'entrée : injection de prompt, jailbreak,
tentative d'extraction) et chaque réponse *après* le LLM (garde de sortie : fuite du prompt système,
des secrets ou de données personnelles).

Pour la démonstration, il protège l'« Assistant RH » de l'entreprise fictive **Atlas SA**, dont le
prompt système contient un secret. Toutes les données de démonstration sont fictives (Faker).

## Objectifs

1. Bloquer les injections, jailbreaks et tentatives d'extraction avant le LLM.
2. Empêcher la fuite du prompt système, des secrets et des données personnelles.
3. Industrialiser le cycle de vie du modèle (DVC, MLflow, CI/CD, réentraînement).
4. Exposer le service par une API sécurisée et une interface par rôle.
5. Prouver en continu la fiabilité et la sécurité (surveillance, tests, Red Team, Trust Report).
6. Déployer toute l'application avec `docker compose up`.

## Démarrage rapide (développement)

Prérequis : [uv](https://docs.astral.sh/uv/), Git, Docker.

```bash
uv python install 3.11
uv sync --extra dev            # cœur + outils de qualité
uv run pre-commit install      # hooks Ruff, mypy, gitleaks
cp .env.example .env           # puis remplir les valeurs
uv run pytest                  # tests
```

Ensemble complet (ML + interface) : `uv sync --extra dev --extra ml --extra ui`.
Installation classique possible : `pip install -e .`.

## Organisation du dépôt

| Dossier | Contenu |
|---|---|
| `src/aegis/` | Package principal : données, modèles, gardes, LLM, politiques, Red Team, surveillance, base de données |
| `api/` | API FastAPI |
| `ui/` | Interface Streamlit |
| `client/aegis-client/` | Client Python pour les applications protégées |
| `tests/` | Tests unitaires, intégration, données, modèle, sécurité, charge, LLM |
| `docs/` | Journal, ADR, matrice de traçabilité, architecture |

## Traçabilité

- Exigences `EF-xx` / `ENF-xx` et étapes `E0` à `E13` : voir le cahier des charges.
- Journal de développement : [`docs/JOURNAL.md`](docs/JOURNAL.md).
- Décisions d'architecture : [`docs/adr/`](docs/adr/).
- Matrice exigence → étape → fichiers → tests : [`docs/TRACABILITE.md`](docs/TRACABILITE.md).
- Commits au format Conventional Commits avec l'identifiant (`feat(guards): … [EF-06]`), un tag `etape-Exx` par étape.
