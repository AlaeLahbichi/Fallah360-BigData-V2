# Raccourcis du projet Fellah360 · HydroTwin
# Les variables de .env (mots de passe, adresses MLflow et MinIO) sont chargées automatiquement.
-include .env
export

PY := .venv/bin/python
VENV_BIN := .venv/bin

.PHONY: help setup lock services services-down ingest data reference orange orange-m1 m1-dev m1 m0 registre rapport h2o-flow h2o-classement phase3 orange-m2 m2-dev m2 registre-m2 phase4-m2 orange-m3 m3-dev m3 registre-m3 phase4-m3 orange-m4 m4-dev m4 registre-m4 phase4-m4 test lint

help:            ## Affiche cette aide
	@grep -hE '^[a-z0-9-]+:.*##' Makefile | awk -F':.*## ' '{printf "  make %-14s %s\n", $$1, $$2}'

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

test:            ## Lance les tests
	$(VENV_BIN)/pytest -q

lint:            ## Vérifie le style du code
	$(VENV_BIN)/ruff check src api tests
