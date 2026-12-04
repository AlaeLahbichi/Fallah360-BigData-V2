"""Scoreur H2O : petit service interne qui fait tourner les champions H2O (M2, M4…) pour l'API.

L'export MOJO / POJO est payant depuis H2O 3.46.0.12 : on garde Java et H2O dans CE conteneur, l'image de l'API
reste légère (feuille de route, phase 6 : « garder Java hors de l'image principale »). Le modèle chargé est le
modèle binaire H2O de l'entraînement : les prédictions sont les mêmes.

Points d'accès (réseau interne seulement, jamais publié) :
  GET  /health   modèles chargés
  POST /predire  {"source": "models:/m4_barrages/1", "types": {colonne: "enum" | "real"}, "lignes": [{…}]}
                 → {"lignes": [{"predict": …, <classe>: probabilité…}]}
Une version inconnue est téléchargée depuis MLflow au premier appel (puis gardée en mémoire).

Lancer : uvicorn api.scoreur_h2o:app --port 8001     (variables : MLFLOW_TRACKING_URI, H2O_PORT, H2O_MEMOIRE)
"""
from __future__ import annotations

import logging
import math
import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path

import pandas as pd
import yaml
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

log = logging.getLogger("scoreur_h2o")
CHAMPIONS = ["m1_saison", "m2_debit", "m3_rendement", "m4_barrages"]
_modeles: dict[str, object] = {}
_verrou = threading.Lock()


class Demande(BaseModel):
    source: str
    types: dict[str, str]
    lignes: list[dict]


def charger(source: str):
    """models:/<nom>/<version> → modèle H2O binaire (artefact « modele » de l'enveloppe MLflow)."""
    if source in _modeles:
        return _modeles[source]
    import h2o
    import mlflow

    dossier = Path(mlflow.artifacts.download_artifacts(source))
    conf = yaml.safe_load((dossier / "MLmodel").read_text())["flavors"]["python_function"]
    _modeles[source] = h2o.load_model(str(dossier / conf["artifacts"]["modele"]["path"]))
    log.info("chargé : %s", source)
    return _modeles[source]


def champions_h2o() -> list[str]:
    from mlflow import MlflowClient

    client, sources = MlflowClient(), []
    for nom in CHAMPIONS:
        try:
            mv = client.get_model_version_by_alias(nom, "champion")
        except Exception as e:  # noqa: BLE001 (modèle pas encore inscrit : rien à charger)
            log.info("pas de @champion pour %s (%s)", nom, type(e).__name__)
            continue
        if mv.tags.get("outil") == "h2o":
            sources.append(f"models:/{nom}/{mv.version}")
    return sources


@asynccontextmanager
async def cycle_de_vie(app: FastAPI):
    import h2o
    from h2o.utils.progressbar import ProgressBar

    # Le client H2O vérifie toutes les 0,2 s si l'import d'une table est fini : pour une ligne, l'attente faisait
    # l'essentiel du temps de réponse (≈ 230 ms → ≈ 20 ms). Pas de barre de progression dans un service.
    ProgressBar.MIN_PROGRESS_CHECK_INTERVAL = 0.005
    h2o.no_progress()
    h2o.init(port=int(os.getenv("H2O_PORT", "54330")), max_mem_size=os.getenv("H2O_MEMOIRE", "2G"), verbose=False)
    for source in champions_h2o():
        try:
            charger(source)
        except Exception as e:  # noqa: BLE001 (l'API répondra 503 pour ce modèle, les autres restent servis)
            log.error("échec du chargement de %s : %s", source, e)
    yield
    h2o.cluster().shutdown()


app = FastAPI(title="Fellah360 · scoreur H2O (interne)", lifespan=cycle_de_vie)


@app.get("/health")
def sante() -> dict:
    return {"statut": "ok", "modeles": sorted(_modeles)}


@app.post("/predire")
def predire(d: Demande) -> dict:
    import h2o

    if not d.source.startswith("models:/"):
        raise HTTPException(422, "source attendue : models:/<nom>/<version>")
    X = pd.DataFrame(d.lignes)
    for c, t in d.types.items():
        if c in X:
            X[c] = X[c].astype(str) if t == "enum" else X[c].astype(float)
    with _verrou:                     # le client Python de H2O n'est pas fait pour des appels simultanés
        modele = charger(d.source)
        table = h2o.H2OFrame(X, column_types=d.types)
        sortie = modele.predict(table)
        pred = sortie.as_data_frame(use_multi_thread=False)
        h2o.remove([table, sortie], cascade=False)     # sinon chaque requête laisse 2 tables dans la mémoire de H2O
    lignes = [{c: (None if isinstance(v, float) and math.isnan(v) else v) for c, v in r.items()}
              for r in pred.to_dict(orient="records")]
    return {"lignes": lignes}
