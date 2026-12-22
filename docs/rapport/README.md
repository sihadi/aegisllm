# Rapport de projet AegisLLM (LaTeX)

## Compiler

Avec [Tectonic](https://tectonic-typesetting.github.io) (un seul exécutable, télécharge les paquets
LaTeX au premier lancement) :

```bash
cd docs/rapport
tectonic -X compile main.tex      # produit main.pdf
```

Avec une distribution TeX classique (TeX Live, MiKTeX) : `xelatex main.tex` deux fois.
Le thème (couleurs, titres, encadrés, badges) est dans `aegis.sty` ; les chapitres sont dans
`chapitres/`.

## Ajouter une capture d'écran

Chaque capture est appelée par `\capture{fichier.png}{légende}{ce qu'elle doit montrer}`.
Si `images/fichier.png` n'existe pas, un emplacement rose « Capture à insérer » s'affiche à sa
place. Il suffit de déposer l'image sous le bon nom dans `images/`, puis de recompiler.

Captures encore à fournir :

| Fichier | Contenu attendu |
|---|---|
| `docker_ps.png` | `docker compose ps` avec les 12 services *healthy* |
| `swagger.png` | page `/docs` de l'API |
| `mlflow_runs.png` | runs de l'expérience `aegis-input-classifier` |
| `mlflow_registre.png` | registre `aegis-input-classifier` avec les alias |
| `surveillance_anomalies.png` | tableau des utilisateurs anormaux (page Surveillance) |
| `revue.png` | page File de revue |
| `politiques.png` | page Politiques avec une simulation |
| `applications.png` | page Applications, clé affichée une fois |
| `audit.png` | page Journal d'audit (avant / après) |
| `systeme.png` | page État du système |
| `utilisateurs.png` | page Utilisateurs, boîte « Désactiver l'utilisateur » |
| `grafana_service.png`, `grafana_securite.png`, `grafana_modele.png` | les trois tableaux de bord |
| `langfuse.png` | une trace `aegis.chat` |
| `minio.png` | console MinIO, buckets `dvc`, `mlflow`, `reports` |

## À compléter par l'équipe

- Chapitre 2, tableau « Répartition des responsabilités ».
- Nom exact du module sur la couverture : macro `\filiere` dans `main.tex`.
