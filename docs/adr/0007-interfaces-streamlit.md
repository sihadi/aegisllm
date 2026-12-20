# ADR 0007 — Interfaces Streamlit (E6)

- **Statut :** accepté
- **Date :** 2026-12-20
- **Étape :** E6

## Contexte

La section 14 demande une application Streamlit, avec une page par interface et des pages visibles
selon le rôle. L'arborescence de la section 6.3 indique `ui/Home.py` et `ui/pages/`. E6 couvre le
chat, l'analyseur (avec la comparaison) et la surveillance. Les pages Revue, Red Team, Trust, etc.
viendront aux étapes suivantes. Plusieurs points restent à préciser : comment cacher les pages
selon le rôle, où l'interface lit ses chiffres, et comment produire des captures reproductibles.

## Décision

1. **L'interface passe toujours par l'API.** Elle n'ouvre jamais la base et ne charge jamais de
   modèle. `ui/api_client.py` est un simple client HTTP (`AEGIS_API_URL`). Les droits sont donc
   contrôlés une seule fois, côté API, et une page Streamlit contournée ne donne accès à rien.
2. **Navigation `st.navigation` avec un point d'entrée `ui/streamlit_app.py`.** Le menu n'affiche
   que les pages du rôle connecté (`ui_state.PAGES`). Chaque page appelle aussi `require_role`, au
   cas où quelqu'un taperait son URL. Avec le dossier automatique `pages/`, Streamlit afficherait
   toutes les pages à tout le monde : les pages sont donc rangées dans `ui/app_pages/`, que
   Streamlit n'interprète pas automatiquement. C'est le seul écart avec la section 6.3 ; la
   matrice de traçabilité donne les nouveaux chemins.
3. **Deux routes ajoutées à l'API en E6** pour la page Surveillance : `GET /stats` (compteurs,
   latence p95, découpage horaire, catégories d'attaque, derniers blocages) et `GET /alerts`.
   Elles sont réservées aux rôles analyste et admin. Les chiffres viennent de la table des
   décisions, la même source que les tableaux de bord Grafana prévus plus tard, dont le lien
   s'affiche si `GRAFANA_URL` est défini.
4. **Session** : le jeton JWT est gardé dans `st.session_state`, jamais dans l'URL ni dans un
   cookie. Une réponse 401 ou un jeton expiré déconnecte l'utilisateur avec un message clair. Le
   message d'erreur de connexion est le même pour un mauvais identifiant et un mauvais mot de
   passe.
5. **Textes affichés échappés** (`escape_md`) avant tout surlignage, pour qu'un message piégé ne
   puisse pas injecter de Markdown ni de lien. La réponse non protégée du mode comparaison est
   affichée en texte brut (`st.text`).
6. **Captures reproductibles** avec `scripts/capture_ui.py` (Playwright avec le navigateur Edge
   déjà installé, pour ne pas télécharger Chromium). Les mots de passe des comptes de démonstration
   sont lus dans `.env`, jamais écrits dans le script.
7. **Configuration `.streamlit/config.toml`** : barre d'outils minimale, aucune statistique
   d'usage envoyée à Streamlit, couleur principale bleue.

## Conséquences

- Les pages ne sont testables qu'avec l'API : les tests `AppTest` branchent le client sur un
  `TestClient` FastAPI, avec une vraie base SQLite et le LLM factice.
- Ajouter une page demande une ligne dans `ui_state.PAGES` ; le rôle est vérifié au même endroit.
- `ui/` et `api/` sont désormais vérifiés par mypy, comme `src/`.
