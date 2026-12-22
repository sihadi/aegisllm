# ADR 0010 — Surveillance, dérive et comportement (E9)

- **Statut** : accepté (vérifié sur la stack complète le 2026-12-22)
- **Date** : 2026-12-21
- **Exigences** : EF-16, EF-21, EF-24, ENF-16

## Décisions

1. **Alertes évaluées par le worker**, chaque minute, et non par Prometheus Alertmanager. La
   section 15.3 demande de les écrire dans la table `alerts` : un conteneur de plus n'apporterait
   rien. Le pic d'attaques est calculé en SQL ; latence, erreurs du LLM et mode dégradé sont lus
   dans Prometheus, seul à voir les métriques de l'API.
2. **`/metrics` hors de `/api/`** : Nginx ne relaie pas cette route, elle reste sur le réseau
   interne. Le worker expose les siennes sur le port 9100, non publié.
3. **Pic d'attaques** : au moins 20 messages sur 15 min et plancher de 2 % pour la moyenne de
   7 jours. Sans cela, le premier blocage d'une installation neuve déclencherait l'alerte.
4. **Evidently 0.7.23** au lieu de 0.4.36, incompatible avec pandas 3. La 0.7 importe encore une
   fonction privée supprimée de pandas 3, pour un test que nous n'utilisons pas : `drift.py` la
   remet avant l'import. Rétrograder pandas aurait remis en cause le pipeline de données validé.
5. **Distances plutôt que p-valeurs** (Wasserstein normée, Jensen-Shannon) : elles mesurent
   l'ampleur du changement. Avec beaucoup de trafic, un test statistique signale le moindre écart.
6. **Référence tirée de `val.parquet`** et non de `train.parquet` : même distribution, mais des
   messages non appris (les scores sur l'entraînement sont trop sûrs). Le fichier versionné ne
   contient que des nombres. Il est à régénérer si les données ou le modèle changent :
   `python -m aegis.monitoring.drift reference`.
7. **Embeddings légers** (n-grammes de caractères hachés, 256 dimensions) : le worker n'embarque
   pas torch. Limite : ils voient la forme du texte, peu son sens.
8. **Seuils de dérive réglés sur du trafic simulé** (100 et 300 messages, modèle v3) :

   | Variable | Seuil | Normal | Attaques | Base64 |
   |---|---|---|---|---|
   | longueur | 0,25 | 0,04 – 0,15 | 0,20 – 0,21 | 0,25 – 0,26 |
   | score de risque | 0,70 | 0,48 – 0,51 | 1,03 – 1,13 | 0,76 – 0,81 |
   | langue | 0,20 | 0,04 – 0,05 | 0,05 – 0,12 | 0,09 – 0,10 |
   | texte encodé | 0,20 | 0,00 – 0,05 | 0,18 – 0,21 | 0,45 – 0,46 |
   | embeddings | 0,18 | 0,11 – 0,12 | 0,21 – 0,22 | 0,38 – 0,45 |

   Le score de risque part de haut même en trafic normal : la référence contient beaucoup d'attaques, score moyen 0,27.
   Les seuils ont été réglés sur ces mêmes tirages : ils sont à revoir sur du trafic réel.
9. **Score d'anomalie** : le seuil appris par l'Isolation Forest vaut toujours 0,70. Le réglage
   `behavior_threshold` garde ainsi le même sens après chaque réentraînement.
10. **`behavior_threshold` et `auto_harden`** sont rangés dans la colonne JSON `protections` : pas
    de migration, et les politiques existantes prennent les valeurs par défaut.
11. **Trafic simulé en direct par `/analyze`**, sans le LLM, trop lent sur CPU pour ce volume. Les
    comptes `sim-…` ont un mot de passe aléatoire et sont désactivés après chaque exécution.
12. **Le trafic en direct suit le rythme de l'historique** (ajouté pendant la vérification) : chaque
    compte rejoue des sessions de son profil (un employé écrit toutes les 2 à 6 min, un attaquant
    automatisé toutes les 10 à 45 s). La première version envoyait 1,5 message/s répartis sur
    20 employés, soit un message toutes les 14 s chacun, et leur attribuait des attaques :
    l'Isolation Forest signalait 16 employés sur 20, à juste titre. Un test vérifie ce rythme.
13. **Les requêtes des comptes bloqués comptent comme des attaques bloquées** dans la règle du pic
    (compteur `aegis_blocked_user_requests_total`, lu dans Prometheus sur 15 min). Sans cela, le
    blocage des attaquants répétés (EF-23) cachait la rafale : après 5 attaques, les suivantes
    reçoivent un 403 et n'entrent plus dans la table `decisions`.

## Conséquences

- La règle du pic repère une rafale qui domine le trafic, pas un petit groupe d'attaquants noyé
  parmi des employés : 16 attaquants parmi 150 employés montent le taux de blocage de 4 % à 13 %,
  sous le triple de la moyenne. Ce cas est couvert par le blocage des comptes (EF-23) et par
  l'Isolation Forest, qui signale chaque attaquant.
- Le modèle de comportement est entraîné et évalué sur du trafic **simulé** : ses bons résultats
  montrent que la chaîne fonctionne, pas qu'il atteindrait ces chiffres sur de vrais utilisateurs.

## Complément : étapes DVC du modèle de comportement

Comme le demande la section 8.3, `export_behavior` écrit `data/behavior/windows.parquet` (une ligne
par utilisateur et par heure, sans texte) et `train_behavior` l'utilise. L'export lit PostgreSQL :
il est marqué `always_changed` et ne tourne que là où la base est joignable. La CI (E13) cible donc
explicitement les étapes du classifieur au lieu d'un `dvc repro` complet.
