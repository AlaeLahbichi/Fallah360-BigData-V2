# Orange : un dossier par modèle

```
orange/
├── donnees/                      fichiers .tab produits par le pipeline DVC (make data)
├── orange_M1/                    tout ce qui concerne M1 dans Orange
│   ├── m1_tous_algorithmes.ows   workflow M1 de bout en bout (phase 3)
│   ├── exploration_saisons.ows   exploration de M1 (phase 1)
│   ├── m1_orange_modele.pkcls    meilleur modèle Orange, exporté par make orange-m1 (widget Load Model)
│   └── modeles/                  un modèle entraîné par algorithme, écrit par les widgets « Sauvegarde · … »
│       ├── gradient_boosting.pkcls, regression_logistique_l1.pkcls, regression_logistique_l2.pkcls
│       └── foret_aleatoire.pkcls, extra_trees.pkcls, xgboost.pkcls
├── orange_M2/                    tout ce qui concerne M2 (crue de l'oued le lendemain)
│   ├── m2_tous_algorithmes.ows   workflow M2 de bout en bout (phase 4)
│   ├── m2_orange_modele.pkcls    meilleur modèle Orange, exporté par make orange-m2
│   └── modeles/                  les 6 modèles entraînés, écrits par les widgets « Sauvegarde · … »
├── orange_M3/                    tout ce qui concerne M3 (écart de rendement par culture, régression)
│   ├── m3_tous_algorithmes.ows   workflow M3 de bout en bout (phase 4)
│   ├── m3_orange_modele.pkcls    meilleur modèle Orange, exporté par make orange-m3
│   └── modeles/                  les 6 modèles entraînés, écrits par les widgets « Sauvegarde · … »
├── orange_M4/                    tout ce qui concerne M4 (réserve des barrages à J+7, régression)
│   ├── m4_tous_algorithmes.ows   workflow M4 de bout en bout (phase 4)
│   ├── m4_orange_modele.pkcls    meilleur modèle Orange, exporté par make orange-m4
│   └── modeles/                  les 6 modèles entraînés, écrits par les widgets « Sauvegarde · … »
├── generer_tous_algorithmes.py   génère orange_Mx/mx_tous_algorithmes.ows
├── generer_workflow.py           génère orange_M1/exploration_saisons.ows
├── executer_m1.py                rejoue les algorithmes de M1 et exporte le meilleur
├── executer_m2.py                rejoue les algorithmes de M2 et exporte le meilleur
├── executer_m3.py                rejoue les algorithmes de M3 et exporte le meilleur
└── executer_m4.py                rejoue les algorithmes de M4 et exporte le meilleur
```

| Commande | Rôle |
|---|---|
| `make orange MODELE=m1` | Régénère `orange_M1/m1_tous_algorithmes.ows` (Python de votre Orange : `/opt/anaconda3/bin/python`, sinon `ORANGE_PY=…`) |
| `make orange-m1` | Rejoue les algorithmes, garde le meilleur sur la validation : modèle dans `orange_M1/`, scores et prédictions dans `reports/orange/` (lus par MLflow) |
| `make orange MODELE=m2` / `make orange-m2` | Idem pour M2 (`orange_M2/`) |
| `make orange MODELE=m3` / `make orange-m3` | Idem pour M3 (`orange_M3/`, régression) |
| `make orange MODELE=m4` / `make orange-m4` | Idem pour M4 (`orange_M4/`, régression) |

Ajouter un modèle : une entrée dans `MODELES` de `generer_tous_algorithmes.py` (dossier `orange_M2/` créé seul).

## M1 (`orange_M1/m1_tous_algorithmes.ows`)

Ouvrir le fichier dans Orange : tout se calcule seul. Cinq étapes, de gauche à droite :

| Étape | Widgets | Ce qu'on y voit |
|---|---|---|
| 1 · Données | Données M1 (430 lignes), Tableau, Répartition train / validation / test | toutes les lignes étiquetées ; graphique du nombre de lignes par jeu, coloré par classe |
| 2 · Répartition | 3 « Select Rows » sur la colonne `jeu` | entraînement ≤ 2015 (350), validation 2016-2019 (40), test 2020-2023 (40) : découpage dans le temps, sans fuite (pas de Data Sampler, qui tire au hasard) |
| 3 · Algorithmes | Gradient Boosting, Régression logistique L1, Régression logistique L2, Forêt aléatoire, Extra Trees, XGBoost, et pour chacun un widget « Sauvegarde · … » (Save Model) | entraînés sur l'entraînement seulement ; chaque modèle est enregistré automatiquement dans `orange_M1/modeles/` à l'ouverture du workflow (fichiers non suivis par Git : ils sont recréés) |
| 4 · Évaluation | Test and Score en validation et en test ; pour chacun : Graphe des scores, Tableau des scores, Matrice de confusion, Courbe ROC « seche », Calibration | « Graphe des scores » = diagramme en barres par algorithme (rappel « seche » par défaut ; choisir précision, F1 ou exactitude dans le widget) |
| 5 · Explication | Explication SHAP et Importance par permutation, pour la régression logistique L1 (meilleure sur la validation) et la forêt aléatoire | quels facteurs poussent vers « seche », calculé sur la validation |

Correspondance avec les AutoML du projet (mêmes familles ; réglages par défaut dans Orange, alors que FLAML et H2O
cherchent les réglages) :

| Dans Orange | FLAML | H2O |
|---|---|---|
| Gradient Boosting (scikit-learn) | | GBM |
| Régression logistique L1 | `lrl1` | |
| Régression logistique L2 | | GLM |
| Forêt aléatoire | `rf` | DRF |
| Extra Trees (Python Script, scikit-learn ; s'exécute seul à l'ouverture) | `extra_tree` | XRT |
| XGBoost | `xgboost` | XGBoost (absent de H2O sur Mac Apple Silicon) |

Résultats (`make orange-m1`, classe « seche ») :

| Algorithme | Rappel val. | Précision val. | Rappel test | Précision test |
|---|---|---|---|---|
| **Régression logistique L1** (retenue) | 0,53 | 0,62 | 0,48 | 0,86 |
| Régression logistique L2 | 0,53 | 0,57 | 0,48 | 0,86 |
| Forêt aléatoire | 0,47 | 0,58 | 0,40 | 0,62 |
| Extra Trees | 0,47 | 0,50 | 0,52 | 0,76 |
| XGBoost | 0,33 | 0,50 | 0,36 | 0,69 |
| Gradient Boosting | 0,27 | 0,50 | 0,44 | 0,79 |

Le meilleur est choisi sur la validation (précision ≥ 0,50, puis rappel, puis F1), jamais sur le test.
Seulement 3 saisons sèches en validation et 5 en test : les écarts de 0,1 à 0,2 ne sont pas significatifs.
Comparaison avec FLAML, H2O et EBM : `reports/m1_comparaison.html` (make rapport).

## M2 (`orange_M2/m2_tous_algorithmes.ows`)

Même workflow en 5 étapes, mêmes 6 algorithmes. Ce qui change :

| Étape | Pour M2 |
|---|---|
| 1 · Données | 24 830 lignes : une ligne = station (Aït Melloul, Talaint) × jour J ; 21 facteurs connus le soir de J ; classe `crue` = débit de J+1 ≥ 10 m³/s (`oui` / `non`) ; le débit de J+1 est en méta |
| 2 · Répartition | entraînement ≤ 2015 (19 356 jours, 489 crues), validation 2016-2019 (2 554, 16), test 2020-2023 (2 920, 7) |
| 3 · Algorithmes | crues rares (2,5 % des jours) : « classes équilibrées » cochées pour la régression logistique, la forêt et Extra Trees ; modèles écrits dans `orange_M2/modeles/` |
| 4 · Évaluation | « Graphe des scores » montre la **PR-AUC « oui »** (métrique principale de M2) ; rappel, précision, F1 et exactitude au choix dans le widget. Rappel et précision sont pris au seuil 0,5 d'Orange (dans MLflow, le seuil est choisi sur la validation). L'exactitude (≈ 1,00) ne veut rien dire : dire « jamais de crue » fait déjà 99 % |
| 5 · Explication | SHAP et importance par permutation pour la régression logistique L1 et la forêt aléatoire, sur la validation |

Résultats (`make orange-m2`, PR-AUC « crue ») ; la référence « demain = aujourd'hui » fait 0,38 en validation :

| Algorithme | Validation | Test |
|---|---|---|
| **XGBoost** (retenu) | 0,74 | 0,63 |
| Extra Trees | 0,72 | 0,56 |
| Gradient Boosting | 0,70 | 0,58 |
| Régression logistique L2 | 0,64 | 0,55 |
| Régression logistique L1 | 0,62 | 0,56 |
| Forêt aléatoire | 0,51 | 0,62 |

16 jours de crue en validation et 7 en test (aucun à Talaint en validation) : écarts de quelques centièmes non significatifs.

## M3 (`orange_M3/m3_tous_algorithmes.ows`)

Même workflow en 5 étapes, mais en **régression** (cible numérique). Ce qui change :

| Étape | Pour M3 |
|---|---|
| 1 · Données | 1 200 lignes : une ligne = produit (100 cultures, production nationale) × saison agricole ; 14 facteurs connus fin mai ; cible `ecart_rendement_pct` = rendement ÷ moyenne d'entraînement du produit − 1, en points de %, écrêtée à ±100. « Distribution » montre la cible colorée par type de culture (pluviale / irriguée) |
| 2 · Répartition | entraînement 2010/11-2017/18 (800 lignes), validation 2018/19-2019/20 (200), test 2020/21-2021/22 (200) |
| 3 · Algorithmes | Gradient Boosting, régression linéaire L1 (Lasso) et L2 (Ridge) à la place de la logistique, forêt aléatoire, Extra Trees (ExtraTreesRegressor), XGBoost ; modèles écrits dans `orange_M3/modeles/` |
| 4 · Évaluation | « Graphe des scores » montre la **MAE** (métrique principale, en points de %) ; RMSE, R² et la MAE de la moyenne historique au choix. Pas de matrice de confusion, ROC ni calibration (régression) |
| 5 · Explication | SHAP et importance par permutation pour la régression linéaire L1 et la forêt aléatoire, sur la validation |

Résultats (`make orange-m3`, MAE en points de %, plus bas = mieux) ; la moyenne historique (écart prévu 0) fait 23,2 en validation et 28,7 en test :

| Algorithme | Validation | Test |
|---|---|---|
| **Régression linéaire L1 (Lasso)** (retenu) | 22,6 | 27,5 |
| Régression linéaire L2 (Ridge) | 22,7 | 27,9 |
| Extra Trees | 22,7 | 27,5 |
| Gradient Boosting | 22,7 | 28,4 |
| Forêt aléatoire | 24,6 | 29,0 |
| XGBoost | 26,1 | 32,9 |

Seulement 8 saisons pour apprendre : les modèles simples (linéaires) font aussi bien que les arbres, et le gain sur la
moyenne historique reste faible. Les données sont nationales : le climat du Souss-Massa n'explique qu'une partie de
la saison du pays.

## M4 (`orange_M4/m4_tous_algorithmes.ows`)

Régression, comme M3. Ce qui change :

| Étape | Pour M4 |
|---|---|
| 1 · Données | 79 885 lignes : une ligne = barrage (5 barrages du Tensift) × jour J ; 14 facteurs connus le jour J (réserve et taux du jour, variations des 1 / 3 / 7 derniers jours, mois, pluie, ET0, température NASA POWER au barrage) ; cible `variation_future_7j` = réserve(J+7) − réserve(J), en Mm³. Méta `source` : `simule` ou `reel`. « Distribution » montre la cible colorée par groupe (grands ≥ 40 Mm³ / petits) |
| 2 · Répartition | entraînement = réservoir **simulé** 1981-2024 + août 2026 réel (79 650 lignes), validation = septembre 2026 réel (115), test = octobre 2026 réel (120). data.gov.ma ne publie que ces 3 mois réels |
| 3 · Algorithmes | les 6 de M3 ; modèles écrits dans `orange_M4/modeles/` |
| 4 · Évaluation | « Graphe des scores » montre la **MAE** (Mm³) ; RMSE, R² et la MAE de « réserve inchangée » (variation prévue 0) au choix |
| 5 · Explication | SHAP et importance par permutation pour la régression linéaire L1 et la forêt aléatoire, sur la validation |

Résultats (`make orange-m4`, MAE en Mm³, plus bas = mieux) ; « réserve inchangée » fait 0,819 en validation et 0,625
en test :

| Algorithme | Validation | Test |
|---|---|---|
| **Gradient Boosting** (retenu) | 0,721 | 0,443 |
| Extra Trees | 0,726 | 0,562 |
| Régression linéaire L2 (Ridge) | 0,744 | 0,526 |
| Forêt aléatoire | 0,746 | 0,607 |
| XGBoost | 0,839 | 0,978 |
| Régression linéaire L1 (Lasso) | 0,856 | 0,653 |

Appris sur un réservoir simulé, le Gradient Boosting bat « réserve inchangée » sur les mois réels : il a appris la
vidange de saison sèche. Les lâchers de gestion (fin septembre : −8 Mm³ à Yacoub El Mansour, +4,5 à Lalla
Takerkoust en aval) restent imprévisibles.

# Exploration avec Orange (phase 1, étape 8)

**Ouvrir `orange_M1/exploration_saisons.ows` dans Orange (Fichier → Ouvrir). C'est tout : les données se chargent seules.**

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
