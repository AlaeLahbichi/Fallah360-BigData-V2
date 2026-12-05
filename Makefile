# Raccourcis du projet Fellah360 · HydroTwin
# Les variables de .env (mots de passe, adresses MLflow et MinIO) sont chargées automatiquement.
-include .env
export

PY := .venv/bin/python
VENV_BIN := .venv/bin

ADB ?= $(HOME)/Library/Android/sdk/platform-tools/adb

.PHONY: help setup lock services services-down ingest data reference orange orange-m1 m1-dev m1 m0 registre rapport h2o-flow h2o-classement phase3 orange-m2 m2-dev m2 registre-m2 phase4-m2 orange-m3 m3-dev m3 registre-m3 phase4-m3 orange-m4 m4-dev m4 registre-m4 phase4-m4 promote promote-demo prefect-serveur train-flow-servir scoreur-h2o api api-verifier charge openapi docker-api docker-api-down eval-assistant shap fiches web web-demo web-test mobile mobile-test mobile-test-apk k8s-cluster k8s-images k8s-secret k8s-deployer k8s-statut alertes flows ingest-flow predict-flow simulate-flow monitor-flow surveillance-reference derive-demo retour-arriere retour-arriere-image test lint

help:            ## Affiche cette aide
	@grep -hE '^[a-z0-9-]+:.*##' Makefile | awk -F':.*## ' '{printf "  make %-14s %s\n", $$1, $$2}'

setup:           ## Crée .venv (Python 3.11) et installe les versions figées
	python3.11 -m venv .venv
	$(VENV_BIN)/pip install -q --upgrade pip pip-tools
	$(VENV_BIN)/pip-sync requirements.txt

lock:            ## Refige requirements.txt après une modification de requirements.in
	$(VENV_BIN)/pip-compile -q --strip-extras --output-file requirements.txt requirements.in

services:        ## Lance PostgreSQL, MinIO et MLflow (http://localhost:5000) ; l'API : make docker-api
	docker compose up -d --build postgres minio minio-init mlflow

services-down:   ## Arrête les services (les données restent dans les volumes)
	docker compose down

ingest:          ## Télécharge data.gov.ma, NASA POWER et le NDVI Sentinel-2, puis versionne (DVC)
	$(PY) -m src.ingest.datagov
	$(PY) -m src.ingest.nasa_power
	$(PY) -m src.ingest.nasa_power --section nasa_power_tensift
	$(PY) -m src.ingest.ndvi
	$(VENV_BIN)/dvc add data/raw/datagov data/raw/nasa_power data/raw/nasa_power_tensift data/raw/sentinel2_ndvi

data:            ## Rejoue le pipeline de données (DVC) : parse → cible → facteurs M1 et M2 → référence
	PATH="$(CURDIR)/.venv/bin:$$PATH" $(VENV_BIN)/dvc repro

reference:       ## Enregistre les scores de référence de M1 dans MLflow
	$(PY) -m src.evaluate.reference

ORANGE_PY ?= /opt/anaconda3/bin/python
MODELE ?= m1
orange:          ## Régénère le workflow Orange d'un modèle (MODELE=m1, m2, m3 ou m4) dans orange/orange_Mx/
	$(ORANGE_PY) -I orange/generer_tous_algorithmes.py "$(CURDIR)/orange" $(MODELE)

orange-m1:       ## Rejoue les algorithmes Orange de M1 et exporte le meilleur (Python d'Orange)
	$(ORANGE_PY) -I orange/executer_m1.py "$(CURDIR)/orange"

m1-dev:          ## M1, les 16 exécutions en mode développement (budgets plafonnés à 20 s)
	$(PY) -m src.train.train --toutes --budget-max 20

m1:              ## M1, les 16 exécutions avec les vrais budgets (~1 h), suivies dans MLflow
	$(PY) -m src.train.train --toutes

m0:              ## M0 : générateur de pluie (Markov + gamma), 1 000 saisons simulées, suivi dans MLflow
	$(PY) -m src.train.m0

registre:        ## Inscrit le meilleur modèle de chaque outil et pose @champion / @challenger
	$(PY) -m src.train.registre

rapport:         ## Rapport de comparaison de toutes les plateformes : reports/m1_comparaison.html
	$(PY) -m src.evaluate.rapport_m1

EXEC ?=
h2o-flow:        ## Rejoue les exécutions H2O dans H2O Flow (http://localhost:54321 ; MODELE=m2, EXEC=h2o-60)
	$(PY) -m src.train.h2o_flow --modele $(MODELE) $(if $(EXEC),--execution $(EXEC))

h2o-classement:  ## Construit dans H2O Flow le classement de tous les modèles H2O d'un modèle (MODELE=m2)
	$(PY) -m src.train.h2o_flow --classement --modele $(MODELE)

orange-m2:       ## Rejoue les algorithmes Orange de M2 et exporte le meilleur (Python d'Orange)
	$(ORANGE_PY) -I orange/executer_m2.py "$(CURDIR)/orange"

m2-dev:          ## M2, les 16 exécutions en mode développement (budgets plafonnés à 20 s)
	$(PY) -m src.train.m2 --toutes --budget-max 20

m2:              ## M2 (crue de J+1 + débit en quantiles), les 16 exécutions, suivies dans MLflow (~1 h 15)
	$(PY) -m src.train.m2 --toutes

registre-m2:     ## M2 : inscrit le meilleur de chaque outil dans m2_debit et pose @champion / @challenger
	$(PY) -m src.train.registre_m2

phase4-m2: orange-m2 m2 registre-m2  ## M2 de bout en bout

orange-m3:       ## Rejoue les algorithmes Orange de M3 et exporte le meilleur (Python d'Orange)
	$(ORANGE_PY) -I orange/executer_m3.py "$(CURDIR)/orange"

m3-dev:          ## M3, les 16 exécutions en mode développement (budgets plafonnés à 20 s)
	$(PY) -m src.train.m3 --toutes --budget-max 20

m3:              ## M3 (écart de rendement par culture + fourchette), les 16 exécutions, suivies dans MLflow (~1 h)
	$(PY) -m src.train.m3 --toutes

registre-m3:     ## M3 : inscrit le meilleur de chaque outil dans m3_rendement et pose @champion / @challenger
	$(PY) -m src.train.registre_m3

phase4-m3: orange-m3 m3 registre-m3  ## M3 de bout en bout

orange-m4:       ## Rejoue les algorithmes Orange de M4 et exporte le meilleur (Python d'Orange)
	$(ORANGE_PY) -I orange/executer_m4.py "$(CURDIR)/orange"

m4-dev:          ## M4, les 16 exécutions en mode développement (budgets plafonnés à 20 s)
	$(PY) -m src.train.m4 --toutes --budget-max 20

m4:              ## M4 (réserve des barrages à J+7 + fourchette), les 16 exécutions, suivies dans MLflow (~1 h 15)
	$(PY) -m src.train.m4 --toutes

registre-m4:     ## M4 : inscrit le meilleur de chaque outil dans m4_barrages et pose @champion / @challenger
	$(PY) -m src.train.registre_m4

phase4-m4: orange-m4 m4 registre-m4  ## M4 de bout en bout

phase3: orange-m1 m1 m0 registre rapport  ## Toute la phase 3, de bout en bout

promote:         ## Phase 5 : porte de qualité et alias @champion / @challenger (MODELE=m4, ou MODELE=tous)
	$(PY) -m src.train.promote $(if $(filter tous,$(MODELE)),--tous,--modele $(MODELE))
VERSION ?=
promote-demo:    ## Présente une version précise comme challenger (MODELE=m4 VERSION=4) : refus attendu
	$(PY) -m src.train.promote --modele $(MODELE) --candidat $(VERSION)
prefect-serveur: ## Interface Prefect (http://localhost:4200)
	$(VENV_BIN)/prefect server start
train-flow-servir: ## Inscrit train_flow dans Prefect (déploiements, sans lancement : bouton « Run » dans l'interface)
	PREFECT_API_URL=http://127.0.0.1:4200/api $(PY) -m src.flows.train_flow

# --- Phase 6 · API ---------------------------------------------------------------------------------------------
API_ENV := MLFLOW_DISABLE_AGENT_HINT=1 MLFLOW_ENABLE_ARTIFACTS_PROGRESS_BAR=false
scoreur-h2o:     ## Scoreur H2O (champions H2O) sur http://localhost:8001, à lancer avant « make api »
	$(API_ENV) $(VENV_BIN)/uvicorn api.scoreur_h2o:app --port 8001
api:             ## API de prévision sur http://localhost:8000/docs (sans Docker)
	$(API_ENV) SCOREUR_H2O_URL=http://127.0.0.1:8001 $(VENV_BIN)/uvicorn api.main:app --port 8000
api-verifier:    ## API en marche : mêmes prévisions qu'à l'entraînement (predictions.csv des champions)
	API_URL=http://localhost:8000 $(VENV_BIN)/pytest -q tests/test_api_integration.py
UTILISATEURS ?= 50
charge:          ## Test de charge Locust (API en marche) : 50 utilisateurs, 1 minute → reports/latence/
	mkdir -p reports/latence
	$(VENV_BIN)/locust -f tests/locustfile.py --headless -u $(UTILISATEURS) -r 10 -t 1m \
	  --host http://localhost:8000 --csv reports/latence/locust --only-summary
openapi:         ## Exporte le contrat OpenAPI de l'API dans api/openapi.json (clients web et mobile)
	$(PY) -m api.exporter_openapi
docker-api:      ## Construit et lance l'API et le scoreur H2O dans Docker (avec MLflow) : http://localhost:8000/docs
	docker compose up -d --build api
docker-api-down: ## Arrête l'API et le scoreur H2O (MLflow reste en marche)
	docker compose stop api scoreur-h2o
shap:            ## Explicabilité : SHAP, LIME et EBM de chaque @champion (test) → reports/explication/ + MLflow ; puis recharger l'API
	$(PY) -W ignore -m src.evaluate.explication

fiches:          ## Fiches modèles (usage, données, performances, équité, explicabilité, limites) → reports/fiches/ + MLflow ; après make shap
	$(PY) -W ignore -m src.evaluate.fiche

EVAL_ARGS ?=
eval-assistant:  ## Évalue l'assistant LLM (52 questions FR/AR/darija) dans le conteneur de l'API → MLflow + reports/
	mkdir -p reports/assistant
	docker compose run --rm --no-deps -v ./src/evaluate:/app/src/evaluate:ro -v ./reports:/app/reports \
	  api python -m src.evaluate.assistant_llm $(EVAL_ARGS)

web:             ## Phase 7 : plateforme web (API en marche) sur http://localhost:3000
	cd web && (test -d node_modules || npm ci) && API_URL=http://127.0.0.1:8000 npm run dev
web-demo:        ## Version de TEST du site (API en marche) : choisir un profil remplit son mot de passe (lu dans .env)
	set -a && . ./.env && set +a && cd web && (test -d node_modules || npm ci) && API_URL=http://127.0.0.1:8000 \
	  NEXT_PUBLIC_MDP_TEST_AGRICULTEUR="$$API_MDP_AGRICULTEUR" NEXT_PUBLIC_MDP_TEST_CONSEILLER="$$API_MDP_CONSEILLER" \
	  NEXT_PUBLIC_MDP_TEST_ADMIN="$$API_MDP_ADMIN" npm run dev
web-test:        ## Tests du site : unitaires (Vitest) puis parcours dans Chrome (Playwright, API en marche)
	cd web && npm test
	set -a && . ./.env && set +a && cd web && F360_MDP_AGRICULTEUR="$$API_MDP_AGRICULTEUR" F360_MDP_ADMIN="$$API_MDP_ADMIN" npm run test:e2e

mobile:          ## Phase 7 : application sur le téléphone branché en USB (débogage USB activé, API en marche)
	$(ADB) reverse tcp:8000 tcp:8000
	cd mobile && flutter run
mobile-test:     ## Tests de l'application mobile (logique et écran de connexion)
	cd mobile && flutter analyze && flutter test
mobile-test-apk: ## Version de TEST sur le téléphone : choisir un profil remplit son mot de passe (lu dans .env)
	$(ADB) reverse tcp:8000 tcp:8000
	$(ADB) reverse tcp:8090 tcp:8090
	set -a && . ./.env && set +a && cd mobile && flutter build apk --debug \
	  --dart-define=MDP_TEST_AGRICULTEUR="$$API_MDP_AGRICULTEUR" \
	  --dart-define=MDP_TEST_CONSEILLER="$$API_MDP_CONSEILLER" \
	  --dart-define=MDP_TEST_ADMIN="$$API_MDP_ADMIN"
	$(ADB) install -r mobile/build/app/outputs/flutter-apk/app-debug.apk

# --- Phase 8 · Automatisation et Kubernetes (kind) ---------------------------------------------------------------
KUBECTL := kubectl --context kind-fellah360 -n fellah360
PREFECT_K8S := PREFECT_API_URL=http://127.0.0.1:4200/api
k8s-cluster:     ## Crée le cluster Kubernetes local « fellah360 » (kind, 1 nœud, ports 18000/13000/15000/4200)
	kind create cluster --name fellah360 --config k8s/kind.yaml
k8s-images:      ## Construit les images (API, web) et les charge dans le cluster avec MLflow, Prefect
	docker build -t fellah360-api:0.3 .
	docker build -t fellah360-web:0.2 web
	docker compose build mlflow scoreur-h2o && docker tag projet_mlops-mlflow:latest fellah360-mlflow:0.1
	docker pull prefecthq/prefect:3.9.6-python3.11
	kind load docker-image --name fellah360 fellah360-api:0.3 fellah360-web:0.2 fellah360-mlflow:0.1 \
	  fellah360-scoreur-h2o:0.1 prefecthq/prefect:3.9.6-python3.11
k8s-secret:      ## Copie les secrets de .env dans le Secret Kubernetes « fellah360-secrets » (jamais dans Git)
	sh k8s/creer-secret.sh
k8s-deployer:    ## Applique les manifestes (MLflow, scoreur H2O, API ×2, web, Prefect) ; services Docker en marche
	kubectl --context kind-fellah360 apply -f k8s/manifestes/
	$(KUBECTL) rollout status deployment --timeout=300s
k8s-statut:      ## État du cluster : pods, services, historique des déploiements de l'API
	$(KUBECTL) get pods,svc -o wide
	$(KUBECTL) rollout history deployment/api
alertes:         ## Node-RED (http://localhost:1880), ntfy (http://localhost:8090) et Mailpit (http://localhost:8025)
	docker compose up -d nodered ntfy mailpit
flows:           ## Inscrit les 9 déploiements dans Prefect (cluster) et les sert : planifications + dossier data/depot
	$(PREFECT_K8S) $(PY) -m src.flows.servir
ingest-flow:     ## Lance la collecte une fois (DEPOT_SEUL=1 : seulement les fichiers déposés dans data/depot/)
	$(PY) -m src.flows.ingest_flow
predict-flow:    ## Lance les prévisions du jour et les alertes une fois (FORCER=1 : renvoie toutes les alertes)
	$(PY) -m src.flows.predict_flow
simulate-flow:   ## Lance les simulations Monte-Carlo (Job Kubernetes parallèle) une fois
	$(PY) -m src.flows.simulate_flow
monitor-flow:    ## Mesure la dérive des données une fois (sans réentraînement)
	$(PY) -m src.flows.monitor_flow
surveillance-reference: ## Enregistre les données actuelles comme référence de dérive (après un réentraînement)
	$(PY) -m src.monitor.derive --reference
MODELE_DERIVE ?= m2
derive-demo:     ## Démonstration : dérive simulée sur un modèle (MODELE_DERIVE=m2), alerte sans réentraînement
	$(PY) -c "from src.flows.monitor_flow import monitor_flow; monitor_flow(simuler_derive=['$(MODELE_DERIVE)'], reentrainer=False)"
retour-arriere:  ## Remet l'ancien champion d'un modèle (MODELE=m1 [VERSION=N]) et recharge l'API
	$(PY) -m src.train.rollback --modele $(MODELE) $(if $(VERSION),--version $(VERSION),)
retour-arriere-image: ## Revient à l'image précédente de l'API dans le cluster (kubectl rollout undo)
	$(PY) -m src.train.rollback --image

test:            ## Lance les tests
	$(VENV_BIN)/pytest -q

lint:            ## Vérifie le style du code
	$(VENV_BIN)/ruff check src api tests
