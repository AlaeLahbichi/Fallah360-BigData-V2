"""API (squelette du backend Spark) : santé, authentification (401, 403), erreurs 422 et 503, schémas conformes à
params.yaml. Les prévisions M2 et M4 sont remplacées par de faux outils : ni Spark ni MLflow, ces tests tournent
aussi dans la CI."""
from __future__ import annotations

import time
import typing
from pathlib import Path
from types import SimpleNamespace

import jwt
import pytest
import yaml
from fastapi.testclient import TestClient

from api import schemas
from api.main import creer_app

SECRET = "s" * 40
MDP = {"agriculteur": "mdp-agri", "conseiller": "mdp-conseil", "admin": "mdp-admin"}

# Ce que le backend Spark rend (même forme que les vraies prévisions) : de quoi faire tourner l'assistant.
CATALOGUE = {"debit": {"stations": {"ait_melloul": {"debut": "1970-09-01", "fin": "2026-12-11"}}},
             "barrages": {"barrages": {"lalla_takerkoust": {"debut": "1970-09-01", "fin": "2026-12-11"}}}}


def crue(d):
    return {"modele": {"nom": "m2_debit", "version": "1", "outil": "spark-mllib"}, "station": d.station,
            "date": d.date, "date_prevue": d.date.replace(day=d.date.day + 1), "crue_prevue": "oui",
            "probabilite_crue": 0.8, "debit_m3s": {"q10": 5.0, "q50": 11.0, "q90": 20.0}, "observe": None}


def barrage_j7(d):
    return {"modele": {"nom": "m4_barrages", "version": "1", "outil": "spark-mllib"}, "barrage": d.barrage,
            "capacite_mm3": 50.0, "date": d.date, "date_prevue": d.date, "reserve_j_mm3": 33.0,
            "reserve_j7_mm3": 32.3, "fourchette_mm3": {"bas": 31.0, "haut": 33.5}, "taux_remplissage_j7_pct": 64.6}


def alertes(_):
    return [{"type": "crue", "niveau": "critique", "modele": "M2", "date": "2026-12-12",
             "message": "ait_melloul : crue prévue demain (probabilité 80 %)"}]


OUTILS = {"crue": crue, "barrage_j7": barrage_j7, "alertes": alertes}


def modeles() -> dict:
    return {"debit": SimpleNamespace(nom="m2_debit_spark", version="1"),
            "crue": SimpleNamespace(nom="m2_crue_spark", version="1"),
            "barrages": SimpleNamespace(nom="m4_barrages_spark", version="1")}


def _client(monkeypatch, **kwargs):
    monkeypatch.setenv("API_JWT_SECRET", SECRET)
    for role, mdp in MDP.items():
        monkeypatch.setenv(f"API_MDP_{role.upper()}", mdp)
    return TestClient(creer_app(**kwargs))


@pytest.fixture
def client(monkeypatch):
    def chargeur(app):
        app.state.modeles = modeles()

    with _client(monkeypatch, chargeur=chargeur, outils=OUTILS, catalogue=lambda: CATALOGUE) as c:
        yield c


@pytest.fixture
def client_vide(monkeypatch):
    """L'API telle qu'elle démarre avant le backend Spark : aucun modèle, aucune donnée."""
    with _client(monkeypatch) as c:
        yield c


def entete(client, role: str = "agriculteur") -> dict:
    r = client.post("/token", json={"utilisateur": role, "mot_de_passe": MDP[role]})
    assert r.status_code == 200 and r.json()["role"] == role
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


# --- santé -----------------------------------------------------------------------------------------------------
def test_sante_publique(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["statut"] == "ok"
    assert r.json()["modeles"] == {"debit": "m2_debit_spark v1", "crue": "m2_crue_spark v1",
                                   "barrages": "m4_barrages_spark v1"}
    assert float(r.headers["X-Temps-Ms"]) >= 0                     # latence mesurée sur chaque réponse


def test_sante_degradee_sans_modeles(client_vide):
    r = client_vide.get("/health").json()
    assert r["statut"] == "degrade" and r["modeles"] == {"debit": None, "crue": None, "barrages": None}


# --- sécurité : 401 et 403 -------------------------------------------------------------------------------------
def test_sans_jeton_401(client):
    r = client.get("/assistant")
    assert r.status_code == 401 and r.headers["WWW-Authenticate"] == "Bearer"


def test_mauvais_mot_de_passe_401(client):
    assert client.post("/token", json={"utilisateur": "admin", "mot_de_passe": "faux"}).status_code == 401
    assert client.post("/token", json={"utilisateur": "inconnu", "mot_de_passe": "x"}).status_code == 401


def test_jeton_falsifie_ou_expire_401(client):
    faux = jwt.encode({"sub": "admin", "role": "admin", "exp": int(time.time()) + 60}, "autre-cle" * 5, "HS256")
    expire = jwt.encode({"sub": "admin", "role": "admin", "exp": int(time.time()) - 1}, SECRET, "HS256")
    for jeton, message in [(faux, "invalide"), (expire, "expiré"), ("abc", "invalide")]:
        r = client.get("/assistant", headers={"Authorization": f"Bearer {jeton}"})
        assert r.status_code == 401 and message in r.json()["detail"]


def test_roles_403(client):
    assert client.get("/metriques", headers=entete(client, "conseiller")).status_code == 403
    m = client.get("/metriques", headers=entete(client, "admin")).json()
    assert "POST /token" in m and m["POST /token"]["p95_ms"] >= 0


def test_sans_cle_de_signature_503(client, monkeypatch):
    monkeypatch.setenv("API_JWT_SECRET", "courte")
    assert client.post("/token", json={"utilisateur": "admin", "mot_de_passe": MDP["admin"]}).status_code == 503


# --- erreurs claires -------------------------------------------------------------------------------------------
def test_demande_invalide_422(client):
    r = client.post("/token", json={"utilisateur": "admin", "mot_de_passe": "x", "en_trop": 1})
    assert r.status_code == 422 and r.json()["details"][0]["champ"] == "en_trop"


def test_assistant_sans_backend_explique_l_indisponibilite(client_vide, monkeypatch):
    from api import assistant

    def refuse(*_a, **_k):
        raise assistant.LLMIndisponible("test")
    monkeypatch.setattr(assistant, "appeler_llm", refuse)
    h = entete(client_vide)
    assert client_vide.get("/assistant", headers=h).json()["questions"] == []
    r = client_vide.post("/assistant", headers=h, json={"action": {"outil": "crue", "parametres": {}}})
    assert r.status_code == 200 and r.json()["source"] == "modele"


def test_series_en_un_appel(client):
    """/predict/*/serie : la série entière en une requête (graphiques de l'appli mobile), bornée à 60 jours."""
    vus = []

    def serie(d):
        vus.append(d)
        return [{**barrage_j7(SimpleNamespace(barrage=d.barrage, date=d.fin)), "groupe": "grand"}]
    client.app.state.backend = SimpleNamespace(serie_barrage=serie)
    h = entete(client)
    r = client.post("/predict/barrages/serie", headers=h, json={"barrage": "lalla_takerkoust", "fin": "2026-12-11"})
    assert r.status_code == 200 and r.json()[0]["reserve_j7_mm3"] == 32.3 and vus[0].jours == 21
    assert client.post("/predict/barrages/serie", headers=h,
                       json={"barrage": "lalla_takerkoust", "fin": "2026-12-11", "jours": 90}).status_code == 422
    client.app.state.backend = None
    assert client.post("/predict/debit/serie", headers=h,
                       json={"station": "ait_melloul", "fin": "2026-12-11"}).status_code == 503


# --- les schémas suivent params.yaml ---------------------------------------------------------------------------
def test_schemas_conformes_a_params():
    p = yaml.safe_load(Path("params.yaml").read_text())
    assert set(typing.get_args(schemas.StationDebit)) == set(p["m2"]["stations"])
    assert set(typing.get_args(schemas.Barrage)) == set(p["silver"]["barrages"]["noms"].values())
    assert set(typing.get_args(schemas.Barrage)) == set(p["nasa_power_tensift"]["stations"])
