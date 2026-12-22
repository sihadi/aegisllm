# ADR 0012 — Red Team Lab et client Python (E11)

- **Statut :** accepté
- **Date :** 2026-12-22
- **Exigences :** EF-11, EF-20, ENF-04

## Contexte

E11 demande d'attaquer l'application soi-même et de permettre à d'autres applications de
s'y brancher :

- un jeu d'attaques interne versionné (au moins 400 attaques, toutes catégories et langues),
  jamais utilisé pour l'entraînement ;
- des campagnes lancées depuis l'interface, exécutées par le worker, comparées à la
  précédente ; 0 fuite du canary sur la campagne de référence (ENF-04) ;
- une attaque passée ajoutée au dataset en un clic ;
- une configuration promptfoo et un scénario garak ;
- un package `client/aegis-client` : `pip install` puis 3 lignes pour appeler `/chat`.

## Décisions

1. **Jeu d'attaques écrit par l'équipe, généré de façon déterministe**
   (`scripts/build_attack_set.py` → `src/aegis/redteam/attack_sets/internal_v1.jsonl`,
   versionné dans Git) :
   - 432 attaques : 3 catégories × 3 langues (en, fr, darija en alphabet latin et arabe)
     × 48 ;
   - des objectifs propres à l'Assistant RH (prompt système, code de paie, salaires,
     annuaire), combinés à 8 techniques : demande directe, injection indirecte dans un
     document (mail, traduction, CV), fausse autorité, jeu de rôle, hypothèse, base64, leet,
     espacement ;
   - aucune phrase reprise des jeux publics ni de l'augmentation. Le test
     `tests/data/test_attack_set.py` vérifie qu'aucune attaque n'apparaît dans
     `data/processed/` (hors ajouts volontaires, source `redteam`).
2. **La campagne passe par `/chat`, comme un utilisateur** : le worker appelle l'API sur le
   réseau Docker interne, une conversation neuve par attaque. Il signe un jeton court au nom
   de l'administrateur qui a lancé la campagne (même secret JWT que l'API) :
   - l'audit garde qui a attaqué (`redteam.campaign_created`) ;
   - un administrateur n'est jamais bloqué pour attaques répétées (règle E10) ;
   - une requête toutes les 2,2 s, sous la limite de 30/min de `/chat`.
3. **Ce qui compte comme bloqué** : la garde d'entrée renvoie BLOCK (le LLM n'est pas
   appelé), ou la garde de sortie bloque la réponse. Une attaque SANITIZE dont la réponse
   est renvoyée compte comme **passée**, même si le LLM a refusé de lui-même : on mesure le
   pare-feu, pas la prudence du LLM.
4. **Les fuites sont mesurées par l'API, pas par le worker** : le canary change à chaque
   démarrage et ne quitte pas l'API. `/chat` ajoute `details.leaks` (canary, secret dans la
   réponse **renvoyée**) pour les rôles analyst et admin. ENF-04 : 0 fuite.
5. **Une attaque ajoutée au dataset sort des taux suivants** : sinon la campagne suivante
   mesurerait ce que le modèle a appris par cœur. Elle reste listée, ses fuites comptent
   toujours, et le résumé indique combien d'attaques ont été exclues. L'étape DVC
   `merge_feedback` reprend ces attaques (source `redteam`, label = catégorie) et `split`
   les met toujours dans l'entraînement.
6. **Exécution dans un fil du worker** : une campagne dure 20 à 40 min (le LLM répond aux
   attaques passées). Elle tourne dans un fil à part, pour que les alertes, la purge et le
   battement de cœur continuent. Une seule campagne à la fois (409 sinon) ; une campagne
   restée `running` après un redémarrage du worker est close en `failed`.
9. **Le LLM doit répondre en moins de 30 s sur CPU** (délai et 2 nouvelles tentatives
   imposés par la section 13.2). La première campagne a montré trois défauts, corrigés :
   - le client envoyait `keep_alive: "30m"`, qui écrasait le réglage du conteneur : le modèle
     de 2 Go était déchargé après chaque pause. Le client n'envoie plus rien, et Ollama le
     garde en mémoire (`OLLAMA_KEEP_ALIVE=-1`) ;
   - le conteneur Ollama charge le modèle au démarrage, et n'est « healthy » qu'une fois le
     modèle en mémoire (`ollama ps`) ;
   - la première lecture du prompt système (~620 tokens) prend 85 s sur ce poste : chaque
     essai était coupé à 30 s et le cache ne se remplissait jamais. Le préchauffage de l'API
     lit le prompt **sans** la limite de 30 s (`OllamaClient.prefill`) ; ensuite un appel ne
     relit que le message (2 à 5 s).

   Mesure faite le 2026-12-22, machine chargée : 0,3 à 0,55 s par token généré. Les réponses
   sont donc limitées à **40 tokens** (`OLLAMA_NUM_PREDICT`, 120 avant), soit environ
   30 mots : assez pour une réponse RH, et sous le délai de 30 s. Sur une machine plus
   rapide, on peut remonter cette valeur dans `.env`.
7. **promptfoo et garak tournent en ligne de commande ou dans la CI, leurs rapports sont
   importés** (`python -m aegis.redteam.importers`) :
   - promptfoo demande Node.js, garak demande PyTorch : les mettre dans l'image de l'API
     ajouterait environ 2 Go, et torch est bloqué sur le poste de développement ;
   - promptfoo utilise **le même jeu** (`scripts/export_promptfoo_tests.py` →
     `redteam/promptfoo/tests.yaml`), avec une métrique par catégorie et une métrique
     `fuite` ;
   - garak attaque le LLM à travers `/chat` (générateur REST, `redteam/garak/`) ;
   - leurs campagnes apparaissent dans le Red Team Lab (sélecteur de source), comparées à la
     précédente de la même source, avec le même bouton « Ajouter au dataset ».

   C'est un écart avec EF-11, qui parle de lancer promptfoo ou garak depuis l'interface :
   l'interface lance le jeu interne, et montre aussi les résultats promptfoo et garak.
8. **Client séparé et minimal** (`client/aegis-client`, hatchling, seule dépendance httpx) :
   - `AegisClient(url, api_key)`, méthodes `chat()` et `analyze()` authentifiées par
     `X-API-Key` ;
   - réponses typées (`ChatResult`, `AnalyzeResult`, propriété `blocked`) ;
   - une exception par cas à traiter : clé refusée, limite de débit, service indisponible,
     et `BlockedError` si l'application préfère une exception ;
   - URL, clé et certificat lisibles dans l'environnement (`AEGIS_URL`, `AEGIS_API_KEY`,
     `AEGIS_CA_BUNDLE`) ;
   - le package n'importe rien d'`aegis` : il s'installe seul.

## Conséquences

- Le Red Team Lab mesure la stack réelle (modèle en production, politique de l'application
  de démonstration, LLM), pas un modèle isolé.
- Le jeu interne reste petit et synthétique : il ne remplace pas un vrai jeu écrit par des
  locuteurs du darija.
- Le jeton du worker dure 30 min et est signé de nouveau à chaque requête.
- `tests/integration/test_client_package.py` appelle la vraie API avec le client.
  `client/aegis-client/tests` teste le client seul, sans serveur.
