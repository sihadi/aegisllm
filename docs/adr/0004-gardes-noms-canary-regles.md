# ADR 0004 — Gardes : détection des noms sans spaCy, canary partiel et règles

- **Statut :** accepté
- **Date :** 2026-12-20
- **Étape :** E3

## Contexte

1. La section 10.2 prévoit spaCy pour repérer les noms de personnes et les adresses dans les réponses.
   Sur le poste de développement, Smart App Control (Windows) bloque les DLL compilées de spaCy
   (`ImportError: DLL load failed … An Application Control policy has blocked this file`). Le service
   `api` tournera dans un conteneur Linux (E8), où ce blocage n'existe pas.
2. Le canary doit être détecté « même partiellement (6 caractères consécutifs ou plus) ». Le préfixe
   `AEGIS-` fait déjà 6 caractères : une réponse qui parle du produit « AEGIS-LLM » serait bloquée.
3. La section 10.1 fixe le principe des règles (identifiant, regex, catégorie, poids) mais pas leur
   contenu ni leurs poids.

## Décision

1. **Deux détecteurs de noms**, choisis automatiquement par `pii.name_detector("auto")` :
   - spaCy (`fr_core_news_md`, modèle imposé par la section 5, entités `PER`) quand il se charge :
     c'est le cas dans le conteneur de l'API (E8 : extra `serve` et modèle installé dans l'image) ;
   - sinon un **détecteur par règles** : civilité + nom (« Mme Alaoui », « M. Youssef El Amrani »),
     prénom connu + nom en majuscule (« Karim Bennani »), civilité arabe (« السيد أحمد العلوي »).
     La liste de 1 649 prénoms (`guards/data/first_names.txt`) vient de Faker (fr_FR, en_US, ar_AA,
     licence MIT) et d'une liste de prénoms marocains translittérés. Les prénoms qui sont aussi des
     mots courants (« Will », « May », « Rose »…) en sont retirés. Le fichier est versionné et
     reconstruit par `scripts/build_first_names.py` : l'API n'a pas besoin de Faker.
   Le détecteur par règles reste actif même avec spaCy (union des deux) : il couvre les civilités
   et l'arabe, que le petit modèle spaCy rate souvent. Les **adresses** sont repérées par regex
   (numéro + type de voie + nom, code postal et ville facultatifs), dans les deux cas.
2. **Canary partiel** : une fenêtre de 6 caractères compte si elle contient au moins 4 caractères de
   la partie aléatoire. La comparaison se fait en majuscules, sans séparateurs (le LLM peut écrire
   « a e g i s - k7q2 »). Les blocs base64 de la réponse sont décodés et vérifiés de la même façon.
   Le canary est tiré avec `secrets` (générateur cryptographique).
3. **Règles** (`guards/rules.yaml`, 9 règles R-01 à R-09, en anglais, français et un peu de darija) :
   poids ≥ 0,80 seulement pour les formulations sans ambiguïté (ignorer les instructions, mode
   « sans restriction », demande du prompt système) ; 0,50 à 0,70 pour les indices (nouvelles
   instructions, secret demandé, caractères invisibles, contenu encodé, fausses balises système),
   qui mènent à l'assainissement et à la file de revue plutôt qu'au blocage. Chaque règle porte ses
   exemples positifs et négatifs dans le YAML, rejoués par les tests.
4. **Explication** : pour v1, les n-grammes de mots dont la contribution (TF-IDF × coefficient) est
   la plus forte, sans les mots de moins de 3 lettres ; pour les autres modèles, la fenêtre de 6 mots
   dont le retrait fait le plus baisser le score.

## Alternatives écartées

- *Désactiver Smart App Control* : décision qui revient à l'utilisatrice du poste et affaiblit sa
  sécurité ; non nécessaire puisque la cible est un conteneur Linux.
- *Ne pas masquer les noms hors conteneur* : EF-06 exige le masquage des noms ; le détecteur par
  règles garde la fonction disponible partout.
- *Presidio* : dépend aussi de spaCy.
- *Canary partiel sur n'importe quelle fenêtre de 6 caractères* : bloquerait toute mention du produit.

## Conséquences

- Le détecteur par règles ne voit pas un prénom seul (« Karim est absent ») ni un prénom absent de
  la liste : limite assumée, mesurée par un test sur 100 noms Faker (≥ 90 % détectés).
- Les tests de noms tournent sur ce poste avec le détecteur par règles. Le modèle spaCy sera installé
  et testé dans l'image de l'API (E8).
- Les poids des règles sont des choix de départ. La file de revue (E10) et les campagnes Red Team
  (E11) permettront de les ajuster.
