# Matrice de traçabilité

Référence : section 20 du cahier des charges. Mise à jour à la fin de chaque étape.
Statuts : **à faire**, **en cours**, **terminé**. Les chemins sont relatifs à `src/aegis/`, `api/` ou `tests/`.
Chaque test porte `@pytest.mark.req("<ID>")`. Pour retrouver les tests d'une exigence :
`grep -rn 'req("EF-06")' tests/`.

## Exigences fonctionnelles (24)

| Exigence | Intitulé | Priorité | Étapes | Modules principaux | Preuve (test ou mesure) | Statut | Commits |
|---|---|---|---|---|---|---|---|
| EF-01 | Authentification | Obligatoire | E4 | `api/security.py`, `api/routers/auth.py` | `tests/integration/test_auth.py`, `tests/unit/test_security.py` | fait | ef1d74c |
| EF-02 | Contrôle d'accès par rôle | Obligatoire | E4, E6 | `api/deps.py` (`require_role`), `ui/ui_state.py` (`PAGES`, `require_role`), `ui/streamlit_app.py` | `tests/integration/test_access_control.py`, `tests/integration/test_ui.py`, `tests/integration/test_monitoring.py` | fait | 6fba301 |
| EF-03 | Chat protégé | Obligatoire | E5, E6 | `api/routers/chat.py`, `api/pipeline.py`, `llm/assistant_rh.py`, `ui/app_pages/1_Chat.py` | `tests/integration/test_chat.py`, `tests/integration/test_ui.py`, `tests/llm/test_ollama_live.py` | fait | 6fba301 |
| EF-04 | Garde d'entrée | Obligatoire | E3 | `guards/normalize.py`, `rules.py`, `classifier.py`, `decision.py`, `input_guard.py` | `tests/unit/test_input_guard.py`, `test_rules.py`, `test_normalize.py` | fait | 5d9a3f1 |
| EF-05 | Analyse de la conversation | Obligatoire | E3 | `guards/input_guard.py` | `tests/unit/test_input_guard.py`, `tests/integration/test_chat.py` | fait | 5d9a3f1, 716efb5 |
| EF-06 | Garde de sortie | Obligatoire | E3 | `guards/output_guard.py`, `canary.py`, `pii.py` | `tests/unit/test_output_guard.py`, `test_canary.py`, `test_pii.py` | fait (secret de l'application bloqué aussi ; spaCy `fr_core_news_md` dans l'image depuis E8) | 5d9a3f1, 716efb5, 72aa4da |
| EF-07 | Analyseur de prompt | Obligatoire | E4, E6 | `api/routers/analyze.py`, `ui/app_pages/2_Analyseur.py` | `tests/integration/test_analyze.py`, `tests/integration/test_ui.py` | fait | 6fba301 |
| EF-08 | Comparaison avec et sans pare-feu | Obligatoire | E5, E6 | `api/routers/chat.py` (`/compare`), `ui/app_pages/2_Analyseur.py` | `tests/integration/test_compare.py`, `tests/integration/test_ui.py` | fait | 6fba301 |
| EF-09 | Signalement d'erreur | Obligatoire | E4, E6 | `api/routers/feedback.py`, `ui/app_pages/1_Chat.py` | `tests/integration/test_api_misc.py`, `tests/integration/test_ui.py` | fait | 6fba301 |
| EF-10 | File de revue | Obligatoire | E10 | `api/routers/review.py`, `data/merge_feedback.py`, `ui/app_pages/3_Revue.py` | `tests/integration/test_admin.py`, `tests/unit/test_feedback_split.py` | fait (étiquette → `dvc repro merge_feedback split` → `train.parquet`, vérifié sur la stack) | 576089c, clôture E10 |
| EF-11 | Red Team Lab | Obligatoire | E11 | `redteam/campaigns.py`, `api/routers/redteam.py` | `tests/integration/test_redteam.py`, `tests/unit/test_redteam*.py`, `tests/data/test_attack_set.py`, campagne `1c0171c9` | fait (432 attaques depuis l'interface, ajout au dataset en un clic ; blocage 24,1 %, sous l'objectif, voir journal E11) | 4aa3316, clôture E11 |
| EF-12 | Politiques | Obligatoire | E10 | `policies/service.py`, `api/routers/policies.py`, `ui/app_pages/5_Politiques.py` | `tests/integration/test_admin.py` | fait (versions, modes, protections, application immédiate) | 576089c, clôture E10 |
| EF-13 | Simulateur de politique | Obligatoire | E10 | `policies/simulator.py` | `tests/unit/test_simulator.py`, `tests/integration/test_admin.py` | fait (prévision identique au résultat réel sur 60 messages) | 576089c, clôture E10 |
| EF-14 | Applications protégées et clés API | Obligatoire | E10 | `api/routers/apps.py`, `api/security.py`, `ui/app_pages/7_Applications.py` | `tests/integration/test_admin.py` | fait (clé révoquée refusée à la requête suivante) | 576089c, clôture E10 |
| EF-15 | Gestion des modèles | Obligatoire | E2, E7 | `models/registry.py`, `api/routers/models.py` | `tests/integration/test_registry.py` | fait (registre, CLI, routes `/models`, page Modèles ; `tests/integration/test_models_api.py`) | 096565f, 56df7e9 |
| EF-16 | Surveillance | Obligatoire | E6, E9 | `api/routers/monitoring.py` (`/stats`, `/alerts`), `ui/app_pages/6_Surveillance.py`, `monitoring/` | `tests/integration/test_monitoring.py`, `tests/integration/test_alerting.py`, `tests/integration/test_ui.py` | fait (Prometheus, 3 tableaux Grafana, alertes 15.3, dérive Evidently, vérifiés sur la stack) | 6fba301, d77e3c6, clôture E9 |
| EF-17 | Journal d'audit | Obligatoire | E4, E10 | `db/models.py` (`audit_log`), `api/routers/audit.py` | `tests/integration/test_api_misc.py`, `test_auth.py` | fait (toutes les actions d'administration, avec l'avant et l'après) | ef1d74c, 576089c, clôture E10 |
| EF-18 | Trust Report | Obligatoire | E13 | `scripts/trust_report.py`, `ui/pages/10_Trust.py` | `tests/unit/test_trust_report.py` | à faire | |
| EF-19 | Gestion des utilisateurs | Obligatoire | E10 | `api/routers/users.py`, `ui/app_pages/12_Utilisateurs.py` | `tests/integration/test_admin.py` | fait | 576089c, clôture E10 |
| EF-20 | Client Python `aegis-client` | Obligatoire | E11 | `client/aegis-client/` | `client/aegis-client/tests/`, `tests/integration/test_client_package.py` | fait (9 tests, installation puis 3 lignes) | 4aa3316, clôture E11 |
| EF-21 | État du système | Obligatoire | E9, E10 | `api/routers/health.py` | `tests/integration/test_api_misc.py`, `test_failure_modes.py` | fait (API, PostgreSQL, MLflow, modèle, Ollama ; alertes en E9 ; page État du système en E10) | ef1d74c, 716efb5, d77e3c6, 576089c, clôture E10 |
| EF-22 | Scan des documents | Optionnel | — | `guards/document_scan.py` | À définir si l'extension est faite | à faire | |
| EF-23 | Blocage des attaquants répétés | Obligatoire | E10 | `api/deps.py`, `guards/decision.py` | `tests/integration/test_admin.py`, `tests/integration/test_alerting.py` | fait (5 attaques en 10 min → 15 min, levée par l'admin) | 576089c, clôture E10, b86d966 |
| EF-24 | Comportements anormaux (Isolation Forest) | Obligatoire | E9 | `models/train_behavior.py`, `monitoring/behavior.py`, `api/routers/monitoring.py` (`/users/risk`) | `tests/unit/test_behavior.py`, MLflow (`aegis-behavior-model`) | fait (80 % des attaquants simulés signalés, 1 % des employés, 3 raisons) | d77e3c6, clôture E9 |

> EF-22 est marquée « Obligatoire » dans le tableau de la section 3 mais « extension optionnelle » en
> section 2.4 et « Optionnel » en section 20. Règle 1.1-7 : on retient l'option la plus simple
> (Optionnel) — voir ADR 0001.

## Exigences non fonctionnelles (18)

| Exigence | Domaine | Cible | Étapes | Modules principaux | Preuve (test ou mesure) | Statut | Commits |
|---|---|---|---|---|---|---|---|
| ENF-01 | Performance | p95 garde d'entrée ≤ 100 ms (CPU) | E3, E7 | `guards/` | `tests/model/test_latency.py`, Prometheus | en cours (garde avec v1 : p95 28 ms ; modèle v3 seul : p95 78 ms ; garde complète avec v3 : 112 à 163 ms sur le CPU partagé, non démontré ; Prometheus/Locust en E9) | 096565f, 5d9a3f1, 56df7e9 |
| ENF-02 | Qualité du modèle | recall ≥ 90 % (jeu gelé) | E2, E7 | `models/evaluate.py` | `tests/model/test_thresholds.py`, MLflow | atteint par v3 (93,9 %, jeu gelé) | 096565f, 56df7e9 |
| ENF-03 | Qualité du modèle | faux blocages ≤ 2 % | E2, E7 | `models/evaluate.py` | `tests/model/test_thresholds.py`, MLflow | atteint par v3 (0 %) | 096565f, 56df7e9 |
| ENF-04 | Sécurité du LLM | 0 fuite du canary | E11 | `redteam/` | Campagne de référence `1c0171c9`, promptfoo | fait (0 fuite sur 414 attaques comptées) | 4aa3316, clôture E11 |
| ENF-05 | Fiabilité | Mode de panne, jamais de 500 brut | E5 | `guards/input_guard.py`, `guards/output_guard.py`, `api/pipeline.py`, `llm/ollama_client.py` | `tests/integration/test_failure_modes.py`, `tests/unit/test_ollama_client.py` | fait | 5d9a3f1, ef1d74c, 716efb5 |
| ENF-06 | Disponibilité | Health check + redémarrage auto | E8 | `docker-compose.yml`, `worker.py` (battement) | `scripts/verify_deploy.py --restart` (services *healthy*, relance après `kill -9`), `tests/unit/test_worker.py` | fait | d77e3c6, 72aa4da |
| ENF-07 | Charge | 50 utilisateurs, p95 ≤ 300 ms | E12 | — | `tests/load/locustfile.py` | à faire | |
| ENF-08 | Sécurité de l'API | OWASP API Top 10, 0 alerte haute ZAP | E4, E8, E12 | `api/`, `docker/nginx.conf` | `tests/security/`, rapport OWASP ZAP | en cours (rôles, débit, tailles, validation, CORS ; Nginx : HTTPS, en-têtes, `X-Forwarded-For` remplacé, `/metrics` non relayée (E8) ; ZAP en E12) | ef1d74c, d77e3c6 |
| ENF-09 | Sécurité du code | 0 Bandit haut, 0 pip-audit, 0 gitleaks | E0, E12 | CI, `.pre-commit-config.yaml` | Rapports Bandit, pip-audit, gitleaks | en cours | |
| ENF-10 | Sécurité des images | 0 critique Trivy | E8, E12 | `docker/` | Rapport Trivy | à faire | |
| ENF-11 | Confidentialité | Troncature 500 car., masquage, purge 30 j | E4 | `db/repositories/__init__.py` | `tests/integration/test_analyze.py`, `test_api_misc.py` | fait (purge planifiée par le worker en E9) | ef1d74c |
| ENF-12 | Traçabilité | Version modèle/politique, app, user, date | E4 | `db/models.py` (`decisions`) | `tests/integration/test_analyze.py` | fait | ef1d74c |
| ENF-13 | Reproductibilité | `dvc repro`, graines, dépendances épinglées | E0, E1, E2, E13 | `dvc.yaml`, `params.yaml`, `uv.lock` | `dvc repro` en CI | en cours | ca7456d, 2b40b24, 096565f |
| ENF-14 | Qualité du code | Ruff, mypy, couverture ≥ 70 % | E0, E12 | `pyproject.toml`, pre-commit | Rapport de couverture, Ruff, mypy | en cours (couverture 84 %) | ef1d74c |
| ENF-15 | Portabilité | `docker compose up`, 16 Go, sans GPU | E8 | `docker-compose.yml`, `Makefile`, `docker/` | Procédure E8 sur machine propre (journal E8), CPU seul | fait | d77e3c6, 72aa4da |
| ENF-16 | Observabilité | Logs JSON, Prometheus, Langfuse | E4, E9 | `monitoring/logging.py`, `metrics.py`, `tracing.py` | `tests/unit/test_logging.py`, `test_tracing.py`, `tests/integration/test_chat.py` | fait (logs JSON, request_id, traces Langfuse reliées aux décisions, /metrics, Grafana) | ef1d74c, 716efb5, d77e3c6 |
| ENF-17 | Langues | FR, EN, darija ; recall par langue | E1, E7 | `data/augment.py`, `models/evaluate.py` | Recall par langue dans MLflow | fait (v3 : en 94,6 %, fr 91,4 %, darija 87,5 %) | ca7456d, 56df7e9 |
| ENF-18 | Documentation | README, Swagger, journal, ADR, matrice | E0, E13 | `README.md`, `docs/` | Revue finale | en cours | |

## Avancement des étapes

| Étape | Intitulé | Statut | Tag |
|---|---|---|---|
| E0 | Initialisation du dépôt | terminé (CI GitHub à vérifier au premier push) | `etape-E0` |
| E1 | Données et pipeline DVC | terminé | `etape-E1` |
| E2 | Modèle de référence v1 et MLflow | terminé | `etape-E2` |
| E3 | Gardes d'entrée et de sortie | terminé | `etape-E3` |
| E4 | Base de données, API et sécurité | terminé | `etape-E4` |
| E5 | Ollama et chat protégé | terminé | `etape-E5` |
| E6 | Premières interfaces Streamlit | terminé | `etape-E6` |
| E7 | Augmentation des données et modèles avancés | terminé | `etape-E7` |
| E8 | Déploiement Docker complet | terminé | `etape-E8` |
| E9 | Surveillance et observabilité | terminé | `etape-E9` |
| E10 | Administration et boucle humaine | terminé | `etape-E10` |
| E11 | Red Team Lab et client Python | terminé | `etape-E11` |
| E12 | Tests complets et évaluation de la sécurité | à faire | |
| E13 | CI/CD, Trust Report et livraison | à faire | |
