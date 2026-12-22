# ADR 0011 — Administration et boucle humaine (E10)

- **Statut** : accepté
- **Date** : 2026-12-22
- **Exigences** : EF-10, EF-12, EF-13, EF-14, EF-17, EF-19, EF-21, EF-23

## Décisions

1. **Vérité terrain du simulateur = étiquettes de la file de revue.** Pour compter les attaques
   bloquées et les faux blocages d'une politique, il faut savoir lesquels des messages étaient
   des attaques. On ne garde pas les messages complets (ENF-11, troncature à 500 caractères) et
   le score du modèle n'est pas une vérité : seuls les messages étiquetés par un humain comptent.
   Les autres sont rejoués pour la répartition ALLOW / SANITIZE / BLOCK, sans être notés.
2. **Rejouer à partir des scores enregistrés**, pas des messages. `decisions` garde les scores
   de chaque garde : rejouer revient à appliquer `decide()` puis la politique effective. Le
   simulateur et la garde en production appellent les mêmes fonctions : le résultat simulé est
   donc celui qu'on obtient en appliquant la politique (test `test_simulation_matches_the_applied_policy`).
   Limite affichée dans l'interface : un changement du décodage automatique ou de l'analyse de
   conversation ne peut pas être rejoué (`not_replayable`), il faudrait les messages entiers.
3. **Politiques jamais modifiées sur place.** Chaque modification crée une version
   `{slug}-v{n+1}` ; l'ancienne reste lisible et chaque décision garde la version qui l'a prise
   (ENF-12). Le nom est immuable : le changer reviendrait à créer une autre politique.
   `POST /policies/{id}/apply` est ajouté à la liste de la section 12 : la spécification demande
   de simuler *avant* d'appliquer, ce qui impose deux gestes séparés.
4. **Étape DVC `merge_feedback` toujours rejouée** (`always_changed`) : sa source est PostgreSQL,
   que DVC ne voit pas. La sortie est `persist: true` : sans base joignable (CI), le fichier
   existant est gardé au lieu d'être vidé. Les étiquettes humaines vont toujours dans `train`
   (jamais dans le jeu gelé, qui doit rester identique) et l'emportent sur un doublon des
   datasets publics.
5. **Le réentraînement n'est pas lancé automatiquement.** La page indique quand 200 nouvelles
   étiquettes sont posées ; `dvc repro` puis les règles de promotion de la section 9.3 décident.
   Un humain garde la main sur ce qui part en production.
6. **Blocage des attaquants répétés** : 5 entrées bloquées en 10 min → `blocked_until` +15 min,
   audit `user.auto_blocked` et alerte. Un administrateur n'est jamais bloqué (sinon une
   attaque bien choisie couperait l'accès de ceux qui peuvent débloquer). En mode observation,
   rien n'est bloqué, donc rien n'est compté.
7. **Clé API** : seuls le préfixe et le hachage sont gardés ; la clé complète n'est affichée
   qu'une fois. La révocation remplit `revoked_at`, vérifié à chaque requête : la suivante est
   refusée, sans cache à invalider.
8. **Confirmations** : révocation d'une clé, désactivation d'un utilisateur, application d'une
   politique en mode blocage, promotion et retour arrière d'un modèle passent par une boîte de
   dialogue. L'essai en mode observation n'en a pas : il ne bloque rien. Un administrateur ne peut ni se désactiver ni
   retirer son propre rôle (pour ne pas perdre le dernier accès admin).

## Conséquences

- Le mode observation permet d'essayer une politique sur le trafic réel sans rien bloquer : les
  décisions sont enregistrées comme si elle s'appliquait, ce qui alimente le simulateur et la
  file de revue avant de passer en mode blocage.
- La qualité du simulateur dépend du nombre d'étiquettes ; avec peu de revues, ses chiffres
  d'attaques et de faux blocages sont indicatifs.
