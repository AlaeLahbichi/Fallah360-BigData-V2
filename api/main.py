"""Fellah360 · HydroTwin — API (backend Spark).

Points d'accès :
  GET  /health        public : l'API répond, état des modèles M2 et M4
  POST /token         public : {"utilisateur", "mot_de_passe"} → jeton JWT
  GET  /stations      stations, barrages et périodes disponibles                   (tous les rôles)
  POST /predict/debit     M2 : débit de J+1 et risque de crue                       (tous les rôles)
  POST /predict/barrages  M4 : réserve d'un barrage à J+7                           (tous les rôles)
  GET  /alertes       crues et réserves basses prévues (gold/alertes)              (tous les rôles)
  GET  /flux          dernières prévisions du flux et agrégats sur 7 jours          (tous les rôles)
  GET  /previsions    série prévue / observée d'un lieu (gold/predictions)          (tous les rôles)
  GET  /agregats/{t}  agrégats décisionnels de gold                                (tous les rôles)
  GET  /modeles       modèles servis (registre MLflow) et leurs métriques          (tous les rôles)
  GET  /metriques     latence par point d'accès (p50, p95)                         (admin)
  GET  /assistant     questions guidées de l'assistant et LLM utilisé              (tous les rôles)
  POST /assistant     discussion : le LLM (OpenRouter) interroge les modèles       (tous les rôles)

Étape 9 : les prévisions M2 (débit de demain, crue) et M4 (réserve des barrages à J+7), les tables gold et les
alertes sont servies par Spark (api/backend.py : Spark SQL sur Delta Lake, modèles MLlib @champion du registre
MLflow), et branchées sur l'assistant par `outils`. Chaque réponse porte l'en-tête X-Temps-Ms (durée de traitement).
Lancer : uvicorn api.main:app --port 8000   puis http://localhost:8000/docs
"""
from __future__ import annotations

import logging
import time
from collections import defaultdict, deque
from collections.abc import Callable
from contextlib import asynccontextmanager
from typing import Any, Literal

import numpy as np
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from api import assistant, service
from api import schemas as s
from api.securite import creer_jeton, duree_s, exiger, verifier

log = logging.getLogger("api")
VERSION = "0.3.0"


def charger_tout(app: FastAPI) -> None:
    """Chargeur par défaut (tests) : aucun backend. L'application réelle utilise BackendSpark.demarrer."""
    app.state.modeles = {}


def creer_app(chargeur: Callable[[FastAPI], None] = charger_tout,
              outils: dict[str, Callable[[Any], Any]] | None = None,
              catalogue: Callable[[], dict] | None = None) -> FastAPI:
    """outils : nom d'outil de l'assistant → fonction qui prend la demande validée et rend le résultat du modèle ;
    catalogue : stations, barrages et périodes disponibles (pour proposer les choix à l'utilisateur)."""

    @asynccontextmanager
    async def cycle_de_vie(app: FastAPI):
        chargeur(app)              # une seule fois au démarrage, jamais à chaque requête
        yield

    app = FastAPI(title="Fellah360 · HydroTwin — API (backend Spark)", version=VERSION, lifespan=cycle_de_vie,
                  description="Prévisions M2 (débit, crue) et M4 (barrages) calculées par Spark. "
                              "Obtenir un jeton avec POST /token, puis « Authorize » (Bearer).")
    app.state.durees = defaultdict(lambda: deque(maxlen=5000))
    app.state.modeles = {}
    app.state.backend = None

    # --- latence de chaque requête ------------------------------------------------------------------------------
    @app.middleware("http")
    async def mesurer(request: Request, suite):
        debut = time.perf_counter()
        reponse = await suite(request)
        ms = (time.perf_counter() - debut) * 1000
        route = request.scope.get("route")
        app.state.durees[f"{request.method} {getattr(route, 'path', request.url.path)}"].append(ms)
        reponse.headers["X-Temps-Ms"] = f"{ms:.1f}"
        log.info("%s %s → %s (%.1f ms)", request.method, request.url.path, reponse.status_code, ms)
        return reponse

    # --- erreurs : toujours un message clair ----------------------------------------------------------------------
    @app.exception_handler(RequestValidationError)
    async def demande_invalide(request: Request, exc: RequestValidationError):
        details = [{"champ": ".".join(str(x) for x in e["loc"][1:]) or "corps", "message": e["msg"],
                    **({"recu": e["input"]} if e.get("type") != "missing" else {})} for e in exc.errors()]
        return JSONResponse(status_code=422, content=jsonable_encoder({"erreur": "demande invalide",
                                                                       "details": details}))

    @app.exception_handler(service.Introuvable)
    async def introuvable(request: Request, exc: service.Introuvable):
        return JSONResponse(status_code=422, content={"erreur": "donnée introuvable", "details": str(exc)})

    @app.exception_handler(service.Indisponible)
    async def indisponible(request: Request, exc: service.Indisponible):
        return JSONResponse(status_code=503, content={"erreur": "service indisponible", "details": str(exc)})

    # --- points d'accès ---------------------------------------------------------------------------------------------
    @app.get("/health", tags=["service"])
    def sante() -> dict:
        charges = {cle: (f"{m.nom} v{m.version}" if (m := app.state.modeles.get(cle)) else None)
                   for cle in service.NOMS}
        return {"statut": "ok" if all(charges.values()) else "degrade", "version": VERSION, "modeles": charges}

    @app.post("/token", response_model=s.Jeton, tags=["authentification"])
    def jeton(c: s.Connexion) -> dict:
        role = verifier(c.utilisateur, c.mot_de_passe)
        if role is None:
            raise HTTPException(401, "identifiant ou mot de passe incorrect", headers={"WWW-Authenticate": "Bearer"})
        return {"access_token": creer_jeton(c.utilisateur, role), "role": role, "expire_dans_s": duree_s()}

    @app.get("/metriques", tags=["service"], dependencies=[Depends(exiger("admin"))])
    def metriques() -> dict:
        return {route: {"n": len(d), "p50_ms": round(float(np.percentile(d, 50)), 1),
                        "p95_ms": round(float(np.percentile(d, 95)), 1), "max_ms": round(max(d), 1)}
                for route, d in sorted(app.state.durees.items()) if d}

    # --- prévisions et résultats : servis par le backend Spark (503 tant qu'il n'est pas démarré) --------------------
    tous = Depends(exiger("agriculteur", "conseiller", "admin"))

    def backend():
        b = app.state.backend
        if b is None:
            raise service.Indisponible("prévisions indisponibles : backend Spark non démarré")
        return b

    @app.get("/stations", tags=["référentiel"], dependencies=[tous])
    def stations() -> dict:
        return (catalogue or sans_catalogue)()

    @app.post("/predict/debit", response_model=s.ReponseDebit, tags=["prévisions"], dependencies=[tous])
    def predire_debit(d: s.DemandeDebit) -> dict:
        return backend().predire_debit(d)

    @app.post("/predict/barrages", response_model=s.ReponseBarrage, tags=["prévisions"], dependencies=[tous])
    def predire_barrage(d: s.DemandeBarrage) -> dict:
        return backend().predire_barrage(d)

    # une série en UN calcul Spark (graphiques de l'appli mobile) au lieu d'une requête par jour
    @app.post("/predict/debit/serie", response_model=list[s.ReponseDebit], tags=["prévisions"], dependencies=[tous])
    def serie_debit(d: s.DemandeSerieDebit) -> list:
        return backend().serie_debit(d)

    @app.post("/predict/barrages/serie", response_model=list[s.ReponseBarrage], tags=["prévisions"],
              dependencies=[tous])
    def serie_barrage(d: s.DemandeSerieBarrage) -> list:
        return backend().serie_barrage(d)

    @app.get("/alertes", response_model=list[s.Alerte], tags=["flux"], dependencies=[tous])
    def alertes(limite: int = Query(50, ge=1, le=500),
                niveau: Literal["vigilance", "critique"] | None = None) -> list:
        return backend().alertes(limite, niveau)

    @app.get("/flux", response_model=s.EtatFlux, tags=["flux"], dependencies=[tous])
    def flux() -> dict:
        return backend().flux()

    @app.get("/previsions", response_model=list[s.Prevision], tags=["flux"], dependencies=[tous])
    def previsions(modele: Literal["M2", "M4"], lieu: str = Query(min_length=1, max_length=40),
                   limite: int = Query(120, ge=1, le=2000)) -> list:
        return backend().previsions(modele, lieu, limite)

    @app.get("/agregats/{table}", tags=["gold"], dependencies=[tous])
    def agregats(table: Literal["crues_annuelles", "debits_mensuels", "barrages_saisons"],
                 lieu: str | None = Query(None, max_length=40)) -> list[dict]:
        return backend().agregats(table, lieu)

    @app.get("/modeles", response_model=list[s.ModeleCharge], tags=["service"], dependencies=[tous])
    def modeles() -> list:
        if app.state.backend:
            app.state.backend.actualiser()               # nouveau champion pris sans redémarrage
        metriques = app.state.backend.metriques() if app.state.backend else {}
        return [{"nom": m.nom, "version": m.version, "charge_le": m.charge_le,
                 "execution": getattr(m, "run_id", None),
                 "porte_qualite": (getattr(m, "tags", None) or {}).get("porte_qualite"),
                 **{k: {c: v for c, v in metriques.get(cle, {}).get(k, {}).items()
                        if k == "metriques" or not str(v).startswith("[")}
                    for k in ("metriques", "params")}}
                for cle, m in app.state.modeles.items()]

    # --- assistant (LLM) : chaque outil est une prévision du backend, avec la même validation -------------------------
    def sans_catalogue() -> dict:
        raise service.Indisponible("données indisponibles : backend Spark non démarré")

    app.include_router(assistant.creer_routeur(outils or {}, catalogue=catalogue or sans_catalogue))
    return app


def creer_app_spark() -> FastAPI:
    """L'API réelle : le backend Spark démarre avec l'application (SparkSession, modèles @champion)."""
    from api.backend import BackendSpark
    b = BackendSpark()
    return creer_app(chargeur=b.demarrer, outils=b.outils(), catalogue=b.catalogue)


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s : %(message)s")
app = creer_app_spark()
