# ADR 0002 — Sources de données, détection de langue et image MinIO

- **Statut :** accepté
- **Date :** 2026-12-20
- **Étape :** E1

## Contexte

1. **Licence ai4privacy.** La section 8.1 demande de vérifier la licence de
   `ai4privacy/pii-masking-300k` avant usage. Son fichier `LICENSE.md` autorise uniquement l'usage
   académique non commercial et interdit, sans accord écrit, « toute forme de redistribution,
   le téléversement dans des bases de données, le partage par tout moyen ». Or le pipeline DVC
   pousse les données vers MinIO, et la CI ou les releases peuvent les republier.
2. **Langues.** Le schéma n'accepte que `en`, `fr`, `ar`. Les datasets contiennent d'autres langues
   (allemand dans `deepset/prompt-injections`). Il faut une détection de langue.
3. **MinIO.** Les images `minio/minio` et `minio/mc` ont été retirées de Docker Hub (MinIO ne publie
   plus d'images pour l'édition communautaire), et `quay.io/minio/*` demande une authentification.
   Le cahier impose pourtant MinIO comme stockage S3.

## Décisions

1. ai4privacy est **retiré du pipeline DVC**. La garde de sortie est testée sur des données
   personnelles **générées avec Faker** (formats marocains et français : téléphone, CIN, IBAN),
   ce qui respecte aussi la règle 1.1-4. Un script optionnel `scripts/fetch_ai4privacy.py`
   permet une évaluation académique locale dans `data/external/` (ignoré par Git, jamais poussé).
2. Détection de langue **par règles** (`src/aegis/data/textutils.py`) : script arabe, marqueurs du
   darija en lettres latines, puis comptage de mots-outils par langue. Les textes détectés dans
   une autre langue que en / fr / ar sont écartés et comptés dans `reports/data_stats.json`.
3. Image **`pgsty/minio`** (distribution communautaire de MinIO maintenue par le projet Pigsty,
   même binaire et même client `mc`, version RELEASE.2026-08-04), **figée par digest** dans
   `docker-compose.yml`. Elle sert au serveur et à la tâche `minio-init` qui crée les buckets.

## Alternatives écartées

- Garder ai4privacy dans DVC « parce que MinIO est local » : le dépôt et la CI le republieraient.
- `langdetect` / `fasttext` : dépendance supplémentaire (modèle de 130 Mo pour fasttext), résultats
  peu fiables sur les textes courts et inutiles pour le darija en lettres latines.
- Image MinIO locale en cache (15 mois) : impossible à télécharger sur une machine propre (ENF-15).
- SeaweedFS ou Garage (compatibles S3) : remplacerait une technologie imposée par le cahier.

## Conséquences

- La détection de langue est simple et explicable, mais imparfaite (textes très courts classés
  `en` par défaut). Le recall par langue (ENF-17) sera surtout significatif après l'augmentation (E7).
- Si `pgsty/minio` disparaît, il suffit de changer l'image : l'API S3 est la même.
