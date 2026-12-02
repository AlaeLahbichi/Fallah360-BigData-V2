# Fellah360 · HydroTwin

Jumeau numérique de l'eau et aide à la décision agricole pour le bassin Souss-Massa (Maroc).
Projet MLOps : données data.gov.ma → modèles AutoML suivis dans MLflow → API → web et mobile.

Documents : [cahier des charges](docs/Cahier_des_charges_Fellah360_HydroTwin_v3.pdf) ·
[feuille de route](docs/Feuille_de_route_Fellah360_HydroTwin.pdf)

## Prérequis

| Outil | Version | Pourquoi |
|---|---|---|
| Python | 3.11 | Tout le code ML et l'API |
| Java | 17 | Obligatoire pour H2O AutoML |
| Docker Desktop | récent | PostgreSQL, MinIO, MLflow |
| Git | récent | Code |
| kubectl + kind | récent | Kubernetes local (phase 8) |
| Node.js | 20 ou plus | Plateforme web (phase 7) |
| Flutter | stable | Application mobile (phase 7) |
| Orange Data Mining | récent | Exploration sans code (phase 1) |
| Node-RED | récent | Alertes (phase 8) |

DVC et pip-tools s'installent dans l'environnement virtuel avec le reste.

## Installation en 5 commandes

```bash
git clone <url-du-depot> && cd Projet_MLOPS
cp .env.example .env          # puis changer les deux mots de passe
make setup                    # .venv + versions figées (requirements.txt)
make services                 # PostgreSQL + MinIO + MLflow
make test                     # doit afficher "passed"
```

Ensuite, pour récupérer les données versionnées : `.venv/bin/dvc pull` (phase 1).
Les identifiants MinIO de DVC se règlent une fois, sans passer par Git :

```bash
.venv/bin/dvc remote modify --local stockage access_key_id <MINIO_ROOT_USER>
.venv/bin/dvc remote modify --local stockage secret_access_key <MINIO_ROOT_PASSWORD>
```

## Services locaux

| Service | Adresse | Rôle |
|---|---|---|
| MLflow | http://localhost:5000 | Suivi des expériences et registre des modèles |
| Console MinIO | http://localhost:9001 | Stockage des données DVC (`dvc`) et des artefacts MLflow (`mlflow-artifacts`) |
| PostgreSQL | interne à Docker | Base de MLflow (pas de port exposé) |

Les images officielles MinIO ne sont plus publiées librement : le projet utilise `pgsty/minio`,
une version communautaire maintenue du même serveur, compatible S3.

## Commandes utiles

`make help` liste tout : `setup`, `lock` (refiger après une modification de `requirements.in`),
`services`, `services-down`, `data`, `test`, `lint`.

## Structure

```
data/        raw/ interim/ processed/   (suivi par DVC, jamais par Git)
src/         ingest/ parse/ features/ train/ evaluate/ monitor/
api/         FastAPI          web/      Next.js          mobile/  Flutter
flows/       Prefect          nodered/  Node-RED         k8s/     Kubernetes
orange/      workflows Orange tests/    pytest           reports/ figures et fiches modèles
docker/      images et scripts des services
```

## Règles

- Jamais de données dans Git : elles passent par DVC.
- Jamais de mot de passe dans Git : ils restent dans `.env` et `.dvc/config.local`.
- Une branche par fonctionnalité, relue avant fusion.

## Données (phase 1)

| Source | Contenu | Période |
|---|---|---|
| data.gov.ma, 12 jeux (liste dans `params.yaml`) | Pluie journalière de 4 stations, débits de 2 stations, barrages, production végétale, indicateurs MEF | 1967 → 2025 |
| NASA POWER | Pluie satellite, températures, humidité, vent, rayonnement (pour FAO-56) aux 4 stations | 1981 → 2025 |
| Copernicus Sentinel-2 L2A | NDVI mensuel (vigueur de la végétation) de 3 zones agricoles, nuages masqués | 2017 → 2025 |

Le NDVI demande un compte gratuit Copernicus Data Space et un « OAuth client » :
mettre `CDSE_CLIENT_ID` et `CDSE_CLIENT_SECRET` dans `.env`. Un historique complet coûte environ 370 unités de traitement (quota gratuit).

```bash
make ingest   # télécharge (seulement ce qui a changé) puis versionne avec DVC
make data     # parse → cible → référence (DVC ne relance que ce qui a changé)
```

### Règles de lecture des grilles « jour × mois »

| Dans le fichier | Valeur retenue | Qualité |
|---|---|---|
| Nombre | le nombre | `mesure` |
| `T`, `t`, `TR` (traces), `G` (gouttes) | 0,0 mm | `trace` |
| `M`, `?`, `#####`, autre texte, case vide | vide (NaN) | `manquante` |
| Date impossible (30 février, 31 avril…) | ligne supprimée | |
| Même jour dans deux fichiers | on garde la mesure | |

Contrôle : les 1 091 totaux mensuels de pluie recalculés sont identiques à ceux écrits dans les fichiers ;
pour les débits, écarts d'arrondi seulement. Les fichiers de synthèse (`precip`, `sdata`, `tabc`) ne sont pas lus.

### Ce que les données nous apprennent

- Une saison compte si moins de 5 % de ses jours manquent. La saison 2024/25 est incomplète partout (fichiers arrêtés fin 2024).
- Stations longues : Youssef Ben Tachfine (50 saisons complètes depuis 1967) et Agadir (36 depuis 1986).
  Stations récentes : Aït Melloul (11) et Talaint (6, nombreux trous).
- Débits de Talaint : saisons 2010 à 2014 et 2018 absentes de la source ; un fichier 2005-2006 publié deux fois.

## Métrique et critère de succès de M1 (jalon J1)

**Cible** : la saison (septembre → août) sera-t-elle *sèche*, *normale* ou *humide* ? Classes = terciles du cumul
de chaque station, calculés sur les seules saisons d'entraînement (jusqu'à 2015/16) pour éviter toute fuite.

**Métrique principale : rappel de la classe « sèche » ≥ 0,75, avec une précision ≥ 0,50.**
Rater une saison sèche coûte bien plus cher (semis perdus, eau mal répartie) qu'une fausse alerte :
on privilégie donc le rappel, avec une précision minimale pour que les alertes restent crédibles.

Découpage dans le temps : entraînement ≤ 2015/16, validation 2016/17 → 2019/20, test 2020/21 → 2023/24.
Prévision faite à 5 dates de décision : 1er novembre, 1er décembre, 1er janvier, 1er février, 1er mars.

| Référence (test) | Rappel « sèche » | Précision « sèche » | F1 macro |
|---|---|---|---|
| Règle cumul / normale | 0,64 | 0,80 | 0,35 |
| Toujours « normale » | 0,00 | 0,00 | 0,18 |

L'AutoML doit dépasser 0,64 et atteindre 0,75. Détails : `reports/metrics/m1_reference.json` (`dvc metrics show`).

Pour l'instant, seules les stations longues ont assez de saisons pour des terciles fiables (8 au minimum).

## Données et licence

Données : [data.gov.ma](https://data.gov.ma), licence ODbL (réutilisation libre avec citation de la source).
Compléments : NASA POWER (météo) et Copernicus Sentinel-2 (végétation), interrogés uniquement sur des zones du Maroc.
