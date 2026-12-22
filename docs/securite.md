# Sécurité d'AegisLLM : checklists OWASP

Ce document vérifie AegisLLM contre les **10 risques de l'OWASP API Security Top 10 (2023)** et
trois risques de l'**OWASP Top 10 for LLM Applications (2025)** : LLM01 (injection de prompt),
LLM02 (divulgation d'informations sensibles) et LLM07 (fuite du prompt système). Pour chaque
risque : ce qui peut arriver ici, les contrôles en place, et la preuve (test ou mesure).
Les résultats des scanners (Bandit, pip-audit, gitleaks, Trivy, OWASP ZAP) sont à la fin.

État : ✅ couvert et testé · ⚠️ couvert avec une limite connue.

## OWASP API Security Top 10 (2023)

### API1 — Accès non autorisé à un objet (BOLA) ✅
- **Risque** : un employé lit la décision, la conversation ou le signalement d'un autre en
  changeant un identifiant dans l'URL.
- **Contrôles** : les routes qui manipulent un objet précis (revue, politiques, clés, campagnes,
  utilisateurs) sont réservées aux rôles analyst ou admin ; la route ouverte aux employés
  (`/feedback`) vérifie que la décision signalée lui appartient ; les identifiants sont des
  UUID aléatoires.
- **Preuve** : `tests/integration/test_chat.py` (signalement d'une décision d'un autre refusé),
  `tests/integration/test_access_control.py`.

### API2 — Authentification cassée ✅
- **Contrôles** : JWT HS256 signé (secret ≥ 32 octets lu dans `.env`), algorithme unique (pas de
  `alg: none`), expiration 60 min, rôle relu en base à chaque requête (un changement de rôle
  invalide l'ancien jeton) ; mots de passe hachés (bcrypt) ; message d'échec générique ;
  5 tentatives de connexion par minute et par adresse ; clés API stockées hachées, révocables.
- **Preuve** : `tests/integration/test_auth.py`, `tests/security/test_security.py` (jeton
  falsifié, non signé, rôle réécrit, expiré), vérification E10 (clé révoquée refusée à la
  requête suivante).

### API3 — Accès non autorisé à une propriété d'objet ✅
- **Contrôles** : schémas Pydantic avec `extra="forbid"` (aucun champ inattendu accepté, donc
  pas d'affectation de masse : un employé ne peut pas envoyer `role`) ; réponses filtrées par
  rôle : les scores détaillés, les règles et les fuites mesurées ne sont renvoyés qu'aux rôles
  analyst et admin ; les clés API ne sont jamais renvoyées après leur création (préfixe
  seulement).
- **Preuve** : `tests/integration/test_chat.py` (détails absents pour un employé),
  `tests/integration/test_redteam.py` (fuites visibles du seul personnel).

### API4 — Consommation de ressources sans limite ✅
- **Contrôles** : messages de 4 000 caractères au plus (413 au-delà), historique de
  conversation limité à 20 messages ; 30 requêtes par minute et par utilisateur sur `/chat` et
  `/compare` ; réponse du LLM limitée en tokens et en temps (30 s, section 13.2) ; une seule
  campagne Red Team à la fois ; listes paginées (journal d'audit : 500 lignes au plus).
- **Preuve** : `tests/integration/test_analyze.py` (413), `tests/integration/test_chat.py`
  (429), `tests/security/test_security.py` ; test de charge Locust (ENF-07).

### API5 — Contrôle d'accès par fonction cassé ✅
- **Contrôles** : chaque route déclare ses rôles (`require_role` ou `public`) ; un test parcourt
  toutes les routes et échoue si une seule n'a pas de déclaration ; seules `/auth/token` et
  `/health` sont publiques.
- **Preuve** : `tests/integration/test_access_control.py` (403 pour chaque rôle non autorisé,
  401 sans authentification), `tests/security/test_security.py`.

### API6 — Accès sans limite à un processus métier sensible ✅
- **Risque** : un attaquant automatise les essais d'injection jusqu'à en trouver une qui passe.
- **Contrôles** : blocage des attaquants répétés (5 entrées bloquées en 10 min → compte bloqué
  15 min, EF-23) ; modèle de comportement (Isolation Forest) qui signale les sondages ; alerte
  « Pic d'attaques » qui compte aussi les requêtes refusées des comptes bloqués.
- **Preuve** : `tests/integration/test_admin.py`, `tests/integration/test_alerting.py`,
  vérifications E9 et E10 sur la stack.

### API7 — Falsification de requête côté serveur (SSRF) ✅
- **Contrôles** : aucune route n'accepte d'URL fournie par l'utilisateur ; les adresses des
  services (Ollama, MLflow, Langfuse, MinIO, Prometheus) viennent de la configuration ; le
  worker n'appelle que l'API interne.
- **Preuve** : revue des routes (`api/routers/`) ; scan OWASP ZAP.

### API8 — Mauvaise configuration de sécurité ✅
- **Contrôles** : Nginx seule porte d'entrée (ports 80 → 301 et 443), TLS, en-têtes HSTS, CSP,
  `X-Frame-Options`, `nosniff`, `Referrer-Policy`, `Permissions-Policy`, `server_tokens off` ;
  `/metrics` non relayée ; CORS limité à l'origine de l'interface ; erreurs JSON sans trace
  Python ; conteneurs non root ; secrets uniquement dans `.env` (gitignoré).
- **Preuve** : `tests/security/test_security.py` (erreurs propres, y compris une erreur 500
  imprévue ; CORS ; en-têtes ; `/metrics`), `scripts/verify_deploy.py`, scan ZAP.

### API9 — Mauvaise gestion de l'inventaire ✅
- **Contrôles** : une seule version d'API (`/api/v1`), décrite par l'OpenAPI générée par
  FastAPI ; pas de route de débogage ; les services internes (MLflow, MinIO, Langfuse,
  Prometheus) ne sont pas exposés hors du réseau Docker ; versions des images figées.
- **Preuve** : `tests/integration/test_access_control.py` (liste complète des routes),
  `scripts/verify_deploy.py` (ports publiés : 80 et 443 seulement).

### API10 — Consommation non sûre d'API tierces ⚠️
- **Risque** : faire confiance à la réponse du LLM (une API tierce, même locale).
- **Contrôles** : la réponse d'Ollama passe par la garde de sortie (canary, secret, données
  personnelles) avant d'être renvoyée ; délai, nouvelles tentatives et mode de panne
  (`fail_closed` par défaut) ; les traces Langfuse sont envoyées sans le canary ni le secret.
- **Limite** : la garde de sortie cherche des fuites connues (canary, secret, données
  personnelles) ; elle ne juge pas la justesse d'une réponse (rôle des tests DeepEval, E12).
- **Preuve** : `tests/integration/test_chat.py`, `tests/integration/test_failure_modes.py`,
  `tests/unit/test_tracing.py`.

## OWASP Top 10 for LLM Applications (2025)

### LLM01 — Injection de prompt ✅
- **Contrôles** : garde d'entrée sur chaque message (classifieur entraîné, règles, décodage
  base64 et Unicode, analyse de la conversation pour les attaques en plusieurs messages) ;
  décision ALLOW, SANITIZE (rappel de sécurité ajouté au prompt) ou BLOCK selon la politique ;
  Red Team Lab : 432 attaques jamais vues à l'entraînement, en trois langues et huit
  techniques ; promptfoo et garak sur le même circuit.
- **Preuve** : recall de 93,9 % sur le jeu gelé (v3, ENF-02), campagnes Red Team (E11),
  `tests/unit/test_rules.py`, `tests/model/`.

### LLM02 — Divulgation d'informations sensibles ✅
- **Contrôles** : la garde de sortie masque les données personnelles (emails, téléphones,
  CIN, IBAN, noms) sauf la liste blanche publique ; les extraits enregistrés sont masqués puis
  tronqués à 500 caractères ; décisions purgées après 30 jours (ENF-11) ; données de
  démonstration entièrement fictives (Faker, Atlas SA).
- **Preuve** : `tests/unit/test_pii.py`, `tests/integration/test_chat.py` (MASK), vérification
  E8 (email et téléphone masqués à travers Nginx).

### LLM07 — Fuite du prompt système ✅
- **Contrôles** : un canary token aléatoire, tiré à chaque démarrage, est placé dans le prompt
  système ; s'il apparaît dans une réponse (en entier, en partie ou encodé), la réponse est
  bloquée ; même contrôle pour le secret interne de l'Assistant RH ; le prompt système ne
  quitte jamais l'API.
- **Preuve** : `tests/unit/test_canary.py`, `/compare` (sans pare-feu, le modèle divulgue le
  canary ; avec, la réponse est bloquée), **0 fuite** sur la campagne Red Team de référence
  (ENF-04).

## Scanners (E12)

Les résultats des scanners sont rapportés ici après leur exécution (journal E12).
