# Journal de développement — AegisLLM

Une entrée par étape, au format de la section 1.3 du cahier des charges.

---

## E0 — Initialisation du dépôt (2026-12-20)

**Objectif :** un dépôt propre, outillé et tracé dès le premier commit.

**Réalisé :**
- Arborescence complète de la section 6.3 (`src/aegis/…`, `api/`, `ui/`, `client/`, `tests/…`, `docs/`, `.github/workflows/`, etc.).
- `pyproject.toml` (package `aegis`, backend hatchling, extras `ml`, `ui`, `dev`) et `uv.lock` (330 paquets épinglés).
- `src/aegis/config.py` : configuration lue depuis `.env` avec pydantic-settings, secrets en `SecretStr` vides par défaut.
- `.env.example`, `.gitignore`, `.dockerignore`, `.gitattributes` (fins de ligne LF).
- `.pre-commit-config.yaml` (hooks de base, Ruff, Ruff format, gitleaks, mypy), `Makefile`, `.github/workflows/ci.yml`.
- `README.md`, `docs/TRACABILITE.md`, `docs/adr/0000-modele.md`, `docs/adr/0001-choix-de-la-stack.md`.
- `tests/unit/test_package.py` (3 tests marqués `@pytest.mark.req`).

**Explication :** le dépôt est organisé pour que chaque action soit vérifiée automatiquement.
*Ruff* vérifie le style et détecte des erreurs courantes (dont des failles de sécurité simples grâce
aux règles `S`) ; *Ruff format* met le code en forme ; *mypy* vérifie les types dans `src/` ;
*gitleaks* empêche de committer un mot de passe ou une clé ; *pytest* lance les tests. Ces outils
tournent à chaque commit (pre-commit) et à chaque push (CI GitHub Actions). `uv.lock` fige la
version exacte de chaque dépendance : le projet s'installe à l'identique sur toute machine.
La traçabilité repose sur des identifiants : chaque exigence (EF-xx, ENF-xx) apparaît dans la
matrice `docs/TRACABILITE.md`, dans les messages de commit (`feat(guards): … [EF-06]`), dans les
tests (`@pytest.mark.req("EF-06")`) et, plus tard, dans les tags des runs MLflow.

**Décisions :** voir [ADR 0001](adr/0001-choix-de-la-stack.md) : uv pour le verrouillage,
hatchling, PyJWT, extras séparés pour ne pas installer PyTorch dans la CI, EF-22 considérée optionnelle.

**Exigences couvertes :** ENF-13 (en cours), ENF-14 (en cours), ENF-18 (en cours), ENF-09 (en cours).

**Vérification :**
- `pip install -e .` dans un environnement Python 3.11 neuf, puis `python -c "import aegis"` : OK.
- `uv run pytest` : 3 tests passent.
- `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy` : aucune erreur.
- `pre-commit run` : tous les hooks passent, gitleaks compris (aucun secret détecté).
- Matrice : 24 EF et 18 ENF listées.

**Difficultés et limites :**
- Python 3.11 absent du poste (3.10, 3.13, 3.14 seulement) : installé avec `uv python install 3.11`.
- **Smart App Control (Windows)** bloque les fichiers compilés non signés : la DLL de mypy (mypyc)
  et la chaîne de compilation Go utilisée par le hook gitleaks. Solutions : mypy installé en version
  Python pure (`[tool.uv] no-binary-package`) ; gitleaks lancé via son image Docker (`gitleaks-docker`).
- Le démon Docker Desktop s'est figé pendant le premier lancement du hook gitleaks ; hook relancé
  avec succès une fois Docker revenu.
- Une mise en veille du PC pendant l'écriture de l'index Git a corrompu deux objets (aucun commit
  n'existait encore) : objets déplacés hors du dépôt, index reconstruit, `git fsck` propre. Pendant
  les longues opérations, un processus empêche désormais la mise en veille automatique.
- **Critère « CI verte au premier push » non vérifiable** : pas encore de dépôt GitHub. Solution de
  repli : les mêmes commandes que la CI (Ruff, mypy, pytest) passent en local. À vérifier au premier push.
- `make` n'est pas installé sous Windows : les commandes du Makefile sont lançables directement.

**Commits :** voir `git log --oneline etape-E0` ; tag `etape-E0`.
