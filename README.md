# Fellah360 · HydroTwin

Jumeau numérique de l'eau pour le Souss-Massa et le Tensift (Maroc), en version **Big Data** : les données ouvertes
de data.gov.ma passent par Kafka et Spark Structured Streaming, sont nettoyées en Spark SQL dans un data lake Delta
(MinIO), puis deux modèles **Spark MLlib** prévoient :

- **M2** : le débit de l'oued de demain (J+1) et le risque de crue, à Aït Melloul (oued Souss) et à Talaint (oued Massa) ;
- **M4** : la réserve de cinq barrages du Tensift dans 7 jours (J+7).

Les prévisions sont servies par une API dont le backend est Spark, et affichées dans un site web, une application
mobile (Android) et un assistant IA. Les alertes partent par e-mail (Resend) et en notification push (Firebase).

## Pipeline

```
data.gov.ma + NASA POWER ─► bronze (MinIO, DVC) ─► Kafka ─► Spark Structured Streaming ─► silver (Delta)
                                                                      │
                                         Spark SQL ─► gold (Delta) ◄──┘
                                              │
                    Spark MLlib (M2, M4) + MLflow ─► API (backend Spark) ─► web · mobile · assistant
                                              │
                                     alertes ─► Node-RED ─► e-mail (Resend) · push (Firebase)
Prefect orchestre : collecte, producteur Kafka, jobs Spark SQL, réentraînement, maintenance Delta.
```

| Outil | Rôle |
|---|---|
| Kafka (KRaft) | Transport du flux : topics `debits`, `barrages`, `alertes` |
| Spark 4.2 (PySpark) | Structured Streaming, Spark SQL, MLlib |
| Delta Lake 4 | Tables silver et gold (ACID, historique, MERGE, time travel) |
| MinIO | Data lake S3 : `bronze`, `silver`, `gold`, `checkpoints`, plus `dvc` et `mlflow-artifacts` |
| MLflow | Suivi des entraînements et registre des modèles MLlib (`mlflow.spark`) |
| Prefect | Orchestration |
| DVC | Versions des fichiers bruts |
| Node-RED · Resend · Firebase | Alertes |
| FastAPI · Next.js · Flutter | API, site web, application mobile |
| Docker · Kubernetes (kind) | Services locaux, déploiement |
| Databricks (bonus) | Le même code tourne sur un Volume Unity Catalog (`src/spark/session.py`) |

## Avancement

| Étape | Contenu | État |
|---|---|---|
| 0 | Socle : Kafka, buckets du data lake, PySpark avec Kafka, S3 et Delta | ✅ `make socle-verifier` |
| 1 | Retrait de M1, M3, FLAML, H2O et ntfy | ✅ |
| 2 | Collecte vers bronze : 7 jeux data.gov.ma (liens dans `bronze/sources.csv`) + NASA POWER jusqu'au 11/12/2026, versionnés par DVC | ✅ `make ingest` |
| 3 | Base historique vers silver (Delta) : tables fusionnées `lieux`, `meteo`, `debits`, `barrages` | ✅ `make silver` |
| 4 | Producteur : rejoue silver jour par jour dans les topics Kafka `debits` et `barrages` | ✅ `make produire` |
| 5 | Spark Structured Streaming : Kafka → `bronze/kafka` → silver (MERGE, watermark, fenêtres de 7 jours) | ✅ `make streaming` |
| 6 | Spark SQL vers gold (Delta) : `features_m2`, `features_m4` (fonctions de fenêtre), agrégats décisionnels | ✅ `make gold` |
| 7 | Spark MLlib (GBT, Random Forest) + MLflow : M2 débit et crue, M4 barrages, validation croisée, registre `@champion` | ✅ `make entrainer` |
| 8 | Prévision en direct : chaque jour reçu par le flux → M2 / M4 `@champion` → `gold/predictions`, règles de risque → `gold/alertes` + topic Kafka `alertes` | ✅ `make streaming` |
| 9 | Backend Spark : FastAPI + SparkSession qui lit gold (Spark SQL) et sert les modèles `@champion` (JWT conservé, assistant LLM branché sur M2 / M4) | ✅ `make api` · `make docker-api` |
| 10 | Interface web Next.js : flux en direct, eau (M2 crues, M4 barrages), modèles et métriques MLflow, alertes | ✅ `make web` |
| 11 | Mobile Flutter : onglet Flux, nouvelles alertes, Firebase Cloud Messaging (sujet `alertes`, un appui ouvre l'onglet Alertes) | ✅ APK construit · réception sur téléphone à vérifier (`make mobile`) |
| 12 | Alertes Node-RED : topic Kafka `alertes`, webhooks Prefect, e-mails colorés (Resend ou Mailpit), push Firebase | ✅ |
| 13 | Prefect : collecte, producteur, gold, surveillance du streaming, réentraînement avec promotion si meilleur, maintenance Delta (OPTIMIZE, VACUUM), incidents vers Node-RED | ✅ `make flows` |
| 14 | Kubernetes (kind) : Kafka, job Spark Structured Streaming, API Spark ×2, MLflow, web, Prefect | ✅ `./start.sh --k8s` |
| 15 | Notebook livrable : collecte, streaming Kafka, Spark SQL, Delta (historique, MERGE, voyage dans le temps), MLlib, décision | ✅ `make notebook` |
| 16 | Databricks (bonus) : bronze dans un Volume, flux de fichiers, MLflow géré | ✅ `make databricks` |
| 17 | Finalisation : README, tests, lancement de zéro | en cours |

L'API (http://localhost:8000/docs) démarre une SparkSession et charge les trois modèles `@champion` une seule
fois (≈ 20 s en local, ≈ 1 min 30 dans Docker au premier lancement : téléchargement des connecteurs). Points
d'accès : `/predict/debit` et `/predict/barrages` (facteurs gold + modèle MLlib, à la demande, pour tout jour de la
période), `/alertes`, `/flux`, `/previsions` (gold/predictions écrit par le flux), `/agregats/{table}` (gold),
`/modeles` (version, porte de qualité, métriques MLflow), `/stations`, `/assistant`. Image Docker : Java 21 +
PySpark (`Dockerfile`).

## Couche silver (Delta Lake)

`make silver` (Spark, ≈ 1 min) lit le bronze et écrit quatre tables Delta dans `s3a://silver/`. Les sources sont
**fusionnées** : une grandeur = une seule colonne, avec le même nom dans toutes les tables ; d'où vient la valeur est
dit par une colonne à part (`source`, `origine_pluie`, `qualite`, `meteo_reconstituee`), jamais par une deuxième colonne.

| Table | Clé | Colonnes |
|---|---|---|
| `lieux` | `lieu` | nom, type, bassin, latitude, longitude, altitude_m, capacite_mm3 |
| `meteo` | `lieu`, `date` | pluie_mm, origine_pluie, temperature_c, temperature_max_c, temperature_min_c, humidite_pct, vent_ms, rayonnement_mj_m2, et0_mm, meteo_reconstituee, source |
| `debits` | `lieu`, `date`, `source` | debit_m3s, crue, qualite |
| `barrages` | `lieu`, `date`, `source` | reserve_mm3, taux_remplissage_pct |

| Règle | Détail |
|---|---|
| Période | 01/09/1970 → 11/12/2026 ; rien n'est inventé au-delà d'aujourd'hui |
| Pluie (`pluie_mm`) | mesure au sol (`sol`) ; sinon NASA recalée sur l'échelle du pluviomètre du barrage Y.B. Tachfine, un facteur par mois (`nasa_recalee`) ; pour les barrages avant 1981, pluie de Y.B. Tachfine transposée par le rapport des normales NASA (`ybt_transposee`) |
| Température, humidité, vent | NASA POWER ; avant 1981 et pour les jours que la NASA n'a pas encore publiés, normales 1981-2010 du même jour (`meteo_reconstituee`) |
| ET0 | FAO-56 Penman-Monteith (Hargreaves quand le rayonnement manque), une tâche Spark par lieu |
| Débits | réels de 1970 (Aït Melloul) ou 1993 (Talaint) au 31/08/2024 ; ensuite simulés par un modèle pluie → débit appris sur le réel (`source = simule`) ; M2 n'apprend que sur le réel |
| Barrages | réels du 01/08 au 30/11/2026 (605 lignes) ; simulés de 1970 à aujourd'hui par un bilan d'eau, un barrage par tâche Spark, calé sur les mois réels |

Contrôles : `reports/silver/resume.json` (volumes, facteurs de recalage, validation du modèle de débit, calage)
et `reports/figures/m4_simule_vs_reel_2026.png`. Limite connue : Yacoub El Mansour et Lalla Takerkoust sont en
cascade sur l'oued N'Fis (les lâchers de l'un remplissent l'autre), ce que le bilan barrage par barrage ne
représente pas.

## Couche gold (Spark SQL)

`make gold` (≈ 30 s) calcule en **Spark SQL** les tables prêtes pour les modèles et la décision (`s3a://gold/`,
Delta). Les décalages et cumuls sont des **fonctions de fenêtre** sur des jours, pas sur des lignes
(`RANGE BETWEEN k PRECEDING AND k PRECEDING` ordonné par `unix_date(date)`) : un jour manquant donne NULL, jamais la
valeur d'un autre jour.

| Table | Une ligne par | Contenu |
|---|---|---|
| `features_m2` | station, jour J | débits de J, J-1, J-2, montée sur 1 et 3 jours, max 7 / 30 j, moyenne 7 / 30 j, rapport débit / moyenne 30 j, **jours de crue des 30 derniers jours** ; pluies Y.B. Tachfine, Agadir et station sur 1 à 90 jours, pluie max sur 7 j (intensité) ; cumul de la saison ; bilan pluie − ET0 ; température ; jour de l'année (sinus, cosinus) ; cibles débit et crue de J+1 |
| `features_m4` | barrage, jour J, source | réserve, taux, variations sur 1, 3, 7, 14, 30 jours, pluie 7 / 30 / 90 j, ET0 7 j, bilan 30 j, jour de l'année (sinus, cosinus), groupe (grand / petit) ; cible réserve de J+7. Réel et simulé forment deux séries séparées |
| `agregats/crues_annuelles` | station, saison | jours de crue, débit max (et son rang), débit moyen, volume écoulé, pluie de la saison |
| `agregats/debits_mensuels` | station, mois | débit moyen et max, jours de crue, écart à la normale du mois |
| `agregats/barrages_saisons` | barrage, saison climatique, source | remplissage moyen, min, max, réserve en fin de saison, écart à la normale |

Contrôle : `reports/gold/resume.json` (volumes, version Delta de chaque table, 525 paires réelles J → J+7 pour M4).

## Modèles Spark MLlib (MLflow)

`make entrainer` (≈ 15 min sur 12 cœurs) entraîne trois pipelines MLlib (`StringIndexer` → `VectorAssembler` →
modèle). Pour chaque cible, **deux algorithmes** (GBT et Random Forest) sont réglés par **validation croisée**
(`CrossValidator`, plis = saisons ou années entières, `parallelism` = 4) ; le meilleur sur la **validation** est
retenu (le test ne sert qu'à l'évaluation finale). Tout est journalisé dans MLflow (expérience `fellah360-bigdata`) :
paramètres, métriques, comparaison des algorithmes, importance des facteurs, intervalles de confiance, **version
Delta** des tables gold lues, modèle (`mlflow.spark`). Spark MLlib ne calcule que sur CPU (pas de backend GPU Metal
sur Mac) : l'entraînement utilise tous les cœurs.

| Modèle (registre) | Algorithme retenu · cible | Données | Test | Persistance | Compétence |
|---|---|---|---|---|---|
| `m2_debit_spark` | Random Forest (GBT : 44 m³/s de RMSE en validation, écarté) · correction de la persistance en log | réel, train 1981-2015, validation 2016-2019, test 2020-2023 | RMSE 9,72 m³/s · MAE 0,38 · R² 0,58 | RMSE 11,31 · MAE 0,47 · R² 0,43 | +14 % (RMSE), +18 % (MAE) |
| `m2_crue_spark` | Random Forest pondéré (AUC-PR validation 0,62 contre 0,49 pour GBT) · crue de J+1, seuil 0,4 choisi pour le F2 sur la validation | idem | rappel 57 % · précision 21 % · F2 0,43 · AUC-PR 0,61 (256 × le hasard) | rappel 57 % · précision 57 % · F2 0,57 | — |
| `m4_barrages_spark` | Random Forest · variation à 7 j / capacité | train simulé, choix et calage sur le réel d'août 2026, évaluation réelle sept.-nov. 2026 (395 paires) | MAE 0,88 Mm³ · RMSE 1,85 | MAE 0,93 · RMSE 1,87 | +6 % (MAE) |

Compétence = 1 − erreur du modèle / erreur de la persistance (« demain comme aujourd'hui »), la référence la plus
dure à battre en hydrologie au pas journalier.

**Analyses ajoutées** (`reports/mllib/metriques.json`) :

| Analyse | Ce qu'elle montre |
|---|---|
| Bootstrap par blocs (1 000 tirages, blocs station × mois ou barrage × semaine) | écart modèle − persistance avec un intervalle à 95 % : débit RMSE −1,59 [−2,76 ; +0,14], M4 MAE −0,056 [−0,150 ; +0,039]. Le modèle est meilleur dans 73 % (débit) et 87 % (M4) des tirages, mais l'intervalle touche encore 0 : **le gain est probable, pas démontré** sur 4 saisons sèches et 3 mois réels |
| Ablation (même modèle sans les facteurs météo) | la météo apporte au débit : RMSE 10,09 sans elle contre 9,72 ; à la crue : AUC-PR 0,54 contre 0,61 ; à M4 : MAE 0,92 contre 0,88 |
| Régime d'écoulement seul (24 jours du test où l'oued coule) | RMSE 107 m³/s contre 125 pour la persistance : c'est là que se joue la prévision, l'oued étant à sec 99 % du temps |
| Crue déduite du débit prévu (≥ 10 m³/s) | meilleure sur le test (F1 0,62), moins bonne sur la validation (F2 0,53 contre 0,69 pour le classifieur) : le protocole garde le classifieur, l'écart sur le test (7 jours de crue) relève du hasard d'échantillon |
| Amortissement de M4 (réserve J + a × variation prévue, a calé sur août réel) | a = 1 : la variation prévue n'a pas besoin d'être réduite, le transfert simulé → réel tient |
| Importances | crue : débit du jour, rapport au débit moyen sur 30 j, débits max récents, **jours de crue des 30 derniers jours** ; M4 : variations récentes de la réserve, puis pluie 7 j et saison |

Un modèle n'est promu `@champion` que s'il passe sa **porte de qualité** (meilleur que la persistance :
RMSE et MAE en m³/s pour le débit ; rappel ≥ persistance et AUC-PR ≥ 2 × taux de crue pour la crue ; MAE réelle
pour M4). Ce qu'il faut savoir en lisant ces chiffres :
- la période de test 2020-2023 est sèche (7 jours de crue seulement) : les scores de crue sont très incertains, et
  aucun des 3 *débuts* de crue n'est anticipé. Sans prévision météo (aucune n'est inventée), une crue causée par la
  pluie du lendemain est imprévisible ; le modèle reconnaît les crues qui durent, pas celles qui commencent ;
- le seuil de crue favorise le rappel (F2) : plus de fausses alertes (15 sur 4 ans) pour ne pas rater une crue ;
- M4 apprend sur un réservoir simulé ; il bat la persistance sur 3 barrages sur 5 (pas sur Moulay Abderrahmane
  ni Sidi M. Ben Slimane) ; sa fourchette 80 % couvre 68 % des cas réels ;
- les variations de réserve sur 14 et 30 jours sont dans gold mais pas dans M4 : le réel ne commence qu'en août
  2026, il n'y aurait aucune ligne de calage ;
- la porte du débit était d'abord calculée en échelle log ; elle a été changée pour l'échelle m³/s, car sur les
  jours à sec la persistance y est exacte et masque les crues.

Détail : `reports/mllib/metriques.json` et l'interface MLflow (http://localhost:5000).

## Flux temps réel (Kafka → Spark Structured Streaming)

Les mesures « arrivent » en direct grâce au rejeu de silver (flux simulé) :

```
silver/debits, silver/barrages ──make produire──▶ Kafka (debits, barrages)
   ──make streaming──▶ bronze/kafka (messages bruts, Delta)
   ──▶ silver/debits_flux, silver/barrages_flux (MERGE sur lieu + date)
   ──▶ silver/agregats_debits_7j, silver/agregats_barrages_7j (fenêtres glissantes de 7 jours)
   ──▶ M2 / M4 @champion (MLflow) ──▶ gold/predictions (MERGE sur modèle + lieu + date + source)
   ──▶ règles de risque ──▶ gold/alertes + topic Kafka « alertes » (alertes nouvelles seulement)
```

| Point | Détail |
|---|---|
| Producteur | `make produire` (réglages `flux.producteur` de `params.yaml`) ou `make produire ARGS="--debut 2026-10-01 --fin 2026-10-31 --vitesse 5"` ; un message JSON par lieu et par jour, clé = lieu ; pour les barrages, la mesure réelle quand elle existe |
| Streaming | `make streaming` en continu (micro-lot toutes les 5 s), ou `make streaming-une-fois` pour traiter ce qui attend puis s'arrêter |
| Doublons | écartés dans la limite du watermark (14 jours sur la date de mesure), puis MERGE idempotent sur (lieu, date) |
| Agrégats | débit moyen, débit max, jours de crue par station ; réserve au début et à la fin, variation par barrage |
| Reprise | checkpoints dans `s3a://checkpoints/<requête>` ; après un arrêt (même brutal), le flux repart au message suivant |
| Contrôle | `make streaming-bilan` : messages Kafka = lignes bronze, lignes silver = couples (lieu, date) distincts, aucun doublon |
| Prévisions | après le MERGE silver de chaque micro-lot : facteurs gold recalculés en Spark SQL (historique + flux + lot, même SQL que `make gold`), modèles `@champion` chargés une fois depuis MLflow, débit et crue de J+1 (M2), réserve de J+7 (M4), fourchette 10 %–90 % |
| Alertes | crue : probabilité ≥ 70 % → critique, ≥ 40 % (ou crue prévue) → vigilance ; barrage : remplissage prévu < 20 % → critique, < 30 % → vigilance, perte ≥ 5 points en 7 jours → vigilance (`params.yaml`, section `alertes`). Une alerte a un identifiant (type, lieu, date) : rejouer un lot ne la renvoie pas dans Kafka |

Les tables `*_flux` sont séparées de la base historique (`debits`, `barrages`), qui n'est jamais modifiée par le flux.
Pour tout rejouer depuis le début : `python -m src.spark.streaming --repartir` (efface bronze/kafka, les tables du
flux, gold/predictions, gold/alertes et les checkpoints, pas la base historique). `--sans-previsions` : flux sans M2 / M4.
Rejeu complet du 01/08 au 11/12/2026 : 266 prévisions M2, 650 prévisions M4 (les 7 premiers jours réels n'ont pas
encore leur variation sur 7 jours), 1 alerte de vigilance crue (Aït Melloul, 13/11/2026).

## Notebook livrable

[`notebooks/hydrotwin.ipynb`](notebooks/hydrotwin.ipynb) rejoue toute la chaîne, de bout en bout, avec le code du projet :

| Section | Contenu |
|---|---|
| 1. Contexte | problème, données data.gov.ma, architecture médaillon |
| 2. Collecte | inventaire du bronze, silver fusionné (Spark SQL sur les tables Delta) |
| 3. Streaming | 22 jours rejoués dans des topics Kafka réservés au notebook (`notebook_debits`, `notebook_barrages`), dont 3 jours envoyés deux fois ; Structured Streaming : watermark, doublons écartés, MERGE Delta, fenêtres glissantes de 7 jours |
| 4. Spark SQL | gold (facteurs M2 / M4, agrégats), requêtes décisionnelles ; Delta : `DESCRIBE HISTORY`, `MERGE`, `VERSION AS OF` |
| 5. MLlib | version compacte de M2 (débit, crue) et de M4 entraînée en direct (Random Forest, validation croisée), suivie dans MLflow (expérience `fellah360-notebook`, sans toucher aux champions) |
| 6. Résultats et décision | champions face à la persistance, crue la plus forte du test, prévisions des jours reçus par le flux, alertes |
| 7. Limites | ce que les résultats prouvent, et ce qu'ils ne prouvent pas |

`make notebook` l'exécute en entier (« Exécuter tout » ; `NB_RECONSTRUIRE=1` recalcule aussi silver et gold).
Prérequis : `./start.sh` (ou `make services`), puis `make silver gold entrainer` faits une fois. Sur Databricks, la
cellule de configuration bascule seule : bronze lu dans un Volume Unity Catalog, flux simulé par des fichiers JSON au
lieu de Kafka, MLflow de Databricks.

## Databricks (bonus)

Le **même notebook** tourne sur Databricks Free Edition (calcul serverless), sans être réécrit : sa cellule de
configuration détecte la plateforme et ne change que ce qui doit l'être.

| | Local (`make notebook`) | Databricks (`make databricks`) |
|---|---|---|
| Données | MinIO (`s3a://bronze`, `silver`, `gold`) | Volume Unity Catalog `/Volumes/workspace/hydrotwin/donnees` |
| Flux temps réel | Kafka | dossier de fichiers JSON lu par Structured Streaming |
| MLflow | serveur local (expérience `fellah360-notebook`) | MLflow de Databricks (expérience `mlflow-hydrotwin`, à côté du notebook) |
| Cache Spark | `.cache()` | aucun (interdit en serverless) : `cacher()` de `src/spark/session.py` |

`make databricks` (= `python -m src.cloud.databricks`, [src/cloud/databricks.py](src/cloud/databricks.py)) :

1. crée le schéma `hydrotwin` et le Volume `donnees` (catalogue `workspace` de Free Edition, faute de pouvoir en créer un) ;
2. y dépose le bronze de `data/raw` (fichiers déjà présents et de même taille sautés) ;
3. importe `src/`, `params.yaml` et le notebook dans `/Users/<vous>/fellah360` ;
4. lance le notebook une fois (job serverless), suit son exécution et exporte le résultat, adresse e-mail masquée, dans
   [reports/databricks/hydrotwin_databricks.html](reports/databricks/hydrotwin_databricks.html).

Options : `ARGS=--sans-donnees` (bronze déjà déposé), `ARGS=--sans-lancer` (préparer sans exécuter), `--sans-code`.
Prérequis : `DATABRICKS_HOST` et `DATABRICKS_TOKEN` dans `.env` (jeton personnel : Settings → Developer → Access
tokens, portée **`all-apis`**). Sans ces deux variables, rien n'est envoyé : tout le reste du projet fonctionne sans
Databricks.

Contraintes du calcul serverless, prises en compte dans le notebook : environnement serverless **4** (métadonnées du
notebook, nécessaire à MLlib), `openpyxl` installé par `%pip`, `SPARKML_TEMP_DFS_PATH` dans le Volume, adresses du
suivi et du registre MLflow fixées, chemin du `MERGE` calculé hors de `foreachBatch`. Résultat (12/12/2026) :
exécution complète en 7 min 38 s, mêmes métriques qu'en local (M2 débit RMSE 10.38 contre 11.31 pour la persistance).

## Prérequis

| Outil | Version | Pourquoi |
|---|---|---|
| Python | 3.11 | Spark (PySpark), API, flows |
| Java | 17 | Spark |
| Docker Desktop | récent | Kafka, MinIO, PostgreSQL, MLflow, Node-RED, Mailpit |
| Node.js | 20 ou plus | Site web |
| Flutter | stable | Application mobile |
| kubectl + kind | récent | Kubernetes local |

## Installation

```bash
cp .env.example .env          # puis remplir les mots de passe et les clés
make setup                    # .venv + versions figées (requirements.txt)
make services                 # PostgreSQL, MinIO (+ buckets), MLflow, Kafka (+ topics)
make socle-verifier           # Spark ↔ Kafka, flux Kafka → Delta, Delta dans MinIO
make test                     # doit afficher "passed"
```

Identifiants MinIO de DVC (une fois, hors Git) :

```bash
.venv/bin/dvc remote modify --local stockage access_key_id <MINIO_ROOT_USER>
.venv/bin/dvc remote modify --local stockage secret_access_key <MINIO_ROOT_PASSWORD>
```

## Services locaux

| Service | Adresse | Rôle |
|---|---|---|
| Kafka | `localhost:9094` (hôte) · `kafka:9092` (Docker) | Flux des mesures |
| Console MinIO | http://localhost:9001 | Data lake et stockage DVC / MLflow |
| MLflow | http://localhost:5000 | Entraînements et registre des modèles |
| API | http://localhost:8000/docs | FastAPI (`make api` ou `make docker-api`) |
| Node-RED · Mailpit | http://localhost:1880 · http://localhost:8025 | Alertes · e-mails de test (`make alertes`) |
| Prefect | http://localhost:4200 | Orchestration (`make prefect-serveur`, puis `make flows`) |

### Alertes (Node-RED)

Node-RED (onglet « 1 · Réception et diffusion ») a deux entrées :

- le **topic Kafka `alertes`**, écrit par Spark Structured Streaming (groupe de consommateurs `nodered-alertes`) ;
- les **webhooks Prefect** : `POST http://localhost:1880/evenement` (format dans `src/flows/commun.py`).

Chaque événement reçoit un gabarit HTML coloré : **critique** (rouge), **vigilance** (orange), **incident** (violet),
**modèle promu** (vert) ou **information** (bleu). Les e-mails partent par **Resend** quand `EMAIL_MODE=resend`
(vers `EMAIL_DESTINATAIRE`), sinon dans **Mailpit** (tests, par défaut), au plus un par seconde. Les alertes critiques
et de vigilance, ainsi que les promotions de modèle, partent aussi en **push Firebase** (FCM v1) sur le sujet `alertes`,
auquel l'application mobile est abonnée. La clé du compte de service (`secrets/firebase-service-account.json`) est
montée en lecture seule et n'est jamais versionnée.

### Tout lancer, tout arrêter

| Commande | Effet |
|---|---|
| `./start.sh` | Mode local (Docker Compose) : socle, API Spark, Node-RED, serveur Prefect et flows planifiés, Spark Structured Streaming en continu, web (3000) ; application mobile sur le téléphone branché en USB |
| `./start.sh --k8s` | La plateforme dans le cluster kind (ports 18000, 13000, 15000, 4200, Kafka 19094) ; PostgreSQL, MinIO, Node-RED et Mailpit restent dans Docker Compose |
| `./stop.sh` | Arrête tout (mobile, web, flows, serveur Prefect, streaming et calculs Spark, Docker Compose), supprime les conteneurs, le cluster kind et les images du projet, et vérifie que les ports sont libres. Données (volumes) et application installée sont gardées ; le prochain `./start.sh` retélécharge et reconstruit les images |
| `./stop.sh --rapide` · `--purge` | Arrête sans rien supprimer (cluster en pause, images gardées) · supprime en plus les volumes (irréversible) |

Options de `start.sh` : `--sans-web`, `--sans-mobile`, `--sans-streaming`. Journaux : `.run/*.log`.
L'application mobile n'est reconstruite et réinstallée que si quelque chose a changé (code et ressources de
`mobile/`, `pubspec`, mots de passe de test) : sinon elle est seulement relancée. `adb reverse` redirige le
`localhost:8000` du téléphone vers l'API du mode choisi.

## Automatisation (Prefect)

`make flows` (lancé par `start.sh`) sert six flows avec leur planning (heure du Maroc) ; les exécutions sont visibles
dans l'interface Prefect (http://localhost:4200). Tout échec devient un événement `echec_flow` envoyé à Node-RED.

| Flow | Planning | Rôle |
|---|---|---|
| `ingest_flow` | chaque jour 06:00 (complet le dimanche 05:00) | data.gov.ma (+ NASA POWER) → DVC → bronze → silver ; événement `nouvelles_donnees` |
| `producteur_flow` | chaque jour 06:20 | rejoue le dernier jour de silver dans Kafka |
| `gold_flow` | chaque jour 06:40 | silver → gold (Spark SQL) |
| `surveillance_flow` | toutes les 10 min | retard du streaming : offsets de fin Kafka contre offsets du checkpoint (MinIO), âge du dernier micro-lot ; `flux_arrete` (alerte) à l'arrêt, « rétabli » au retour ; rattrapage `--une-fois` en option |
| `maintenance_flow` | dimanche 02:00 | OPTIMIZE + VACUUM (rétention 7 jours) des 16 tables Delta ; réessai en cas de conflit avec le streaming |
| `reentrainement_flow` | dimanche 03:00 | gold → MLlib ; promotion `@champion` seulement si porte de qualité passée **et** meilleur que le champion en place (même test) ; événements `promotion` / `promotion_refusee` |

Un nouveau champion est pris **sans redémarrage** : l'API et le streaming vérifient l'alias `@champion` toutes les
5 minutes (`MODELES_VERIF_S`) et rechargent les modèles s'il a changé.

## Kubernetes (kind)

`./start.sh --k8s` (ou `make k8s-cluster k8s-images k8s-secret k8s-deployer`) déploie dans le cluster local
`fellah360` (`k8s/manifestes/`) :

| Manifeste | Contenu |
|---|---|
| `00-base.yaml` | espace de noms, configuration commune (adresses Kafka, MLflow, MinIO) ; secrets copiés de `.env` par `k8s/creer-secret.sh` |
| `10-kafka.yaml` | Kafka KRaft (volume persistant), trois portes : `kafka:9092` (pods), `localhost:19094` (Mac), `host.docker.internal:19095` (Node-RED) ; job de création des topics |
| `20-mlflow.yaml` | serveur MLflow (même registre : PostgreSQL et MinIO de Docker Compose) |
| `40-api.yaml` | API backend Spark, 2 copies, mise à jour sans coupure, sondes de santé |
| `45-streaming.yaml` | job Spark Structured Streaming (1 copie, checkpoints `s3a://checkpoints/k8s/…`, redémarré s'il s'arrête) |
| `50-web.yaml` · `60-prefect.yaml` | plateforme web · serveur Prefect (base sur volume persistant) |

Le scoreur H2O du projet d'origine est retiré. Le lac de données (MinIO) et la base du registre (PostgreSQL)
restent dans Docker Compose, partagés par les deux modes ; un seul streaming à la fois (local ou cluster).

`make help` liste toutes les commandes.

## Structure

```
src/spark/   session Spark (Kafka, S3, Delta), modules du pipeline    src/ingest/  collecte data.gov.ma, NASA POWER
src/parse/   lecture des grilles « jour × mois »                       src/flows/   Prefect
src/stream/  producteur Kafka (rejeu de silver)
api/         FastAPI       web/  Next.js       mobile/  Flutter       nodered/  alertes      k8s/  Kubernetes
docker/      images et scripts d'initialisation (MinIO, Kafka)          tests/   pytest
```

## Règles de lecture des grilles « jour × mois » (data.gov.ma)

| Dans le fichier | Valeur retenue | Qualité |
|---|---|---|
| Nombre | le nombre | `mesure` |
| `T`, `t`, `TR` (traces), `G` (gouttes) | 0,0 mm | `trace` |
| `M`, `?`, `#####`, autre texte, case vide | vide | `manquante` |
| Date impossible (30 février, 31 avril…) | ligne supprimée | |
| Même jour dans deux fichiers | on garde la mesure | |

## Assistant IA (web et mobile)

Le LLM ne calcule aucun chiffre : il comprend la question, appelle M2 ou M4 par l'API (même validation que
`/predict/*`), puis explique le résultat simplement. Les questions guidées (crue demain, réserve d'un barrage à J+7,
alertes) demandent ce qui manque en boutons : station, barrage, date. Sans LLM (clé absente, quota épuisé), le
texte est écrit par le code (« Résumé automatique »).

| Réglage (`.env`) | Rôle |
|---|---|
| `API_KEY_OPENROUTER` | Clé OpenRouter (jamais commitée) |
| `ASSISTANT_MODELES` | Modèles essayés dans l'ordre : `google/gemma-4-31b-it:free`, `google/gemma-4-26b-a4b-it:free`, `nvidia/nemotron-3-ultra-550b-a55b:free` |
| `ASSISTANT_DELAI_S` | Temps maximal par modèle (45 s par défaut) |

## Règles

- Jamais de données dans Git : elles passent par DVC et le data lake.
- Jamais de secret dans Git : `.env`, `.dvc/config.local` et `secrets/` restent locaux.

## Données et licence

Données : [data.gov.ma](https://data.gov.ma), licence ODbL (réutilisation libre avec citation de la source).
Complément : NASA POWER (température, ET0), interrogé uniquement sur des zones du Maroc.
