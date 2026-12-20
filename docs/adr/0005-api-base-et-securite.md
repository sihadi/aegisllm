# ADR 0005 — API, base de données et sécurité (E4)

- **Statut :** accepté
- **Date :** 2026-12-20
- **Étape :** E4

## Contexte

La section 11 décrit les routes, la section 12 les mesures de sécurité et la section 7 les tables,
sans préciser certains points de mise en œuvre : format de la connexion, garantie de l'« ajout
seulement », base utilisée par les tests, façon de vérifier que chaque route déclare ses rôles.

## Décision

1. **Connexion en JSON** (`{"username", "password"}`) plutôt qu'en formulaire OAuth2 : pas de
   dépendance supplémentaire (`python-multipart`), schéma plus simple pour Streamlit et le client
   Python. Dans Swagger, le jeton se colle dans *Authorize* (schéma Bearer).
2. **Ajout seulement à deux niveaux** : un garde-fou dans l'ORM (toute modification ou suppression
   d'une ligne `decisions` ou `audit_log` lève `AppendOnlyError`) et des **triggers PostgreSQL**
   créés par la migration (aucun `UPDATE` sur `decisions`, aucun `UPDATE`/`DELETE` sur `audit_log`).
   La suppression des décisions de plus de 30 jours (ENF-11) reste possible par une requête directe.
3. **Tests sur SQLite**, base créée par les **mêmes migrations Alembic** que la production : les
   migrations sont testées à chaque lancement. Les types sont portables (`Uuid`, `JSON` avec
   variante `JSONB` sous PostgreSQL). La migration a aussi été appliquée, annulée et réappliquée
   sur PostgreSQL, et `alembic check` ne détecte aucun écart avec les modèles.
4. **Contrôle d'accès vérifiable** : `require_role(...)` et `public` marquent leurs dépendances ;
   `api.main.ROUTERS` liste tous les routeurs ; le test parcourt chaque route et échoue si une seule
   n'a pas de déclaration. (FastAPI 0.168 n'expose plus les routes incluses à plat dans `app.routes`.)
   Un utilisateur dont le rôle a changé depuis l'émission de son jeton est refusé (401).
5. **Limitation de débit** : par adresse IP sur `/auth/token` (toutes les tentatives comptent) ;
   la clé « par utilisateur » prévue pour `/chat` est prête (`user_or_ip`) pour l'E5.
6. **Taille des requêtes** : le middleware lit le corps (64 Ko au plus) avant FastAPI et refuse au-delà
   (413), même sans `Content-Length` (envoi par morceaux). Un message de plus de 4 000 caractères
   donne aussi 413 (et non 400).
7. **Signalements** (`/feedback`) : `label` et `category` de `review_items` sont réservés à la
   décision de l'analyste (EF-10) ; l'avis de l'utilisateur va dans `comment`, masqué. Un utilisateur
   simple ne peut signaler que ses propres décisions (404 sinon, pour ne pas révéler leur existence).
8. **Modèle de la garde** chargé au démarrage depuis l'alias `production` (fichier en secours),
   avec une sonde légère toutes les 60 s qui ne recharge le modèle que si l'alias a changé.
9. Démarrage de production par fabrique : `uvicorn api.main:build --factory`.

## Alternatives écartées

- *Formulaire OAuth2* : ajoute une dépendance pour un seul usage.
- *Base PostgreSQL de test (testcontainers)* : plus fidèle mais lente et dépendante de Docker en CI ;
  les triggers PostgreSQL ont été vérifiés à la main sur la base réelle.
- *Vérifier les rôles seulement par revue de code* : un oubli passerait inaperçu.

## Conséquences

- Les comportements propres à PostgreSQL (triggers, JSONB) ne sont pas couverts par la CI ; ils seront
  vérifiés à nouveau dans la stack Docker complète (E8, E12).
- L'export CSV neutralise les cellules commençant par `=`, `+`, `-`, `@` (injection de formule).
