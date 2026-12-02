# Raccourcis du projet Fellah360 · HydroTwin
# Les variables de .env (mots de passe, adresses MLflow et MinIO) sont chargées automatiquement.
-include .env
export

PY := .venv/bin/python
VENV_BIN := .venv/bin

.PHONY: help setup lock services services-down ingest data reference test lint

help:            ## Affiche cette aide
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-14s %s\n", $$1, $$2}'

setup:           ## Crée .venv (Python 3.11) et installe les versions figées
	python3.11 -m venv .venv
	$(VENV_BIN)/pip install -q --upgrade pip pip-tools
	$(VENV_BIN)/pip-sync requirements.txt

lock:            ## Refige requirements.txt après une modification de requirements.in
	$(VENV_BIN)/pip-compile -q --strip-extras --output-file requirements.txt requirements.in

services:        ## Lance PostgreSQL, MinIO et MLflow (http://localhost:5000)
	docker compose up -d --build

services-down:   ## Arrête les services (les données restent dans les volumes)
	docker compose down

ingest:          ## Télécharge data.gov.ma, NASA POWER et le NDVI Sentinel-2, puis versionne (DVC)
	$(PY) -m src.ingest.datagov
	$(PY) -m src.ingest.nasa_power
	$(PY) -m src.ingest.ndvi
	$(VENV_BIN)/dvc add data/raw/datagov data/raw/nasa_power data/raw/sentinel2_ndvi

data:            ## Rejoue le pipeline de données (DVC) : parse → cible → référence
	PATH="$(CURDIR)/.venv/bin:$$PATH" $(VENV_BIN)/dvc repro

reference:       ## Enregistre les scores de référence de M1 dans MLflow
	$(PY) -m src.evaluate.reference

test:            ## Lance les tests
	$(VENV_BIN)/pytest -q

lint:            ## Vérifie le style du code
	$(VENV_BIN)/ruff check src api tests
