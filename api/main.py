"""Fellah360 · API de prévision (FastAPI). Phase 6.

Points d'accès :
  GET  /health               public : l'API répond, modèles et données chargés
  POST /token                public : {"utilisateur", "mot_de_passe"} → jeton JWT
  GET  /stations             stations, barrages, produits et périodes disponibles      (tous les rôles)
  POST /predict/saison       M1 : saison sèche / normale / humide                     (tous les rôles)
  POST /predict/debit        M2 : débit de J+1 et risque de crue                      (tous les rôles)
  POST /predict/rendement    M3 : écart de rendement d'une culture                    (tous les rôles)
  POST /predict/rendement/saison-en-cours   M3, saison en cours : 3 scénarios     (tous les rôles)
  POST /predict/barrages     M4 : réserve d'un barrage à J+7                          (tous les rôles)
  POST /predict/saison/saison-en-cours     M1, saison 2026-2027 à une date de décision (tous les rôles)
  POST /predict/barrages/saison-en-cours   M4, saison 2026-2027 : réserve fin de mois  (tous les rôles)
  GET  /alertes              sécheresse, crue, réserve basse, porte de qualité        (tous les rôles)
  GET  /modeles              champions servis (version, outil, porte de qualité)      (conseiller, admin)
  POST /modeles/recharger    recharge les @champion après une promotion               (admin)
  GET  /explication          ce qui compte pour chaque champion (SHAP)                (admin)
  GET  /metriques            latence par point d'accès (p50, p95)                     (admin)
  GET  /assistant            questions guidées de l'assistant et LLM utilisé          (tous les rôles)
  POST /assistant            discussion : le LLM (OpenRouter) interroge M1 à M4       (tous les rôles)

Chaque réponse de prévision indique le modèle et la version utilisés ; chaque réponse porte l'en-tête
X-Temps-Ms (durée de traitement). Lancer : uvicorn api.main:app --port 8000   puis http://localhost:8000/docs
"""
from __future__ import annotations

import datetime as dt
import logging
import os
import time
from collections import defaultdict, deque
from collections.abc import Callable
from contextlib import asynccontextmanager

import numpy as np
import pandas as pd
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from api import assistant, pourquoi, service
from api import schemas as s
from api.securite import creer_jeton, duree_s, exiger, tous_les_roles, verifier

log = logging.getLogger("api")
VERSION = "0.1.0"
TABLES = {"saison": "m1", "debit": "m2", "rendement": "m3", "barrages": "m4"}   # table de facteurs par modèle


def charger_tout(app: FastAPI) -> None:
    """Champions (registre MLflow) et tables de facteurs. Un échec n'arrête pas l'API : ce modèle répond 503."""
    try:
        app.state.donnees = service.Donnees.lire(os.getenv("API_DONNEES", "data/processed"))
    except Exception as e:  # noqa: BLE001
        log.error("données non chargées : %s", e)
        app.state.donnees = None
    modeles = {}
    for cle, nom in service.NOMS.items():
        try:
            modeles[cle] = service.charger_champion(nom)
        except Exception as e:  # noqa: BLE001
            log.error("champion %s non chargé : %s", nom, e)
    app.state.modeles = modeles


def creer_app(chargeur: Callable[[FastAPI], None] = charger_tout) -> FastAPI:
    @asynccontextmanager
    async def cycle_de_vie(app: FastAPI):
        chargeur(app)              # une seule fois au démarrage, jamais à chaque requête
        yield

    app = FastAPI(title="Fellah360 · HydroTwin — API de prévision", version=VERSION, lifespan=cycle_de_vie,
                  description="Prévisions des modèles champions M1 à M4 (registre MLflow, alias @champion). "
                              "Obtenir un jeton avec POST /token, puis « Authorize » (Bearer).")
    app.state.durees = defaultdict(lambda: deque(maxlen=5000))
    app.state.chargeur = chargeur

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

    def modele(cle: str) -> service.ModeleServi:
        m = app.state.modeles.get(cle)
        if m is None:
            raise HTTPException(503, f"modèle {service.NOMS[cle]} indisponible (voir les journaux de l'API)")
        return m

    def donnees() -> service.Donnees:
        if app.state.donnees is None:
            raise HTTPException(503, "tables de facteurs indisponibles (API_DONNEES, dvc pull)")
        return app.state.donnees

    def predire(fonction, cle: str, x):
        try:
            m = modele(cle)
            r = fonction(m, x)
            ligne = r.pop("_ligne", None) if x is None else x      # « en cours » : la ligne du scénario normal
            if ligne is not None:
                r["pourquoi"] = pourquoi.expliquer(cle, m, ligne, getattr(donnees(), TABLES[cle]))
            return r
        except HTTPException:
            raise
        except Exception as e:
            log.exception("prévision %s en échec", cle)
            raise HTTPException(503, f"prévision {service.NOMS[cle]} impossible : {type(e).__name__}") from e

    # --- points d'accès ---------------------------------------------------------------------------------------------
    @app.get("/health", tags=["service"])
    def sante() -> dict:
        charges = {cle: (f"{m.nom} v{m.version}" if (m := app.state.modeles.get(cle)) else None)
                   for cle in service.NOMS}
        ok = all(charges.values()) and app.state.donnees is not None
        return {"statut": "ok" if ok else "degrade", "version": VERSION, "modeles": charges,
                "donnees": app.state.donnees is not None}

    @app.post("/token", response_model=s.Jeton, tags=["authentification"])
    def jeton(c: s.Connexion) -> dict:
        role = verifier(c.utilisateur, c.mot_de_passe)
        if role is None:
            raise HTTPException(401, "identifiant ou mot de passe incorrect", headers={"WWW-Authenticate": "Bearer"})
        return {"access_token": creer_jeton(c.utilisateur, role), "role": role, "expire_dans_s": duree_s()}

    @app.get("/stations", tags=["référentiel"], dependencies=[Depends(tous_les_roles)])
    def stations() -> dict:
        return donnees().catalogue()

    @app.post("/predict/saison", response_model=s.ReponseSaison, tags=["prévisions"],
              dependencies=[Depends(tous_les_roles)])
    def predict_saison(d: s.DemandeSaison) -> dict:
        return predire(service.prevoir_saison, "saison", donnees().saison(d.station, d.saison, d.date_decision))

    @app.post("/predict/debit", response_model=s.ReponseDebit, tags=["prévisions"],
              dependencies=[Depends(tous_les_roles)])
    def predict_debit(d: s.DemandeDebit) -> dict:
        return predire(service.prevoir_debit, "debit", donnees().debit(d.station, d.date))

    @app.post("/predict/rendement", response_model=s.ReponseRendement, tags=["prévisions"],
              dependencies=[Depends(tous_les_roles)])
    def predict_rendement(d: s.DemandeRendement) -> dict:
        return predire(service.prevoir_rendement, "rendement", donnees().rendement(d.produit, d.saison))

    @app.post("/predict/rendement/saison-en-cours", response_model=s.ReponseRendementEnCours,
              tags=["prévisions"], dependencies=[Depends(tous_les_roles)])
    def predict_rendement_en_cours(d: s.DemandeRendementEnCours) -> dict:
        tables = donnees()
        tables.produit(d.produit)                       # produit inconnu → 422 avant le modèle
        return predire(lambda m, _: service.prevoir_rendement_en_cours(
            m, tables, d.produit, dt.date.today(), d.ecart_surface_pct, d.ecart_n_1), "rendement", None)

    @app.post("/predict/saison/saison-en-cours", response_model=s.ReponseSaisonEnCours,
              tags=["prévisions"], dependencies=[Depends(tous_les_roles)])
    def predict_saison_en_cours(d: s.DemandeSaisonEnCours) -> dict:
        tables = donnees()
        return predire(lambda m, _: service.prevoir_saison_en_cours(
            m, tables, d.station, d.date_decision, dt.date.today()), "saison", None)

    @app.post("/predict/barrages/saison-en-cours", response_model=s.ReponseBarrageEnCours,
              tags=["prévisions"], dependencies=[Depends(tous_les_roles)])
    def predict_barrages_en_cours(d: s.DemandeBarrageEnCours) -> dict:
        tables = donnees()
        from api import projection as pj

        reel = pj.reserves_reelles(tables.m4, d.barrage)
        if reel.empty:
            raise service.Introuvable(f"aucune réserve réelle pour {d.barrage}")
        if pd.Timestamp(pj.fin_du_mois(pj.SAISON, d.mois)) < reel.index.min():
            raise service.Introuvable(f"réserves publiées à partir du {reel.index.min().date()} : choisir un mois "
                                      "postérieur")
        return predire(lambda m, _: service.prevoir_barrage_en_cours(
            m, tables, d.barrage, d.mois, dt.date.today()), "barrages", None)

    @app.post("/predict/barrages", response_model=s.ReponseBarrage, tags=["prévisions"],
              dependencies=[Depends(tous_les_roles)])
    def predict_barrages(d: s.DemandeBarrage) -> dict:
        return predire(service.prevoir_barrage, "barrages", donnees().barrage(d.barrage, d.date))

    @app.get("/alertes", response_model=list[s.Alerte], tags=["alertes"], dependencies=[Depends(tous_les_roles)])
    def alertes() -> list[dict]:
        seuil = float(os.getenv("API_SEUIL_RESERVE_BASSE", "0.2"))
        try:
            return service.alertes(app.state.modeles, app.state.donnees, seuil)
        except Exception as e:
            log.exception("alertes en échec")
            raise HTTPException(503, f"alertes indisponibles : {type(e).__name__}") from e

    @app.get("/modeles", response_model=list[s.ModeleCharge], tags=["modèles"],
             dependencies=[Depends(exiger("conseiller", "admin"))])
    def modeles() -> list[dict]:
        return [{**m.info(), "service": "scoreur H2O" if m.outil == "h2o" else "python", "charge_le": m.charge_le}
                for m in app.state.modeles.values()]

    @app.post("/modeles/recharger", response_model=list[s.ModeleCharge], tags=["modèles"],
              dependencies=[Depends(exiger("admin"))])
    def recharger() -> list[dict]:
        app.state.chargeur(app)
        return modeles()

    @app.get("/explication", response_model=list[s.Explication], tags=["modèles"],
             dependencies=[Depends(exiger("admin"))])
    def explication() -> list[dict]:
        """Ce qui compte pour chaque champion (SHAP sur le jeu de test), calculé par `make shap`."""
        out = []
        for m in app.state.modeles.values():
            e = m.explication
            if e and str(e.get("version")) == m.version:
                champs = {k: e.get(k) for k in ("cible", "methode", "n", "date", "valeur_moyenne", "variables",
                                                 "exemple", "avertissement")}
                out.append({"modele": m.info(), "disponible": True, **champs})
            else:
                out.append({"modele": m.info(), "disponible": False,
                            "message": f"pas encore calculé pour {m.nom} v{m.version} : lancer make shap, "
                                       "puis recharger les modèles"})
        return out

    @app.get("/metriques", tags=["service"], dependencies=[Depends(exiger("admin"))])
    def metriques() -> dict:
        return {route: {"n": len(d), "p50_ms": round(float(np.percentile(d, 50)), 1),
                        "p95_ms": round(float(np.percentile(d, 95)), 1), "max_ms": round(max(d), 1)}
                for route, d in sorted(app.state.durees.items()) if d}

    # --- assistant (LLM) : chaque outil est un point d'accès ci-dessus, avec la même validation ---------------------
    # La phrase « Pourquoi ? » est pour les écrans : le LLM reçoit les mêmes résultats qu'avant.
    def sans_pourquoi(f):
        return lambda d: {k: v for k, v in f(d).items() if k != "pourquoi"}

    app.include_router(assistant.creer_routeur({
        "saison_en_cours": sans_pourquoi(predict_saison_en_cours),
        "saison_passee": sans_pourquoi(predict_saison),
        "crue": sans_pourquoi(predict_debit),
        "barrage_en_cours": predict_barrages_en_cours,
        "barrage_j7": sans_pourquoi(predict_barrages),
        "rendement_en_cours": sans_pourquoi(predict_rendement_en_cours),
        "rendement_passe": sans_pourquoi(predict_rendement),
        "alertes": lambda _: alertes(),
    }, catalogue=lambda: donnees().catalogue()))

    return app


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s : %(message)s")
logging.getLogger("urllib3.connectionpool").setLevel(logging.ERROR)   # téléchargements MLflow en parallèle
app = creer_app()
