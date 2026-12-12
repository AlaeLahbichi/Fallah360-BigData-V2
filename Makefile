# Raccourcis du projet Fellah360 · HydroTwin
# Les variables de .env (mots de passe, adresses MLflow et MinIO) sont chargées automatiquement.
-include .env
export

PY := .venv/bin/python
VENV_BIN := .venv/bin

ADB ?= $(HOME)/Library/Android/sdk/platform-tools/adb

.PHONY: help setup lock services services-down socle-verifier ingest silver gold entrainer produire streaming streaming-une-fois streaming-bilan prefect-serveur api openapi docker-api docker-api-down eval-assistant web web-demo web-test mobile mobile-test mobile-test-apk k8s-cluster k8s-images k8s-secret k8s-deployer k8s-statut alertes ingest-flow flows maintenance notebook databricks test lint

help:            ## Affiche cette aide
	@grep -hE '^[a-z0-9-]+:.*##' Makefile | awk -F':.*## ' '{printf "  make %-14s %s\n", $$1, $$2}'

setup:           ## Crée .venv (Python 3.11) et installe les versions figées
	python3.11 -m venv .venv
	$(VENV_BIN)/pip install -q --upgrade pip pip-tools
	$(VENV_BIN)/pip-sync requirements.txt

lock:            ## Refige requirements.txt après une modification de requirements.in
	$(VENV_BIN)/pip-compile -q --strip-extras --output-file requirements.txt requirements.in

services:        ## Lance le socle : PostgreSQL, MinIO (bronze / silver / gold), MLflow (http://localhost:5000), Kafka
	docker compose up -d --build postgres minio minio-init mlflow kafka kafka-init

services-down:   ## Arrête les services (les données restent dans les volumes)
	docker compose down

socle-verifier:  ## Vérifie le socle : Spark ↔ Kafka, Structured Streaming, Delta Lake dans MinIO
	$(PY) -m src.spark.verifier_socle

ingest:          ## Étape 2 : data.gov.ma + NASA POWER → bronze (MinIO), versionné par DVC
	$(PY) -m src.ingest.datagov
	$(PY) -m src.ingest.nasa_power
	$(PY) -m src.ingest.nasa_power --section nasa_power_tensift
	$(PY) -m src.ingest.bronze
	$(VENV_BIN)/dvc add data/raw/datagov data/raw/nasa_power data/raw/nasa_power_tensift
	set -a; . ./.env; set +a; AWS_ACCESS_KEY_ID="$$MINIO_ROOT_USER" AWS_SECRET_ACCESS_KEY="$$MINIO_ROOT_PASSWORD" $(VENV_BIN)/dvc push

silver:          ## Étape 3 : bronze → silver (Delta) : meteo, debits, barrages + graphique M4 simulé / réel
	$(PY) -m src.spark.silver

gold:            ## Étape 6 : silver → gold (Spark SQL, Delta) : features M2 / M4 et agrégats décisionnels
	$(PY) -m src.spark.gold

entrainer:       ## Étape 7 : MLlib M2 + M4 → MLflow (registre, @champion) ; ARGS="--modeles m4" pour un seul
	MLFLOW_DISABLE_AGENT_HINT=1 SPARK_DRIVER_MEMORY=8g SPARK_PARTITIONS=12 $(PY) -m src.spark.entrainement $(ARGS)

produire:        ## Étape 4 : rejoue silver jour par jour dans Kafka (ARGS="--debut 2026-10-01 --vitesse 5")
	$(PY) -m src.stream.producteur $(ARGS)

streaming:       ## Étape 5 : Kafka → bronze/kafka → silver (Delta, MERGE), en continu (Ctrl+C pour arrêter)
	$(PY) -m src.spark.streaming $(ARGS)

streaming-une-fois: ## Étape 5 : traite ce qui attend dans Kafka puis s'arrête
	$(PY) -m src.spark.streaming --une-fois

streaming-bilan: ## Étape 5 : compte messages Kafka, lignes bronze/kafka et silver (contrôle sans perte ni doublon)
	$(PY) -m src.spark.streaming --bilan

prefect-serveur: ## Interface Prefect (http://localhost:4200)
	$(VENV_BIN)/prefect server start

# --- API ---------------------------------------------------------------------------------------------------------
API_ENV := MLFLOW_DISABLE_AGENT_HINT=1 MLFLOW_ENABLE_ARTIFACTS_PROGRESS_BAR=false
api:             ## API sur http://localhost:8000/docs (sans Docker)
	$(API_ENV) $(VENV_BIN)/uvicorn api.main:app --port 8000
openapi:         ## Exporte le contrat OpenAPI de l'API dans api/openapi.json (clients web et mobile)
	$(PY) -m api.exporter_openapi
docker-api:      ## Construit et lance l'API dans Docker : http://localhost:8000/docs
	docker compose up -d --build api
docker-api-down: ## Arrête l'API (le socle reste en marche)
	docker compose stop api

EVAL_ARGS ?=
eval-assistant:  ## Évalue l'assistant LLM (30 questions FR/AR/darija) → MLflow + reports/
	mkdir -p reports/assistant
	$(PY) -m src.evaluate.assistant_llm $(EVAL_ARGS)

web:             ## Plateforme web (API en marche) sur http://localhost:3000
	cd web && (test -d node_modules || npm ci) && API_URL=http://127.0.0.1:8000 npm run dev
web-demo:        ## Version de TEST du site (API en marche) : choisir un profil remplit son mot de passe (lu dans .env)
	set -a && . ./.env && set +a && cd web && (test -d node_modules || npm ci) && API_URL=http://127.0.0.1:8000 \
	  NEXT_PUBLIC_MDP_TEST_AGRICULTEUR="$$API_MDP_AGRICULTEUR" NEXT_PUBLIC_MDP_TEST_CONSEILLER="$$API_MDP_CONSEILLER" \
	  NEXT_PUBLIC_MDP_TEST_ADMIN="$$API_MDP_ADMIN" npm run dev
web-test:        ## Tests du site : unitaires (Vitest) puis parcours dans Chrome (Playwright, API en marche)
	cd web && npm test
	set -a && . ./.env && set +a && cd web && F360_MDP_AGRICULTEUR="$$API_MDP_AGRICULTEUR" F360_MDP_ADMIN="$$API_MDP_ADMIN" npm run test:e2e

mobile:          ## Application sur le téléphone branché en USB (débogage USB activé, API en marche)
	$(ADB) reverse tcp:8000 tcp:8000
	cd mobile && flutter run
mobile-test:     ## Tests de l'application mobile (logique et écran de connexion)
	cd mobile && flutter analyze && flutter test
mobile-test-apk: ## Version de TEST sur le téléphone : choisir un profil remplit son mot de passe (lu dans .env)
	$(ADB) reverse tcp:8000 tcp:8000
	set -a && . ./.env && set +a && cd mobile && flutter build apk --debug \
	  --dart-define=MDP_TEST_AGRICULTEUR="$$API_MDP_AGRICULTEUR" \
	  --dart-define=MDP_TEST_CONSEILLER="$$API_MDP_CONSEILLER" \
	  --dart-define=MDP_TEST_ADMIN="$$API_MDP_ADMIN"
	$(ADB) install -r mobile/build/app/outputs/flutter-apk/app-debug.apk

# --- Kubernetes (kind) et automatisation -------------------------------------------------------------------------
KUBECTL := kubectl --context kind-fellah360 -n fellah360
PREFECT_K8S := PREFECT_API_URL=http://127.0.0.1:4200/api
k8s-cluster:     ## Crée le cluster Kubernetes local « fellah360 » (kind, 1 nœud, ports 18000/13000/15000/4200)
	kind create cluster --name fellah360 --config k8s/kind.yaml
k8s-images:      ## Construit les images (API, web) et les charge dans le cluster avec MLflow, Prefect
	docker build -t fellah360-api:0.4 .
	docker build -t fellah360-web:0.3 web
	docker compose build mlflow && docker tag projet_mlops-mlflow:latest fellah360-mlflow:0.1
	docker pull prefecthq/prefect:3.9.6-python3.11
	docker pull apache/kafka:4.3.2
	kind load docker-image --name fellah360 fellah360-api:0.4 fellah360-web:0.3 fellah360-mlflow:0.1 \
	  prefecthq/prefect:3.9.6-python3.11 apache/kafka:4.3.2
k8s-secret:      ## Copie les secrets de .env dans le Secret Kubernetes « fellah360-secrets » (jamais dans Git)
	sh k8s/creer-secret.sh
k8s-deployer:    ## Applique les manifestes (Kafka, MLflow, API Spark ×2, streaming, web, Prefect) ; MinIO et PostgreSQL de Docker en marche
	kubectl --context kind-fellah360 apply -f k8s/manifestes/
	$(KUBECTL) rollout status deployment --timeout=600s
k8s-statut:      ## État du cluster : pods, services, historique des déploiements de l'API
	$(KUBECTL) get pods,svc -o wide
	$(KUBECTL) rollout history deployment/api
alertes:         ## Node-RED (http://localhost:1880) et Mailpit, boîte de test des e-mails (http://localhost:8025)
	docker compose up -d nodered mailpit
ingest-flow:     ## Lance la collecte une fois (DEPOT_SEUL=1 : seulement les fichiers déposés dans data/depot/)
	$(PY) -m src.flows.ingest_flow
flows:           ## Étape 13 : sert les flows Prefect avec leurs plannings (collecte, producteur, gold, surveillance, maintenance, réentraînement)
	$(PY) -m src.flows.deploiements
maintenance:     ## Étape 13 : OPTIMIZE + VACUUM des tables Delta (bronze/kafka, silver, gold)
	$(PY) -m src.spark.maintenance
databricks:      ## Étape 16 : bronze dans un Volume, code et notebook importés, notebook lancé sur Databricks (serverless)
	$(PY) -m src.cloud.databricks $(ARGS)
notebook:        ## Étape 15 : exécute notebooks/hydrotwin.ipynb de bout en bout (NB_RECONSTRUIRE=1 : recalcule silver et gold)
	cd notebooks && ../$(VENV_BIN)/jupyter nbconvert --to notebook --execute --inplace \
		--ExecutePreprocessor.timeout=1800 --ExecutePreprocessor.kernel_name=python3 hydrotwin.ipynb

test:            ## Lance les tests
	$(VENV_BIN)/pytest -q

lint:            ## Vérifie le style du code
	$(VENV_BIN)/ruff check src api tests
