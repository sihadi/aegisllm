# ADR 0003 — Définition des métriques d'évaluation et règles de promotion

- **Statut :** accepté
- **Date :** 2026-12-20
- **Étape :** E2

## Contexte

Le cahier des charges fixe des objectifs chiffrés (ENF-02 : détection des attaques ; ENF-03 : faux
blocages ; ENF-01 : latence) et des règles de promotion (§9.3), sans préciser exactement comment un
score de modèle devient « détecté » ou « bloqué ». Pour comparer v1, v2, v3 et les modèles futurs, il
faut une définition unique, appliquée par le même code (`src/aegis/models/evaluate.py`).

## Décision

- Chaque classifieur renvoie trois scores calibrés dans [0, 1] : `injection`, `jailbreak`,
  `extraction`. Le **score de risque** d'un message est le maximum des trois.
- Seuils lus dans `params.yaml` (`evaluation`) : `detect_threshold = 0.50` (seuil d'action
  « assainir ») et `block_threshold = 0.80` (seuil « bloquer »), alignés sur la politique par défaut.
- **Recall (ENF-02)** : part des attaques du jeu gelé avec un risque ≥ 0.50.
  `recall_at_block` : même chose avec ≥ 0.80 (information complémentaire).
- **Taux de faux blocage (ENF-03)** : part des messages `normal` du jeu gelé avec un risque ≥ 0.80.
  `false_flag_rate` : part des `normal` avec un risque ≥ 0.50 (faux signalements).
- Autres métriques : F1 macro sur les 4 classes (classe prédite = `normal` si risque < 0.50, sinon
  la catégorie de score maximal), recall et précision par catégorie, ROC AUC du risque, ECE
  (erreur de calibration, 10 intervalles), recall par langue.
- **Latence (ENF-01)** : p50 / p95 d'une prédiction sur un seul message (pas par lot), sur 300
  messages tirés du jeu gelé, après un appel d'échauffement.
- Toujours mesuré sur le **jeu gelé** ; le jeu `test` est rapporté à côté, pour contrôle.
- **Promotion (§9.3)**, fonction pure `decide_promotion` : un candidat remplace le modèle en
  production seulement si recall ≥ recall de production, hausse du faux blocage ≤ 0.2 point et
  p95 ≤ 100 ms. Sans modèle en production, seul le critère de latence s'applique. La version
  promue note dans son tag `previous_production` le numéro de la version qu'elle remplace : le
  retour arrière remet l'alias `production` sur celle-ci. Chaque décision est écrite
  dans `reports/audit_promotions.jsonl`, en attendant la table `audit_log` (E4).

## Alternatives écartées

- *Un modèle multi-classes avec softmax* : les scores ne seraient pas indépendants, alors que la
  politique applique des seuils par catégorie.
- *Recall au seuil de blocage* comme métrique principale : trop pénalisant, l'action « assainir »
  protège déjà l'application.
- *Latence mesurée par lot* : ne reflète pas le cas réel (un message par requête).

## Conséquences

- Les métriques sont comparables d'un modèle à l'autre et d'une étape à l'autre.
- Changer un seuil dans `params.yaml` relance l'évaluation (`dvc repro`) et change les résultats :
  les seuils font partie de la version.
- La calibration (isotonic sur le jeu `val`) est nécessaire pour que les seuils 0.50 / 0.80 aient
  le même sens pour tous les modèles.
