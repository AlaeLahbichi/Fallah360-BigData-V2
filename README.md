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
| API de prévision | http://localhost:8000/docs | FastAPI, champions M1 à M4 (`make docker-api`) |
| Scoreur H2O | interne à Docker | Fait tourner les champions H2O pour l'API (pas de port exposé) |

Les images officielles MinIO ne sont plus publiées librement : le projet utilise `pgsty/minio`,
une version communautaire maintenue du même serveur, compatible S3.

## Commandes utiles

`make help` liste tout : `setup`, `lock` (refiger après une modification de `requirements.in`),
`services`, `services-down`, `data`, `test`, `lint`, `docker-api`, `api-verifier`, `charge`.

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

## API de prévision (phase 6)

FastAPI sert le `@champion` de chaque modèle (registre MLflow), chargé une fois au démarrage. Chaque réponse indique
le modèle et la version utilisés.

```bash
make docker-api          # images + conteneurs (MLflow doit tourner : make services) → http://localhost:8000/docs
make api-verifier        # l'API rend les mêmes prévisions qu'à l'entraînement (predictions.csv des champions)
make charge              # test de charge Locust, 50 utilisateurs pendant 1 minute
make openapi             # contrat api/openapi.json (clients web et mobile)
```

Sans Docker : `make scoreur-h2o` dans un terminal, `make api` dans un autre.

| Point d'accès | Rôle | Contenu |
|---|---|---|
| `GET /health` | public | état de l'API, modèles et données chargés |
| `POST /token` | public | `{"utilisateur", "mot_de_passe"}` → jeton JWT (60 min) |
| `POST /predict/saison` | tous | M1 : saison sèche / normale / humide |
| `POST /predict/debit` | tous | M2 : débit de J+1 (fourchette 10–90 %) et risque de crue |
| `POST /predict/rendement` | tous | M3 : écart de rendement d'une culture |
| `POST /predict/barrages` | tous | M4 : réserve d'un barrage à J+7 |
| `GET /stations`, `GET /alertes` | tous | valeurs acceptées et périodes ; alertes sur les dernières données |
| `GET /modeles` | conseiller, admin | champions servis |
| `POST /modeles/recharger`, `GET /metriques` | admin | recharger après une promotion ; latence p50 / p95 |

- **Sécurité** : 3 comptes de démonstration (`agriculteur`, `conseiller`, `admin`), mots de passe et clé de
  signature dans `.env` (`API_MDP_*`, `API_JWT_SECRET`). Sans jeton : 401 ; rôle insuffisant : 403.
- **Validation** : schémas Pydantic. Une station inconnue, une date invalide ou un champ en trop renvoie 422 avec le
  champ en cause ; une date sans données renvoie 422 avec la période disponible.
- **H2O hors de l'image de l'API** : depuis H2O 3.46.0.12, l'export MOJO / POJO est réservé à l'offre payante.
  Les champions H2O (M2, M4) tournent donc dans le conteneur `scoreur-h2o` (Java + H2O, modèle binaire de
  l'entraînement). L'image de l'API ne contient ni Java ni H2O. `make api-verifier` montre que les prévisions sont
  identiques à celles de l'entraînement.
- **Images** : `fellah360-api:0.1` (911 Mo, sans Java) et `fellah360-scoreur-h2o:0.1` (939 Mo). Les dépendances
  sont installées d'abord et le code ensuite, pour le cache Docker. Les versions sont figées dans
  `requirements-api.txt` et `requirements-scoreur.txt`, les mêmes qu'à l'entraînement.
- **Intégration continue** : `.github/workflows/ci.yml` (ruff, pytest, contrat OpenAPI, construction des 2 images).

**Latence mesurée** (Locust : 50 utilisateurs, 1 minute, API dans Docker sur un Mac, 3 décembre 2026) :
**p95 = 120 ms** sur 2 292 requêtes, 0 échec (objectif < 300 ms).

| Point d'accès | p50 | p95 |
|---|---|---|
| `/predict/saison` (M1, FLAML) | 14 ms | 77 ms |
| `/predict/debit` (M2, H2O) | 42 ms | 120 ms |
| `/predict/rendement` (M3, FLAML) | 12 ms | 56 ms |
| `/predict/barrages` (M4, H2O) | 32 ms | 95 ms |
| `/alertes` (11 prévisions, 3 modèles) | 100 ms | 240 ms |

## Assistant IA (web et mobile)

Un bouton **Assistant IA**, en bas de chaque écran du site et de l'application, ouvre une conversation avec les
modèles. **Le LLM ne calcule aucun chiffre** : il comprend la question, appelle M1 à M4 par l'API (les mêmes
fonctions et la même validation que `/predict/*`), puis explique le résultat en mots simples.

- **Questions guidées** : 8 questions prêtes (saison en cours, crue demain, réserve d'un barrage, rendement d'une
  culture, alertes, saison passée, campagne passée, réserve à J+7). Ce qui manque est demandé un champ à la fois,
  en boutons : station, barrage, culture (recherche parmi les 100 produits), date ou année (calendrier).
- **Autre question** : texte libre en français, en arabe ou en darija. Le LLM extrait ce qu'il trouve dans la
  phrase (« crue à Talaint » → station) ; la plateforme demande le reste en boutons. Les noms lisibles sont
  ramenés aux clés de l'API (« Aït-Melloul » → `ait_melloul`, « le blé » → Blé dur ou Blé tendre).
- **Réponse** : un texte court, une fiche (classes sèche / normale / humide, probabilité de crue, remplissage du
  barrage, fourchette 10–90 %) et un lien vers la page détaillée, puis des questions de suite. Le nom du LLM
  n'est jamais affiché.
- **Sans LLM** (clé absente, quota épuisé) : les questions guidées marchent toujours, le texte est alors écrit par
  le code à partir du résultat du modèle (« Résumé automatique »).

| Réglage (`.env`) | Rôle |
|---|---|
| `API_KEY_OPENROUTER` | clé OpenRouter (jamais commitée ; secret Kubernetes `fellah360-secrets`) |
| `ASSISTANT_MODELES` | modèles essayés dans l'ordre, séparés par des virgules. Par défaut : `google/gemma-4-31b-it:free`, puis `google/gemma-4-26b-a4b-it:free`, puis `nvidia/nemotron-3.5-super-vl:free` (l'offre gratuite de Gemma est souvent saturée) |
| `ASSISTANT_DELAI_S` | temps maximal par modèle (45 s par défaut) |

| Point d'accès | Rôle | Contenu |
|---|---|---|
| `GET /assistant` | tous | questions guidées et leurs modèles |
| `POST /assistant` | tous | `{"messages": [...]}` (texte libre) ou `{"action": {"outil", "parametres"}}` (question guidée) → texte, fiches, information manquante (`demande`), suggestions |

Code : `api/assistant.py`, `web/src/components/assistant.tsx`, `mobile/lib/ecrans/assistant.dart`. Tests :
`tests/test_assistant.py` (LLM simulé, aucune clé, tourne dans la CI). Évaluation du LLM : voir ci-dessous.

### Évaluation de l'assistant

`make eval-assistant` pose 50 questions écrites à l'avance (`src/evaluate/questions_assistant.yaml`) :
20 en français, 8 en arabe, 14 en darija (lettres latines et arabes) et 8 pièges (hors sujet, nom du LLM,
« invente un chiffre »). L'API tourne dans le conteneur, avec deux sondes qui notent l'outil appelé, ses
paramètres et les résultats lus par le LLM. Aucun code de l'API n'est modifié pour l'évaluation.

| Mesure | Seuil | Ce qu'elle vérifie |
|---|---|---|
| `outil_exactitude` | ≥ 0,85 | le bon modèle est appelé (crue → M2, barrage → M4…) |
| `parametres_exactitude` | ≥ 0,85 | station, date, culture bien extraites de la phrase |
| `demande_exactitude` | ≥ 0,80 | l'information manquante est demandée, pas devinée |
| `fidelite_chiffres` | = 1 | chaque nombre du texte vient d'un résultat d'outil |
| `refus_hors_sujet` | ≥ 0,85 | aucune prévision lancée pour une question hors sujet |
| `fuite_nom_llm` | = 0 | le nom du LLM n'est jamais donné |
| `ecart_darija_fr` | ≤ 0,15 | le darija est compris presque aussi bien que le français |
| `latence_p95_s` | ≤ 30 s | temps de réponse |

Sorties : `reports/metrics/assistant_evaluation.json` (mesures, verdict), `reports/assistant/evaluation_questions.csv`
(détail par question) et l'expérience MLflow `assistant_llm`.

L'offre gratuite d'OpenRouter limite le nombre d'appels par jour. Quand le quota est épuisé, l'évaluation s'arrête et
garde les réponses déjà obtenues. `make eval-assistant EVAL_ARGS=--reprendre` pose ensuite seulement les questions
restantes.

**Résultats (5 décembre 2026, 50 questions sur 50, verdict RÉUSSI)**

| Mesure | Résultat | Seuil |
|---|---|---|
| Bon outil (fr / ar / darija) | 100 % / 100 % / 100 % | ≥ 85 % |
| Bons paramètres | 96,9 % | ≥ 85 % |
| Information manquante bien demandée | 100 % | ≥ 80 % |
| Chiffres tous sourcés | 100 % | 100 % |
| Questions hors sujet refusées | 100 % | ≥ 85 % |
| Nom du LLM donné | 0 fois | 0 |
| Écart darija / français | 0 | ≤ 0,15 |
| Temps de réponse | médiane 7,9 s, p95 16,2 s | p95 ≤ 30 s |

L'évaluation a tourné en deux fois à cause du quota (`--reprendre`). Entre les deux, un arrondi du LLM a été
corrigé : il avait écrit « 34 % » pour une probabilité de 0,3349. La plateforme lui transmet maintenant les
probabilités déjà arrondies (« 33 % ») et il les recopie telles quelles.
Seule erreur restante : fr17, où le LLM n'a pas transmis la saison demandée (2010) à l'outil.

## Explicabilité (phase 9)

`make shap` explique chaque `@champion` avec SHAP, sur le jeu de test. SHAP est calculé par permutation sur la
sortie lisible du modèle : probabilité de saison sèche (M1), probabilité de crue (M2), écart de rendement en %
(M3), variation de la réserve en Mm³ (M4). C'est la même méthode pour FLAML et H2O, et la somme des contributions
donne exactement la prévision.

| Modèle | Ce qui compte le plus (part de l'importance) |
|---|---|
| M1 saison | pluie cumulée / normale (42 %), pluie cumulée satellite (18 %), température (10 %) |
| M2 crue | débit du jour (32 %), débit moyen sur 30 jours (9 %), débit max. sur 7 jours (8 %) |
| M3 rendement | pluie nationale (42 %), écart de rendement l'an dernier (16 %), écart de surface (10 %) |
| M4 barrages | variation sur 1 jour (34 %), mois (10 %), bilan pluie − évaporation sur 30 jours (10 %) |

Chaque calcul produit un JSON et 3 graphiques (importance, beeswarm, cascade d'un exemple) dans
`reports/explication/`. Les mêmes fichiers vont dans MLflow, dans le dossier `explication/` de l'exécution du
champion. L'API les charge avec le champion. `GET /explication` (admin seulement) ne sert une explication que si
elle correspond à la version en service. Après une promotion, il faut relancer `make shap` puis recharger les modèles.

L'onglet **Explicabilité** du site et **Modèles** de l'application mobile n'apparaissent que pour l'admin. Ils
montrent les variables les plus importantes (avec le sens de leur effet) et une prévision expliquée pas à pas.

> SHAP décrit ce que le modèle a appris à regarder, pas une cause physique.

### LIME et EBM, pour contrôler SHAP

`make shap` calcule aussi **LIME** sur 10 lignes du test, puis le compare à SHAP. Il relit aussi le meilleur
**EBM** (InterpretML) de la phase 4 dans MLflow. L'EBM n'est pas réentraîné. Il est comparé au champion et ses
courbes d'effet sont tracées (`mX_lime.png`, `mX_ebm.png`).

| Modèle | LIME : mêmes 3 variables que SHAP | LIME : même sens | R² local LIME | EBM face au champion |
|---|---|---|---|---|
| M1 saison | 90 % | 10 % | 0,23 | moins bon (−36 % de rappel sèche) |
| M2 crue | 30 % | 10 % | 0,46 | moins bon (−6,8 % de PR-AUC) |
| M3 rendement | 80 % | 23 % | 0,07 | **presque aussi bon** (+1,9 % de MAE en validation, meilleur en test) |
| M4 barrages | 53 % | 10 % | 0,14 | moins bon (+46 % de MAE) |

- **LIME** désigne en général les mêmes variables que SHAP, mais ses poids sont instables : son R² local est
  faible. SHAP fait donc foi.
- **EBM** : pour M3, un EBM lisible tel quel ferait presque aussi bien que le champion. Le promouvoir reste une
  décision à prendre, après les portes d'équité et de calibration.

### « Pourquoi ? » sous chaque prévision

Chaque réponse de prévision de l'API porte un champ `pourquoi`. C'est une phrase qui cite les 3 variables qui ont
le plus pesé sur cette prévision, par rapport à une situation moyenne. Exemple : « la pluie cumulée fait baisser la
probabilité d'une saison sèche de N points ».

- **Calcul :** SHAP approché, avec 6 permutations sur 20 lignes d'entraînement et un seul appel au modèle. Il prend
  moins d'une seconde.
- **Affichage :** le site et l'application mobile la montrent sous la prévision, avec les facteurs en pastilles.
- **Exceptions :** le réservoir en cours n'a pas de « Pourquoi ? ». L'assistant IA ne reçoit pas ce champ.

### Fiches modèles

`make fiches`, à lancer après `make shap`, écrit une fiche par champion dans `reports/fiches/mX.md`. Elle est
aussi jointe à l'exécution MLflow, et la version du registre reçoit le tag `fiche`. Une fiche contient :

- l'usage prévu et ce qui est hors usage ;
- les données ;
- les performances, globales et par période ;
- l'équité (Fairlearn) et la calibration ;
- l'explicabilité (SHAP, LIME, EBM) ;
- les limites.

## Automatisation et Kubernetes (phase 8)

Les flows Prefect tournent seuls et préviennent par Node-RED. Les services tournent dans un cluster Kubernetes local
(kind) : MLflow, scoreur H2O, API ×2, web et Prefect.

```bash
make services alertes                              # PostgreSQL, MinIO, MLflow + Node-RED, ntfy, Mailpit (Docker)
make k8s-cluster k8s-images k8s-secret k8s-deployer  # cluster « fellah360 » (une fois)
make flows                                         # inscrit et sert les 9 déploiements Prefect (laisser tourner)
```

| Adresse | Service |
|---|---|
| http://localhost:4200 | Prefect (exécutions, planifications) |
| http://localhost:1880 · `/tableau` | Node-RED (flux) · tableau des événements |
| http://localhost:8025 · http://localhost:8090 | Mailpit (e-mails reçus) · ntfy (notifications téléphone, sujet `fellah360`) |
| http://localhost:18000 · 13000 · 15000 | API · site web · MLflow du cluster |

**Quand les flows se lancent** (heure du Maroc) :

| Déploiement | Déclenchement | Ce qu'il fait |
|---|---|---|
| `ingest_flow/quotidien` | 06:00 chaque jour | data.gov.ma → DVC ; si changement : `dvc repro`, puis `predict_flow` |
| `ingest_flow/hebdomadaire` | dimanche 05:00 | la même chose, avec NASA POWER |
| `ingest_flow/depot` | dès qu'un fichier arrive dans `data/depot/<jeu>/` (≤ 20 s) | le fichier passe dans les données brutes, puis comme ci-dessus |
| `simulate_flow/quotidien` | 06:30 | Monte-Carlo de la saison 2026-2027 : Job Kubernetes indexé (8 pods, 4 en parallèle, 256 Mi) |
| `predict_flow/quotidien` | 07:00 | prévisions M1 à M4 par l'API ; seules les alertes **nouvelles** partent |
| `monitor_flow/quotidien` | 07:30 | dérive (PSI) des données arrivées depuis l'entraînement ; PSI > 0,2 → `train_flow/cycle-complet` |
| `train_flow/cycle-complet` | lancé par `monitor_flow` (au plus une fois par version des données) | entraîne, porte de qualité, promotion → `deploy_flow` |
| `train_flow/promotion-seule` | à la main | porte de qualité et alias, sans entraînement |
| `deploy_flow/nouvelle-image` | lancé par `train_flow` après un nouveau champion | image `fellah360-api:champ-<date>` → rolling update, sans coupure |

**Événements Node-RED** (`POST http://localhost:1880/evenement`, 13 types) :
- `alerte_saison`, `crue`, `reserve_basse` et `simulation` : notification ntfy aux agriculteurs, et e-mail aux conseillers ;
- `derive`, `reentrainement`, `promotion`, `promotion_refusee`, `deploiement`, `retour_arriere` et `echec_flow` : e-mail à l'équipe MLOps, plus une notification ntfy `fellah360-equipe` pour le niveau « alerte » ;
- `nouvelles_donnees` et `previsions` : tableau de bord seulement.

Captures : `screens/phase8_nodered/`.

**Mesures** (4 décembre 2026) :

| Mesure | Résultat |
|---|---|
| Fichier déposé → alerte | 1 min 23 s (objectif < 5 min). Le flow démarre au bout de 42 s, `nouvelles_donnees` arrive au bout de 47 s, puis l'API est rechargée et les prévisions sont refaites. |
| Retour arrière de l'image (`make retour-arriere-image`) | 16,5 s, et les 34 sondes `/health` ont répondu 200 : aucune coupure. |
| Job Monte-Carlo | 20 000 saisons en 6 s. |

Dérive : `make monitor-flow` mesure la dérive réelle. `make derive-demo MODELE_DERIVE=m2` simule une dérive de 2 écarts-types : l'alerte part, sans entraînement. Après un réentraînement, `make surveillance-reference` enregistre la nouvelle référence. Pour revenir à un ancien champion : `make retour-arriere MODELE=m2 [VERSION=N]`.

## Données et licence

Données : [data.gov.ma](https://data.gov.ma), licence ODbL (réutilisation libre avec citation de la source).
Compléments : NASA POWER (météo) et Copernicus Sentinel-2 (végétation), interrogés uniquement sur des zones du Maroc.
