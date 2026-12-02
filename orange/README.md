# Exploration avec Orange (phase 1, étape 8)

**Ouvrir `exploration_saisons.ows` dans Orange (Fichier → Ouvrir). C'est tout : les données se chargent seules.**

Si Orange signale un fichier manquant : lancer `make data` (ou `.venv/bin/dvc pull`) pour recréer `orange/donnees/`.

## Ce que contient le workflow

| Widget | Rôle |
|---|---|
| Saisons - entraînement (≤ 2015) | 70 saisons (Youssef Ben Tachfine, Agadir) |
| Saisons - validation + test (2016-2023) | 16 saisons, jamais vues à l'entraînement |
| Tableau | Voir les données |
| Pluie de décembre par classe | Distribution : décembre sépare-t-il les saisons sèches ? |
| Novembre vs décembre | Nuage de points coloré par classe |
| Arbre, Forêt aléatoire, Régression logistique | Trois modèles sans code |
| Test and Score | Entraîne sur ≤ 2015, teste sur 2016-2023 ; classe suivie : `seche` |
| Matrice de confusion | Où les modèles se trompent |

- **Cible** : `classe` (seche / normale / humide).
- **Variables** : la station et la pluie de septembre à décembre, c'est-à-dire ce qu'on sait **au 1er janvier**.
- **Méta** : le reste (pluie de janvier à août, cumul), pour ne pas tricher.

## Résultats attendus (Test and Score, classe « seche »)

| Modèle | Rappel | Précision |
|---|---|---|
| Arbre | 0,38 | 0,50 |
| Forêt aléatoire | 0,63 | 0,71 |
| Régression logistique | 0,75 | 0,67 |

Seulement 16 saisons de test : ces chiffres sont fragiles, mais ils montrent que la pluie d'automne contient déjà de l'information.
Le meilleur score Orange sera enregistré dans MLflow comme l'exécution de l'outil `orange` (phase 3).

Le fichier est généré avec Orange 3.40 (version Anaconda de l'équipe) et vérifié aussi avec la 3.41 :
le format des réglages du widget File a changé entre ces versions, donc régénérer avec la version utilisée.

Le fichier `.ows` est généré par script : en cas de changement de colonnes, demander à le régénérer plutôt que de le modifier à la main.
