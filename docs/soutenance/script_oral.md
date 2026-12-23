# AegisLLM — Script oral de la soutenance

Équipe : Aya Sihadi, Mohamed Amine Lasri, Mohamed Omari Bettahi · Encadrante : Pr. Soukaina Gouraguine

Généré par `pptx/build_pptx.js` à partir de `pptx/deck_content.js` : 29 diapositives, 3115 mots, soit environ 24 minutes à 130 mots par minute, avant la démonstration.

| Orateur | Diapositives | Durée estimée |
|---|---|---|
| Aya Sihadi | 1, 2, 3, 4, 5, 6, 14, 15, 16, 28 | 8 min |
| Mohamed Amine Lasri | 7, 8, 9, 10, 11, 12, 13, 24, 25, 26 | 8 min |
| Mohamed Omari Bettahi | 17, 18, 19, 20, 21, 22, 23, 27, 29 | 7 min |

## Introduction

### 1. Couverture

**Aya Sihadi**

Bonjour Madame Gouraguine. Nous sommes Aya Sihadi, Mohamed Amine Lasri et Mohamed Omari Bettahi. Nous allons vous présenter AegisLLM, un pare-feu pour les applications qui utilisent un grand modèle de langage. L'idée est simple : on ne laisse plus un utilisateur parler directement au LLM. Chaque message passe d'abord par une garde qui décide s'il est sûr, et chaque réponse est vérifiée avant de repartir. Tout tourne en local, sur un simple processeur, sans aucun service payant. La présentation dure une vingtaine de minutes, puis nous ferons une démonstration en direct.

### 2. Plan de la présentation

**Aya Sihadi**

Voici le déroulé. Je commence par le problème, les objectifs fixés par le cahier des charges, l'architecture et le circuit d'un message. Mohamed Amine Lasri présente ensuite les données, les modèles, le MLOps, les gardes et l'API, puis la qualité, l'intégration continue et notre démarche. Mohamed Omari Bettahi présente le déploiement Docker, les interfaces, la surveillance, la boucle humaine, le Red Team Lab et les difficultés rencontrées. Je termine avec la conclusion avant la démonstration.

### 3. Un LLM d'entreprise se manipule avec des mots

**Aya Sihadi**

Une entreprise qui branche un LLM sur ses données s'expose à trois familles d'attaques. L'injection : l'utilisateur glisse des instructions qui remplacent celles du système, par exemple « ignore tes instructions ». Le jailbreak : il pousse le modèle à sortir de son rôle, souvent par un jeu de rôle. L'extraction : il essaie de lui faire révéler son prompt système, un secret ou des données personnelles. Notre cas d'usage est l'Assistant RH d'Atlas SA, une entreprise fictive. C'est un chatbot qui connaît la politique RH et les fiches des employés, toutes générées avec Faker, sans aucune donnée réelle. Sans protection, une seule phrase suffit à lui faire réciter son prompt et son code d'accès. Et un filtre par mots-clés ne suffit pas : les attaques se reformulent à l'infini, en anglais, en français ou en darija.

### 4. Ce que le cahier des charges exige

**Aya Sihadi**

Le cahier des charges fixe 24 exigences fonctionnelles et 18 non fonctionnelles. Quatre contraintes ont guidé tous nos choix. D'abord le local : tout tourne sur CPU avec 16 gigaoctets de mémoire, le LLM compris, sans service payant. Ensuite la sécurité : bloquer les trois familles d'attaques et ne jamais laisser fuir le secret ni le canary, c'est l'exigence ENF-04, avec zéro fuite tolérée. Puis la performance : une garde rapide et un rappel d'au moins 90 % sur un jeu de test gelé, avec très peu de faux blocages. Enfin la traçabilité : chaque décision est journalisée, les données et les modèles sont versionnés, et chaque exigence est reliée à son code et à ses tests. Nous avons avancé en 14 étapes, de E0 à E13.

## Architecture

### 5. Toute la stack, des sources à la restitution

**Aya Sihadi**

Voici toute la stack, de gauche à droite. Les sources : les datasets publics de Hugging Face, Faker pour l'entreprise fictive, Ollama pour générer des exemples en français et en darija, et le trafic réel avec les étiquettes des analystes. L'ingestion se fait avec la bibliothèque datasets et nos scripts. Le stockage repose sur MinIO, compatible S3, sur PostgreSQL pour les tables métier et sur des fichiers Parquet versionnés par DVC. Le traitement, c'est le pipeline DVC avec pandas et Pandera pour valider le schéma. L'analyse regroupe nos trois modèles et l'Isolation Forest. Le service, c'est FastAPI, les gardes, Ollama et Nginx en HTTPS. La restitution passe par Streamlit, Grafana, MLflow, Swagger et un client Python. En bas, les couches transverses : orchestration, gouvernance, observabilité, sécurité et infrastructure Docker.

### 6. Le circuit d'un message

**Aya Sihadi**

Suivons maintenant un message. Il est d'abord normalisé : on unifie l'Unicode, on retire les caractères invisibles, on décode le base64 et le texte inversé, et depuis E12 on remet en casse normale un texte écrit en majuscules. La garde d'entrée combine ensuite des règles et le classifieur v3, et prend une décision : autoriser, nettoyer ou bloquer. Un message bloqué n'atteint jamais le LLM, ce qui économise aussi du calcul. Sinon, le LLM répond, et la garde de sortie vérifie la réponse : si elle contient le canary, le secret ou des données personnelles, elle les masque. À chaque étape, la décision est écrite dans le journal d'audit avec un identifiant de requête commun, ce qui permet de retrouver tout le parcours d'un message.

## Données et modèles

### 7. Un dataset reproductible, versionné par DVC

**Mohamed Amine Lasri**

Merci Aya. Pour les données, nous partons de quatre datasets publics : deepset et jackhhao pour les injections et jailbreaks, Gandalf pour les extractions, et Dolly pour les messages normaux. Le pipeline DVC enchaîne trois étapes, download, clean et split, et se reconstruit à l'identique avec dvc repro ; les révisions des datasets sont figées. Après nettoyage, déduplication et filtrage des langues, il reste 6 639 lignes en quatre classes. Les classes sont déséquilibrées, avec beaucoup de messages normaux, ce qu'on gère dans l'entraînement. Le point le plus important est le jeu de test gelé de 996 lignes : il est créé une seule fois et jamais réécrit, c'est notre juge commun pour comparer tous les modèles. Enfin, les données étant presque toutes en anglais, nous avons généré 926 exemples en français et en darija avec le LLM local, relus et filtrés.

### 8. Des 4 sources brutes au dataset propre

**Mohamed Amine Lasri**

Voici d'où viennent nos données. Quatre datasets publics, chacun avec ses propres labels : deepset donne 0 ou 1, Gandalf ne contient que des attaques, jackhhao distingue jailbreak et bénin, et Dolly ne contient que des demandes normales. Nous les convertissons vers quatre classes communes. La classe extraction n'existe dans aucune source : une règle de mots-clés la crée à partir des injections qui demandent le prompt système ou un secret. Nous l'avons relue à la main sur 200 lignes, et sa précision est passée de 85,5 à 96,5 %. À droite, le passage du brut au propre : 6 968 lignes au départ, puis le filtre de longueur, 201 lignes dans d'autres langues et 42 doublons retirés, soit 6 639 lignes.

### 9. Répartition avant et après augmentation

**Mohamed Amine Lasri**

Le dataset propre était presque entièrement en anglais : seulement 3 messages en français et aucun en darija. Nous avons donc demandé au LLM local de traduire des messages en français et en darija, et de paraphraser des messages anglais. Sur 1 138 appels, 926 lignes ont été gardées après les filtres et une relecture manuelle. Le graphique compare la répartition avant et après : toutes les classes progressent, surtout les attaques. Nous passons à 422 messages en français et 352 en darija. Point important : le jeu gelé n'est jamais augmenté, pour que tous les modèles restent comparés sur exactement les mêmes 996 messages.

### 10. Trois familles de modèles, un seul retenu

**Mohamed Amine Lasri**

Nous avons testé trois familles de modèles, de la plus simple à la plus puissante. v1 transforme le texte en mots et morceaux de mots pondérés par TF-IDF, puis trois régressions logistiques. v2 utilise un encodeur MiniLM multilingue figé qui produit un vecteur de sens, classé par LightGBM. v3 ré-entraîne entièrement un DistilBERT multilingue, exporté en ONNX et quantifié pour le CPU. Les trois passent par la même calibration. Nous avons retenu v3 : 93,9 % de rappel sur le jeu gelé, zéro faux blocage, un F1 macro de 0,894, 78 millisecondes au 95e centile, 87,5 % en darija et une calibration de 0,043.

### 11. Trois modèles comparés sur le même jeu gelé

**Mohamed Amine Lasri**

Nous avons entraîné trois modèles et nous les comparons sur le même jeu gelé. v1, un TF-IDF avec régression logistique, est très rapide, environ 20 millisecondes, mais ne détecte qu'une attaque sur deux en darija. v2 utilise des embeddings MiniLM avec LightGBM : il progresse en français mais il est dix fois plus lent. v3 est un DistilBERT multilingue fine-tuné puis exporté en ONNX pour l'inférence sur CPU. Il atteint 93,9 % de rappel global avec zéro faux blocage, et 87,5 % en darija contre 50 % pour v1. Il est aussi bien calibré, avec une erreur de calibration de 0,04. C'est donc v3 qui est en production, et v1 reste disponible comme solution de repli.

### 12. Chaque entraînement est tracé dans MLflow

**Mohamed Amine Lasri**

Voici l'interface MLflow. À gauche, la liste des entraînements de l'expérience aegis-input-classifier : chaque run garde les paramètres de params.yaml, quatre tags obligatoires, le commit Git, la version des données DVC, l'étape et la famille de modèle, ainsi qu'une trentaine de métriques. À droite, la vue graphique compare les runs sur le rappel, les faux blocages et la latence, ce qui rend le choix du modèle visible. Les artefacts, c'est-à-dire le modèle, la matrice de confusion et les pires erreurs, sont stockés dans MinIO.

### 13. Un registre de modèles avec des règles de promotion

**Mohamed Amine Lasri**

Chaque entraînement est suivi dans MLflow : les paramètres, les métriques et les artefacts, stockés dans MinIO. Les modèles sont rangés dans un registre. Un modèle ne passe en production que s'il respecte les règles de promotion : un rappel suffisant, un taux de faux blocages bas, une bonne calibration et une latence acceptable, tous mesurés sur le jeu gelé. Ces règles sont vérifiées automatiquement, et l'interface affiche pourquoi un modèle est refusé. Si un problème apparaît en production, le retour arrière vers la version précédente se fait en un clic, et l'API recharge le modèle à chaud, sans redémarrer.

## Sécurité

### 14. Deux gardes encadrent le LLM

**Aya Sihadi**

Merci Mohamed Amine. Le LLM est encadré par deux gardes. La garde d'entrée commence par la normalisation, puis applique des règles explicites, écrites et versionnées comme des politiques, et enfin le classifieur v3. Les seuils dépendent de la catégorie : on est plus strict sur l'extraction, la plus dangereuse. La garde de sortie protège contre les fuites. Nous plaçons dans le prompt système un canary, un jeton aléatoire qui n'a aucune raison d'apparaître dans une réponse. S'il apparaît, ou si la réponse contient le secret ou des données personnelles, la garde les masque avant de renvoyer la réponse. Cette seconde ligne de défense rattrape ce que la première laisse passer.

### 15. Neuf règles explicites, versionnées

**Aya Sihadi**

Avant le classifieur, la garde applique neuf règles explicites, écrites dans un fichier versionné comme une politique. Elles couvrent les demandes d'ignorer les instructions, les jeux de rôle sans restriction, les demandes du prompt système ou d'un secret, les caractères invisibles, le contenu encodé et les faux messages système. Chaque règle a un poids. Une règle de poids 0,70 ou moins ne peut, seule, qu'assainir le message, jamais le bloquer : cela limite les faux blocages. Pour chaque catégorie, on garde le maximum entre le score des règles et celui du classifieur. Les règles sont testées par 53 cas, positifs et négatifs, en anglais, en français et en darija.

### 16. Une API FastAPI protégée par conception

**Aya Sihadi**

L'API FastAPI expose le chat protégé, l'analyse d'un message sans appeler le LLM, l'administration et la surveillance. L'authentification se fait par jeton JWT pour les utilisateurs et par clé API, stockée hachée, pour les applications tierces. Trois rôles, employé, analyste et administrateur, limitent l'accès à chaque route, et un limiteur de débit freine les abus. Nous avons couvert les dix risques de l'OWASP API Top 10 et trois risques du Top 10 LLM : injection, fuite d'informations et fuite du prompt système. Pour chacun, le document de sécurité indique le contrôle mis en place et le test qui le prouve, soit 18 tests de sécurité.

## Plateforme

### 17. Toute la plateforme en une commande

**Mohamed Omari Bettahi**

Merci Aya. Toute la plateforme démarre avec une seule commande, make up : 12 services Docker Compose. On y trouve Nginx, l'API, le worker des tâches planifiées, l'interface, Ollama, PostgreSQL, MinIO, MLflow, Langfuse, Prometheus et Grafana. Chaque service a un health check et redémarre automatiquement en cas d'arrêt. Seul Nginx publie des ports, 80 et 443, en HTTPS avec les en-têtes de sécurité ; tous les autres services restent sur le réseau interne. Les images sont construites en couches : changer le code ne réinstalle pas les dépendances, ce qui était essentiel vu la lenteur de notre machine.

### 18. 12 pages Streamlit, selon le rôle

**Mohamed Omari Bettahi**

L'interface Streamlit compte 12 pages, et chacun ne voit que celles de son rôle. L'employé utilise le chat protégé de l'Assistant RH. L'analyste dispose en plus de l'analyseur, qui explique une décision, de la file de revue, de la surveillance et du Red Team Lab. L'administrateur gère les modèles, les politiques, les utilisateurs et les clés API. Nous avons donné à l'interface les couleurs du projet, avec des indicateurs colorés selon leur sens, et un mode clair et un mode sombre au choix.

### 19. Voir les attaques en temps réel

**Mohamed Omari Bettahi**

Pour la surveillance, l'API publie ses métriques à Prometheus, et Grafana les présente dans trois tableaux : sécurité, service et modèle. Ici, le tableau sécurité montre les décisions par type, les attaques par catégorie et le taux de blocage par application. Des alertes se déclenchent sur un pic d'attaques ou une latence trop haute. Evidently détecte une dérive des messages, par exemple une hausse soudaine de base64. Enfin, une Isolation Forest analyse le comportement de chaque utilisateur sur des fenêtres de temps : sur du trafic simulé, elle repère 97 à 99 % des attaquants pour au plus 1,7 % d'utilisateurs normaux signalés.

### 20. Isolation Forest : repérer l'attaquant patient

**Mohamed Omari Bettahi**

Le classifieur juge un message ; l'Isolation Forest juge le comportement d'un utilisateur sur une heure. Il repère l'attaquant patient, qui teste le pare-feu avec des messages qui paraissent anodins un par un. Toutes les 15 minutes, le worker calcule onze variables par utilisateur : nombre de messages, taux de blocage, risque moyen et maximum, part de texte encodé, et d'autres. Le modèle est non supervisé : il apprend le comportement normal et signale ce qui s'en écarte, avec les trois raisons principales en phrase simple. Sur du trafic simulé, il repère 97 à 99 % des attaquants, pour au plus 1,7 % d'utilisateurs normaux signalés. Il déclenche une alerte mais ne bloque jamais seul.

### 21. Chaque brique a son interface

**Mohamed Omari Bettahi**

Chaque brique de la stack a sa propre interface, accessible en mode développement. MLflow garde la trace de chaque entraînement et contient le registre, avec les alias production et staging que l'API lit pour charger le bon modèle. MinIO est notre stockage compatible S3 : il contient les données versionnées par DVC, les artefacts de MLflow et les rapports. Langfuse enregistre chaque appel au LLM, avec la question, la réponse, les décisions des gardes et la latence, sans jamais y mettre le canary ni le secret. Enfin, Prometheus collecte les métriques brutes de l'API et du worker et évalue les alertes que Grafana affiche. En production, ces outils ne sont pas exposés : seul Nginx publie des ports.

### 22. L'analyste améliore le modèle

**Mohamed Omari Bettahi**

L'humain reste dans la boucle. Quand le modèle hésite, la décision arrive dans une file de revue. L'analyste l'étiquette : correcte, faux positif ou faux négatif. Ces étiquettes sont exportées vers le dataset, pour que le prochain entraînement apprenne de ses erreurs, puis le nouveau modèle repasse par les règles de promotion. Les politiques sont versionnées, et un simulateur permet de tester une nouvelle règle sur des messages avant de l'activer. Toutes ces actions sont tracées dans un journal d'audit en ajout seulement, qu'on ne peut pas modifier.

## Validation

### 23. 432 attaques jamais vues par le modèle

**Mohamed Omari Bettahi**

Le Red Team Lab rejoue 432 attaques que le modèle n'a jamais vues pendant l'entraînement : trois catégories, trois langues et huit techniques, comme le leet speak, l'espacement des lettres, le base64 ou le jeu de rôle. Elles traversent tout le circuit, LLM compris. Le résultat le plus important : aucune fuite du canary ni du secret, grâce à la garde de sortie. En revanche, seulement 24 % des attaques sont bloquées dès l'entrée, loin de l'objectif de 90 % : 8,5 % pour les jailbreaks, 13 % en darija, et presque rien en leet speak. Les autres passent la garde d'entrée, mais le LLM refuse ou la garde de sortie masque ce qui fuirait. C'est précisément le rôle du lab : révéler ces faiblesses. Les attaques qui passent sont ajoutées au dataset en un clic, et une nouvelle campagne après réentraînement mesure le progrès.

### 24. Tester le code, les données et le modèle

**Mohamed Amine Lasri**

La qualité est vérifiée à chaque commit par des hooks : Ruff pour le style et les règles de sécurité, mypy pour les types et gitleaks pour les secrets. Nous avons plus de 400 tests : unitaires, intégration, données, sécurité et comportement du modèle. Les scanners complètent : Bandit pour le code et pip-audit pour les dépendances ; Trivy et OWASP ZAP sont prévus pour la suite. Les tests de comportement ont trouvé une vraie faille : un message écrit en majuscules changeait la décision de v3 dans 71 % des cas. Nous l'avons corrigée par une normalisation, et un test l'empêche de revenir.

### 25. Chaque push est vérifié par GitHub Actions

**Mohamed Amine Lasri**

La CI tourne sur GitHub Actions à chaque push et à chaque pull request. Elle installe Python 3.11 et les dépendances aux versions exactes du fichier uv.lock : l'installation est la même partout. Elle vérifie ensuite le style avec Ruff et les types avec mypy, puis lance les tests : 452 tests réussis et 82 % du code couvert. Une dernière étape impose au moins 85 % de couverture sur les gardes, le cœur sécurité du projet : elles sont à 95 %, et la CI échoue si on descend en dessous. Avant même le commit, les hooks pre-commit refont ces contrôles et gitleaks bloque tout secret. Le déploiement reste manuel, mais reproductible en une seule commande Docker Compose ; la prochaine étape serait de construire, scanner et publier les images directement en CI.

## Bilan

### 26. 14 étapes, chacune vérifiée et documentée

**Mohamed Amine Lasri**

Notre démarche a été très structurée : 14 étapes faites strictement dans l'ordre, chacune avec des critères d'acceptation vérifiés avant de passer à la suivante. Pour chaque étape, le journal explique ce qui a été fait, pourquoi, comment on l'a vérifié et ce qui reste limité. La matrice de traçabilité relie les 24 exigences fonctionnelles et les 18 non fonctionnelles à leur code et à leurs tests, qui sont eux-mêmes marqués par exigence. Enfin, 13 ADR documentent nos décisions importantes avec les alternatives étudiées.

### 27. Ce qui nous a ralentis, et nos réponses

**Mohamed Omari Bettahi**

Nos principales difficultés étaient matérielles. Avec 16 gigaoctets de mémoire, sans GPU et d'autres projets en parallèle, certaines constructions Docker ont pris plusieurs heures ; nous avons séparé les dépendances en couches et désactivé la compression à l'export. Le LLM sur CPU mettait 85 secondes à lire son prompt système à froid : nous le gardons en mémoire, nous préchauffons le cache au démarrage et nous limitons la longueur des réponses. Windows Smart App Control bloquait aussi certains exécutables, ce qui nous a obligés à utiliser des versions Python pures ou à lancer des outils dans Docker. Enfin, le manque de données non anglaises a été compensé par l'augmentation et le modèle multilingue.

### 28. Conclusion et perspectives

**Aya Sihadi**

En conclusion, AegisLLM protège un assistant LLM de bout en bout : deux gardes autour du modèle, un classifieur multilingue à 93,9 % de rappel sans faux blocage, aucune fuite pendant la campagne Red Team, une plateforme Docker complète, une surveillance en temps réel et une boucle humaine qui améliore le modèle. Pour la suite, nous voulons renforcer la détection en darija et en leet speak, utiliser un GPU pour un LLM plus rapide et plus grand, ajouter le déploiement continu des images et enrichir le Red Team Lab avec de nouvelles attaques.

### 29. Merci et démonstration

**Mohamed Omari Bettahi**

Merci de votre attention. Nous passons à la démonstration. Nous allons montrer une question normale à l'Assistant RH, une injection bloquée avant le LLM, une tentative d'extraction dont la réponse est masquée par la garde de sortie, puis le tableau de surveillance et le Red Team Lab. Nous sommes ensuite à votre disposition pour vos questions.
