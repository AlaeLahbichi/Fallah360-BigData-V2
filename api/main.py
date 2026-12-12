"""Fellah360 · HydroTwin — API (backend Spark).

Points d'accès :
  GET  /health        public : l'API répond, état des modèles M2 et M4
  POST /token         public : {"utilisateur", "mot_de_passe"} → jeton JWT
  GET  /stations      stations, barrages et périodes disponibles                   (tous les rôles)
  POST /predict/debit     M2 : débit de J+1 et risque de crue                       (tous les rôles)
  POST /predict/barrages  M4 : réserve d'un barrage à J+7                           (tous les rôles)
  GET  /alertes       crues et réserves basses prévues                             (tous les rôles)
  GET  /modeles       modèles servis (registre MLflow)                             (conseiller, admin)
  GET  /metriques     latence par point d'accès (p50, p95)                         (admin)
  GET  /assistant     questions guidées de l'assistant et LLM utilisé              (tous les rôles)
  POST /assistant     discussion : le LLM (OpenRouter) interroge les modèles       (tous les rôles)

Étape 9 : les prévisions M2 (débit de demain, crue) et M4 (réserve des barrages à J+7), les tables gold et les
alertes sont servies par Spark (Spark SQL sur Delta Lake, modèles MLlib du registre MLflow), puis branchées sur
l'assistant par `outils`. Chaque réponse porte l'en-tête X-Temps-Ms (durée de traitement).
Lancer : uvicorn api.main:app --port 8000   puis http://localhost:8000/docs
"""
from __future__ import annotations

import logging
import time
from collections import defaultdict, deque
from collections.abc import Callable
from contextlib import asynccontextmanager
from typing import Any

import numpy as np
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from api import assistant, service
from api import schemas as s
from api.securite import creer_jeton, duree_s, exiger, verifier

log = logging.getLogger("api")
VERSION = "0.2.0"


def charger_tout(app: FastAPI) -> None:
    """Au démarrage : les modèles servis. Rien encore avant l'étape 9 (modèles MLlib, backend Spark)."""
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

    # --- prévisions : contrat fixé, servi par Spark à l'étape 9 (503 d'ici là) ------------------------------------------
    tous = Depends(exiger("agriculteur", "conseiller", "admin"))

    def pas_encore() -> None:
        raise service.Indisponible("prévisions pas encore disponibles (backend Spark : étape 9)")

    @app.get("/stations", tags=["référentiel"], dependencies=[tous])
    def stations() -> dict:
        return (catalogue or sans_catalogue)()

    @app.post("/predict/debit", response_model=s.ReponseDebit, tags=["prévisions"], dependencies=[tous])
    def predire_debit(d: s.DemandeDebit) -> dict:
        pas_encore()

    @app.post("/predict/barrages", response_model=s.ReponseBarrage, tags=["prévisions"], dependencies=[tous])
    def predire_barrage(d: s.DemandeBarrage) -> dict:
        pas_encore()

    @app.get("/alertes", response_model=list[s.Alerte], tags=["prévisions"], dependencies=[tous])
    def alertes() -> list:
        pas_encore()

    @app.get("/modeles", response_model=list[s.ModeleCharge], tags=["service"],
             dependencies=[Depends(exiger("conseiller", "admin"))])
    def modeles() -> list:
        return [{"nom": m.nom, "version": m.version, "charge_le": m.charge_le} for m in app.state.modeles.values()]

    # --- assistant (LLM) : chaque outil est une prévision du backend, avec la même validation -------------------------
    def sans_catalogue() -> dict:
        raise service.Indisponible("données pas encore disponibles (backend Spark : étape 9)")

    app.include_router(assistant.creer_routeur(outils or {}, catalogue=catalogue or sans_catalogue))
    return app


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s : %(message)s")
app = creer_app()
