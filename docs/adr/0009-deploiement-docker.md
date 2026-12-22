# ADR 0009 — Déploiement Docker complet (E8)

- **Statut :** accepté
- **Date :** 2026-12-20
- **Exigences :** ENF-06, ENF-08, ENF-15

## Contexte

E8 demande que toute l'application démarre en une commande, en HTTPS, sur une machine propre :
`cp .env.example .env`, remplissage, `make up`, `make seed`, puis la démonstration complète.
Tous les services de la section 6.2 doivent être « healthy », seuls les ports 80 et 443 sont
exposés, et un service arrêté à la main doit redémarrer seul.

Contraintes : CPU seulement, 16 Go de RAM, aucun service payant, aucun secret dans le dépôt.

## Décisions

1. **Douze conteneurs sur un réseau interne `aegis`** : nginx, api, worker, ui, ollama,
   postgres, minio (et sa tâche `minio-init`), mlflow, langfuse, prometheus, grafana. Chaque
   service a un health check et `restart: unless-stopped`. L'API attend postgres, mlflow et
   ollama « healthy » ; l'interface et le worker attendent l'API ; nginx attend l'API et
   l'interface.
2. **Seul nginx publie des ports** (80 et 443). `make up` lance
   `docker compose -f docker-compose.yml`, sans le fichier de développement. Le fichier
   `docker-compose.override.yml`, chargé par un simple `docker compose up`, publie les autres
   ports sur `127.0.0.1` seulement et monte le code avec rechargement automatique.
3. **Nginx sans privilèges** (`nginxinc/nginx-unprivileged`, uid 101), ports internes 8080 et
   8443 :
   - le port 80 redirige vers HTTPS (301) ;
   - certificat auto-signé créé au premier démarrage dans un volume (`certs`), pour
     `TLS_HOSTNAME` (défaut `localhost`) ;
   - en-têtes de la section 12 : HSTS, `X-Content-Type-Options`, `X-Frame-Options: DENY`,
     `Content-Security-Policy`, plus `Referrer-Policy` et `Permissions-Policy` ;
   - `/api/` vers l'API, `/grafana/` vers Grafana, `/` vers Streamlit (avec son WebSocket) ;
   - `X-Forwarded-For` est **remplacé** par l'adresse vue par nginx : un client ne peut pas
     usurper une autre IP pour contourner la limite de débit. L'API fait confiance à cet
     en-tête (`--proxy-headers`), car seul nginx la joint ;
   - noms des services résolus à chaque requête : un conteneur redémarré peut changer
     d'adresse IP.
4. **Images Python multi-étapes, non root** (`python:3.11-slim-bookworm`, uid 10001) :
   uv vient de sa propre étape et n'est monté que le temps d'installer `uv.lock` ; l'image
   finale ne contient que l'environnement et le code. Les paquets sont écrits une seule fois :
   avec une étape `builder` puis une copie, une construction dépassait 40 min sur le poste de dev.
5. **Image de l'API sans torch** : un nouvel extra `serve` contient seulement ce qu'il faut pour
   servir v1 et v3 (ONNX Runtime, tokenizer de transformers), amorcer v1 (datasets, MLflow) et
   créer les données de démo (Faker). torch et sentence-transformers ajouteraient environ 1 Go.
   Conséquence : v2 ne peut pas être servi par l'image. Il est de toute façon refusé par les
   règles de promotion (p95 191 ms) ; si on le promouvait quand même, le chargement échouerait
   et l'API garderait le modèle précédent.
6. **Le worker utilise la même image** (commande `worker`) : purge quotidienne des décisions
   de plus de 30 jours (ENF-11) et un battement de cœur pour son health check. Les campagnes
   Red Team, le simulateur et le rapport de dérive s'y ajoutent aux étapes suivantes.
7. **Ollama est un service par défaut** (et non plus un profil comme en E5) : sur une machine
   propre, il n'y a pas d'Ollama installé. Son entrée télécharge le modèle au premier
   démarrage ; il n'est « healthy » qu'ensuite.
8. **`make seed` rend la machine neuve utilisable** :
   - comptes de démo, politiques, application et données fictives d'Atlas SA ;
   - puis `python -m aegis.models.bootstrap` dans le worker : si l'alias `production` est
     vide, il refait le chemin de E1-E2 pour v1 (jeux publics, nettoyage, jeu gelé, découpage,
     entraînement, évaluation, promotion selon la section 9.3). Il ne fait rien si un modèle
     est déjà en production. v3 (une heure de fine-tuning) se reproduit avec `make repro` puis
     se promeut depuis la page Modèles ;
   - l'API charge les données d'Atlas SA au premier besoin et le modèle par sa vérification
     toutes les 60 s : pas besoin de la redémarrer après `make seed`.
9. **Services d'administration non exposés** : MLflow (sans authentification), la console
   MinIO et Langfuse restent sur le réseau interne. En développement, l'override les publie sur
   `127.0.0.1`. Grafana passe par nginx (`/grafana/`) car il a son propre compte admin
   (`GRAFANA_ADMIN_PASSWORD`).
10. **Images tierces figées par version** (prom/prometheus v3.7.3, grafana 12.3.0, ollama
    0.40.25, nginx-unprivileged 1.29) ; MinIO et Langfuse par digest (ADR 0002 et 0006).
11. **Images construites sans compression des couches** (`make build` :
    `docker buildx build --output type=docker,compression=uncompressed`), puis
    `docker compose up --no-build`. Sur le poste de développement (2 cœurs, disque saturé par un
    autre projet), compresser l'image de l'API dépassait une heure : Docker abandonnait à la fin
    avec « lease does not exist », deux fois. Sans compression, le même export prend 8 min 30 s.
    L'image occupe un peu plus de place sur le disque local ; cela ne change rien pour un
    registre, qui recompresse à l'envoi.

12. **Réglages trouvés par le test sur machine propre** :
    - nom d'image fixe pour MLflow (`aegisllm-mlflow:latest`) : sans lui, Compose nommait
      l'image d'après le dossier du projet et ne trouvait pas celle de `make build` ;
    - Ollama réessaie le téléchargement du modèle après une coupure au lieu de s'arrêter ;
    - délais de démarrage du premier lancement : PostgreSQL 5 min, Grafana 1 h, avec SQLite en
      mode WAL pour ses migrations ;
    - Ollama garde le modèle en mémoire 24 h (`OLLAMA_KEEP_ALIVE`).

## Conséquences

- Premier `make up` long : construction des images et téléchargement du modèle Ollama
  (environ 2 Go). Les suivants sont rapides.
- Le navigateur avertit que le certificat n'est pas reconnu (auto-signé) ; on l'accepte une
  fois. Pour un vrai domaine, il suffit de déposer un certificat dans le volume `certs`.
- La CSP doit autoriser `'unsafe-inline'` et `'unsafe-eval'` pour les scripts : Streamlit en a
  besoin. Elle interdit en revanche tout domaine extérieur et tout affichage dans un cadre.
- Sur une machine de développement où Ollama est déjà installé, le conteneur Ollama télécharge
  le modèle une seconde fois, sauf si l'on copie les fichiers du modèle dans le volume
  `ollama_models` (fait sur le poste de développement : 1,9 Go copiés en 4 min). Le travail hors Docker (API lancée avec `make api`) reste possible
  avec l'Ollama local.
