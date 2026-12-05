"""Phase 6 · API : cas normaux, erreurs (422, 503) et sécurité (401, 403), avec de faux modèles et de petites tables
(ni MLflow ni données : ces tests tournent aussi dans la CI). L'égalité avec les vrais modèles est vérifiée par
tests/test_api_integration.py (API en marche)."""
from __future__ import annotations

import datetime as dt
import time
import typing
from pathlib import Path

import jwt
import numpy as np
import pandas as pd
import pytest
import yaml
from fastapi.testclient import TestClient

from api import schemas
from api.main import creer_app
from api.service import Donnees, ModeleServi

SECRET = "s" * 40
MDP = {"agriculteur": "mdp-agri", "conseiller": "mdp-conseil", "admin": "mdp-admin"}


class Faux:
    """Enveloppe factice : même sortie que les vraies enveloppes MLflow."""

    def __init__(self, sortie: dict):
        self.sortie = sortie

    def predict(self, context, X: pd.DataFrame) -> pd.DataFrame:
        return pd.DataFrame([self.sortie] * len(X), index=X.index)


def donnees() -> Donnees:
    m1 = pd.DataFrame({"station": ["agadir"], "saison": [2022], "date_decision": ["01-01"], "classe": ["seche"],
                       "cumul_mm": [80.0]})
    m2 = pd.DataFrame({"station": ["ait_melloul"], "date": [pd.Timestamp("2023-02-10")], "debit_j": [1.0],
                       "debit_j1": [12.5], "crue": ["oui"]})
    m3 = pd.DataFrame({"produit": ["Blé tendre"], "saison": [2021], "filiere": ["Céréales"],
                       "type_culture": ["pluviale"], "ecart_rendement_pct": [-40.56], "rendement_t_ha": [1.18]})
    m4 = pd.DataFrame({"barrage": ["lalla_takerkoust"], "date": [pd.Timestamp("2026-10-10")], "source": ["reel"],
                       "groupe": ["grand"], "capacite_mm3": [50.0], "reserve_j": [33.0], "reserve_j7": [32.3]})
    return Donnees(m1, m2, m3, m4)


def modeles() -> dict[str, ModeleServi]:
    def m(nom, outil, sortie, porte=None):
        return ModeleServi(nom, "3", outil, f"{outil}-300", porte, Faux(sortie))

    return {
        "saison": m("m1_saison", "flaml", {"classe": "seche", "p_seche": 0.61, "p_normale": 0.3, "p_humide": 0.09}),
        "debit": m("m2_debit", "h2o", {"crue": "oui", "p_crue": 0.8, "debit_q10": 5.0, "debit_q50": 11.0,
                                       "debit_q90": 20.0}),
        "rendement": m("m3_rendement", "flaml", {"ecart_rendement_pct": -12.06, "ecart_bas": -48.97,
                                                 "ecart_haut": 26.45}, porte="échec : écart entre groupes 0.31 > 0.15"),
        "barrages": m("m4_barrages", "h2o", {"variation_future_7j": -1.5, "reserve_j7": 8.0, "reserve_bas": 7.0,
                                             "reserve_haut": 9.0}),
    }


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("API_JWT_SECRET", SECRET)
    for role, mdp in MDP.items():
        monkeypatch.setenv(f"API_MDP_{role.upper()}", mdp)

    def chargeur(app):
        app.state.modeles, app.state.donnees = modeles(), donnees()

    with TestClient(creer_app(chargeur)) as c:
        yield c


def entete(client, role: str = "agriculteur") -> dict:
    r = client.post("/token", json={"utilisateur": role, "mot_de_passe": MDP[role]})
    assert r.status_code == 200 and r.json()["role"] == role
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


# --- cas normaux -----------------------------------------------------------------------------------------------
def test_sante_publique(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["statut"] == "ok"
    assert r.json()["modeles"]["barrages"] == "m4_barrages v3"
    assert float(r.headers["X-Temps-Ms"]) >= 0                     # latence mesurée sur chaque réponse


def test_prevision_saison(client):
    r = client.post("/predict/saison", headers=entete(client),
                    json={"station": "agadir", "saison": 2022, "date_decision": "01-01"})
    assert r.status_code == 200
    j = r.json()
    assert j["classe_prevue"] == "seche" and j["probabilites"]["seche"] == 0.61 and j["classe_observee"] == "seche"
    assert j["modele"] == {"nom": "m1_saison", "version": "3", "outil": "flaml", "execution": "flaml-300",
                           "porte_qualite": None}


def test_prevision_debit(client):
    j = client.post("/predict/debit", headers=entete(client), json={"station": "ait_melloul",
                                                                    "date": "2023-02-10"}).json()
    assert j["date_prevue"] == "2023-02-11" and j["crue_prevue"] == "oui"
    assert j["debit_m3s"] == {"q10": 5.0, "q50": 11.0, "q90": 20.0} and j["observe"]["debit_m3s"] == 12.5


def test_prevision_rendement_sans_tenir_compte_de_la_casse(client):
    j = client.post("/predict/rendement", headers=entete(client), json={"produit": "blé TENDRE",
                                                                        "saison": 2021}).json()
    assert j["produit"] == "Blé tendre" and j["fourchette_pct"] == {"bas": -48.97, "haut": 26.45}
    assert j["modele"]["porte_qualite"].startswith("échec")


def test_rendement_saison_en_cours_trois_scenarios(client, monkeypatch):
    monkeypatch.setenv("API_NASA_POWER", "0")                       # pas de réseau : climat = scénario seul
    j = client.post("/predict/rendement/saison-en-cours", headers=entete(client),
                    json={"produit": "blé tendre", "ecart_surface_pct": 10}).json()
    aujourdhui = dt.date.today()
    assert j["saison"] == aujourdhui.year - (aujourdhui.month < 9) and j["derniere_saison_connue"] == 2021
    assert [x["scenario"] for x in j["scenarios"]] == ["seche", "normale", "humide"]
    assert j["climat"]["source"].startswith("aucune") and j["climat"]["pluie_observee_mm"] is None
    assert j["hypotheses"] == {"ecart_surface_pct": 10.0, "ecart_n_1": None}
    assert j["rendement_moyen_t_ha"] == round(1.18 / (1 - 0.4056), 3)
    assert j["scenarios"][1]["rendement_t_ha"] == round(j["rendement_moyen_t_ha"] * (1 - 0.1206), 3)


def test_saison_en_cours_pluie_observee_et_scenario():
    from api import saison_en_cours as sc

    m3 = pd.DataFrame({"produit": ["Orge"] * 3, "saison": [2018, 2019, 2020], "filiere": ["Céréales"] * 3,
                       "type_culture": ["pluviale"] * 3, "pluie_nasa_automne": [10.0, 50.0, 90.0],
                       "pluie_nasa_hiver": [20.0, 60.0, 100.0], "pluie_nasa_printemps": [0.0, 30.0, 60.0],
                       "et0_saison": [1000.0, 1100.0, 1200.0], "pluie_agadir_saison": [100.0, 200.0, 300.0]})
    obs = pd.Series(1.0, index=pd.date_range("2026-09-01", "2026-11-30"))         # automne : 91 mm observés
    x, total = sc.facteurs(m3, m3, 2026, "normale", obs)
    assert x.pluie_nasa_automne[0] == 91.0 and x.pluie_nasa_hiver[0] == 60.0 and total == 91 + 60 + 30
    assert x.pluie_agadir_saison[0] == 200.0 + 41.0                       # décalée de l'écart au scénario
    assert x.bilan_saison[0] == total - 1100.0 and np.isnan(x.ecart_n_1[0]) and x.ecart_surface_pct[0] == 0
    sec, _ = sc.facteurs(m3, m3, 2026, "seche", None)
    assert sec.pluie_nasa_hiver[0] < 60 and sec.et0_saison[0] > 1100      # sec = peu de pluie, plus de chaleur
    assert sc.saison_courante(dt.date(2027, 3, 1)) == 2026 and sc.saison_courante(dt.date(2026, 9, 1)) == 2026
    assert len(sc.jours_de(2026, "hiver")) == 90


# --- saison 2026-2027 à un mois choisi (M1, M4) : années analogues -------------------------------------------------
def meteo_synthetique(dossier: Path, points, fin: str = "2026-11-30") -> None:
    """Pluie tous les 3 jours, d'autant plus forte que (année de septembre) % 5 est grand : années bien rangées."""
    dossier.mkdir(parents=True, exist_ok=True)
    jours = pd.date_range("2000-01-01", fin)
    saison = jours.year - (jours.month < 9)
    pluie = np.where(np.arange(len(jours)) % 3 == 0, (saison % 5 + 1) * 2.0, 0.0)
    df = pd.DataFrame({"date": jours.strftime("%Y-%m-%d"), "PRECTOTCORR": pluie, "T2M": 18.0, "T2M_MAX": 24.0,
                       "T2M_MIN": 12.0, "RH2M": 60.0, "WS2M": 2.0, "ALLSKY_SFC_SW_DWN": 15.0})
    for p in points:
        df.to_csv(dossier / f"{p}.csv", index=False)


@pytest.fixture
def projection(tmp_path, monkeypatch):
    from api import projection as pj

    monkeypatch.setenv("API_NASA_POWER", "0")
    monkeypatch.setenv("API_DONNEES_BRUTES", str(tmp_path))
    meteo_synthetique(tmp_path / "nasa_power", pj.POINTS_M1)
    meteo_synthetique(tmp_path / "nasa_power_tensift", pj.POINTS_M4, fin="2026-10-31")
    pj.historique.cache_clear()
    pj._live.clear()
    pj._etalonnage.clear()
    yield pj
    pj.historique.cache_clear()


def test_annee_analogue_suit_le_scenario(projection):
    pj = projection
    meteo, source = pj.meteo_observee("nasa_power", pj.POINTS_M1, dt.date(2026, 12, 3))
    assert source == "historique NASA POWER" and meteo["agadir"].index.max() == pd.Timestamp("2026-11-30")
    annees = {}
    for nom in pj.SCENARIOS:
        complet, annees[nom] = pj.completer(meteo, pj.historique("nasa_power", tuple(pj.POINTS_M1)),
                                            dt.date(2027, 2, 28), nom)
        assert complet["agadir"].index.max() == pd.Timestamp("2027-02-28") and complet["agadir"].index.is_unique
    pluie = {nom: a % 5 for nom, a in annees.items()}                       # rang de pluie de l'année analogue
    assert pluie["seche"] <= pluie["normale"] <= pluie["humide"] and pluie["seche"] < pluie["humide"]
    assert pj.completer(meteo, {}, dt.date(2026, 11, 1), "seche") == (meteo, None)   # rien à compléter


def m1_etalonnage() -> pd.DataFrame:
    """Saisons d'entraînement de la table M1 (pour l'étalonnage sol ÷ NASA et les normales)."""
    lignes = [{"station": st, "saison": s, "date_decision": d, "jeu": "train", "complete": True, "classe": "normale",
               "cumul_mm": 50.0, "cumul_nasa_mm": 100.0, "nb_jours_pluie": 10}
              for st in ["agadir", "ybt"] for s in range(2005, 2012) for d in ["11-01", "12-01", "01-01"]]
    return pd.DataFrame(lignes)


def test_saison_en_cours_m1_observe_puis_scenarios(client, projection):
    d = client.app.state.donnees
    client.app.state.donnees = Donnees(m1_etalonnage(), d.m2, d.m3, d.m4)
    h = entete(client)
    j = client.post("/predict/saison/saison-en-cours", headers=h,
                    json={"station": "agadir", "date_decision": "11-01"}).json()
    if dt.date.today() >= dt.date(2026, 12, 1):                           # novembre 2026 déjà observé
        assert j["etat"] == "observe" and [s["scenario"] for s in j["scenarios"]] == ["observe"]
        assert j["climat"]["observe_jusqu_au"] == "2026-10-31" and j["climat"]["pluie_observee_mm"] > 0
    assert j["saison"] == 2026 and j["etalonnage"]["facteur_sol_nasa"] == 0.5
    assert j["scenarios"][0]["classe_prevue"] == "seche" and j["scenarios"][0]["probabilites"]["seche"] == 0.61
    j = client.post("/predict/saison/saison-en-cours", headers=h,
                    json={"station": "agadir", "date_decision": "03-01"}).json()
    assert j["etat"] == "projection" and [s["scenario"] for s in j["scenarios"]] == ["seche", "normale", "humide"]
    cumuls = [s["cumul_nasa_mm"] for s in j["scenarios"]]
    assert cumuls[0] < cumuls[2] and all(s["annee_analogue"] < 2026 for s in j["scenarios"])
    r = client.post("/predict/saison/saison-en-cours", headers=h, json={"station": "agadir", "date_decision": "05-01"})
    assert r.status_code == 422


def test_barrage_en_cours_enchaine_et_reserve_reelle(client, projection):
    d = client.app.state.donnees
    septembre = d.m4.assign(date=dt.date(2026, 9, 25), reserve_j=34.0, reserve_j7=33.5)
    client.app.state.donnees = Donnees(d.m1, d.m2, d.m3, pd.concat([septembre, d.m4]))
    h = entete(client)
    j = client.post("/predict/barrages/saison-en-cours", headers=h,
                    json={"barrage": "lalla_takerkoust", "mois": 1}).json()
    # dernière réserve réelle : reserve_j7 du 10 octobre → 17 octobre ; cible 31 janvier 2027 : 16 pas de 7 jours
    assert j["derniere_reserve"] == {"date": "2026-10-17", "reserve_mm3": 32.3} and j["date_cible"] == "2027-01-31"
    assert j["etat"] == "projection" and [s["scenario"] for s in j["scenarios"]] == ["seche", "normale", "humide"]
    s = j["scenarios"][1]
    assert s["reserve_mm3"] == 8.0 and s["taux_remplissage_pct"] == 16.0              # faux modèle : 8 Mm³ à J+7
    assert s["fourchette_mm3"] == {"bas": round(8 - 16 ** 0.5, 3), "haut": round(8 + 16 ** 0.5, 3)}
    assert s["trajectoire"][0]["date"] == "2026-10-17" and s["trajectoire"][-1]["date"] == "2027-01-31"
    j = client.post("/predict/barrages/saison-en-cours", headers=h,
                    json={"barrage": "lalla_takerkoust", "mois": 9}).json()   # septembre : la réserve réelle
    assert j["etat"] == "observe" and j["scenarios"][0]["scenario"] == "observe"
    assert j["scenarios"][0]["reserve_mm3"] == 34.0                       # 25 septembre (dernier jour publié ≤ 30)
    r = client.post("/predict/barrages/saison-en-cours", headers=h, json={"barrage": "lalla_takerkoust", "mois": 8})
    assert r.status_code == 200 and r.json()["date_cible"] == "2027-08-31"
    for corps in [{"barrage": "lalla_takerkoust", "mois": 13}, {"barrage": "bin_el_ouidane", "mois": 3}]:
        assert client.post("/predict/barrages/saison-en-cours", headers=h, json=corps).status_code == 422
    r = client.post("/predict/barrages/saison-en-cours", headers=h, json={"barrage": "yacoub_el_mansour", "mois": 3})
    assert r.status_code == 422 and "aucune réserve réelle" in r.json()["details"]


def test_prevision_barrage(client):
    j = client.post("/predict/barrages", headers=entete(client), json={"barrage": "lalla_takerkoust",
                                                                       "date": "2026-10-10"}).json()
    assert j["date_prevue"] == "2026-10-17" and j["reserve_j7_mm3"] == 8.0 and j["taux_remplissage_j7_pct"] == 16.0
    assert j["reserve_j7_observee_mm3"] == 32.3


def test_alertes(client):
    types = {a["type"] for a in client.get("/alertes", headers=entete(client)).json()}
    assert types == {"secheresse", "crue", "reserve_basse", "porte_qualite"}      # 16 % < seuil de 20 %


def test_stations(client):
    j = client.get("/stations", headers=entete(client)).json()
    assert j["rendement"]["produits"] == ["Blé tendre"]
    assert j["debit"]["stations"]["ait_melloul"] == {"debut": "2023-02-10", "fin": "2023-02-10"}


# --- erreurs : 422 et 503 --------------------------------------------------------------------------------------
@pytest.mark.parametrize(("chemin", "corps", "champ"), [
    ("/predict/debit", {"station": "casablanca", "date": "2023-02-10"}, "station"),
    ("/predict/debit", {"station": "ait_melloul", "date": "2023-13-45"}, "date"),
    ("/predict/debit", {"station": "ait_melloul"}, "date"),
    ("/predict/saison", {"station": "agadir", "saison": 2022, "date_decision": "05-01"}, "date_decision"),
    ("/predict/barrages", {"barrage": "lalla_takerkoust", "date": "2026-10-10", "pirate": 1}, "pirate"),
])
def test_demande_invalide_422(client, chemin, corps, champ):
    r = client.post(chemin, headers=entete(client), json=corps)
    assert r.status_code == 422 and r.json()["erreur"] == "demande invalide"
    assert champ in [d["champ"] for d in r.json()["details"]]


def test_donnee_introuvable_422_avec_la_periode(client):
    r = client.post("/predict/debit", headers=entete(client), json={"station": "ait_melloul", "date": "2030-01-01"})
    assert r.status_code == 422 and "du 2023-02-10 au 2023-02-10" in r.json()["details"]
    r = client.post("/predict/rendement", headers=entete(client), json={"produit": "Kiwi", "saison": 2021})
    assert r.status_code == 422 and "produit inconnu" in r.json()["details"]
    r = client.post("/predict/rendement/saison-en-cours", headers=entete(client), json={"produit": "Kiwi"})
    assert r.status_code == 422 and "produit inconnu" in r.json()["details"]
    r = client.post("/predict/rendement/saison-en-cours", headers=entete(client),
                    json={"produit": "Orge", "ecart_surface_pct": 900})
    assert r.status_code == 422 and r.json()["details"][0]["champ"] == "ecart_surface_pct"


def test_modele_absent_503(client):
    client.app.state.modeles.pop("debit")
    r = client.post("/predict/debit", headers=entete(client), json={"station": "ait_melloul", "date": "2023-02-10"})
    assert r.status_code == 503 and "m2_debit" in r.json()["detail"]
    assert client.get("/health").json()["statut"] == "degrade"


# --- sécurité : 401 et 403 -------------------------------------------------------------------------------------
def test_sans_jeton_401(client):
    r = client.post("/predict/saison", json={"station": "agadir", "saison": 2022, "date_decision": "01-01"})
    assert r.status_code == 401 and r.headers["WWW-Authenticate"] == "Bearer"


def test_mauvais_mot_de_passe_401(client):
    assert client.post("/token", json={"utilisateur": "admin", "mot_de_passe": "faux"}).status_code == 401
    assert client.post("/token", json={"utilisateur": "inconnu", "mot_de_passe": "x"}).status_code == 401


def test_jeton_falsifie_ou_expire_401(client):
    faux = jwt.encode({"sub": "admin", "role": "admin", "exp": int(time.time()) + 60}, "autre-cle" * 5, "HS256")
    expire = jwt.encode({"sub": "admin", "role": "admin", "exp": int(time.time()) - 1}, SECRET, "HS256")
    for jeton, message in [(faux, "invalide"), (expire, "expiré"), ("abc", "invalide")]:
        r = client.get("/stations", headers={"Authorization": f"Bearer {jeton}"})
        assert r.status_code == 401 and message in r.json()["detail"]


def test_roles_403(client):
    assert client.get("/modeles", headers=entete(client, "agriculteur")).status_code == 403
    assert client.get("/modeles", headers=entete(client, "conseiller")).status_code == 200
    assert client.post("/modeles/recharger", headers=entete(client, "conseiller")).status_code == 403
    assert client.get("/metriques", headers=entete(client, "conseiller")).status_code == 403
    m = client.get("/metriques", headers=entete(client, "admin")).json()
    assert "POST /token" in m and m["POST /token"]["p95_ms"] >= 0


def test_recharger_admin(client):
    r = client.post("/modeles/recharger", headers=entete(client, "admin"))
    assert r.status_code == 200 and {m["service"] for m in r.json()} == {"python", "scoreur H2O"}


def test_explication_reservee_admin_et_liee_a_la_version(client):
    shap = {"version": "3", "cible": {"nom": "p_crue", "libelle": "Probabilité de crue", "unite": "pts"},
            "methode": "SHAP", "n": 200, "date": "2026-12-05", "valeur_moyenne": 6.0,
            "variables": [{"nom": "debit_j", "libelle": "Débit du jour", "importance": 3.2, "part_pct": 32.0,
                           "sens": "hausse"}],
            "exemple": {"description": "ait_melloul", "valeur_moyenne": 6.0, "valeur_prevue": 80.0,
                        "contributions": [{"nom": "debit_j", "libelle": "Débit du jour", "valeur": 358.0,
                                           "contribution": 74.0}]},
            "avertissement": "pas une cause"}
    client.app.state.modeles["debit"].explication = shap
    client.app.state.modeles["saison"].explication = {**shap, "version": "2"}    # ancienne version : ignorée
    for role in ("agriculteur", "conseiller"):
        assert client.get("/explication", headers=entete(client, role)).status_code == 403
    r = {e["modele"]["nom"]: e for e in client.get("/explication", headers=entete(client, "admin")).json()}
    assert r["m2_debit"]["disponible"] and r["m2_debit"]["variables"][0]["sens"] == "hausse"
    assert not r["m1_saison"]["disponible"] and "make shap" in r["m1_saison"]["message"]


def test_resume_shap_additif():
    import numpy as np

    from src.evaluate.explication import resumer
    test = pd.DataFrame({"station": ["agadir", "ybt"], "cumul_mm": [50.0, 300.0], "saison": [2020, 2021],
                         "date_decision": ["01-01", "01-01"]})
    valeurs, base = np.array([[1.0, 20.0], [-0.5, -10.0]]), np.array([30.0, 30.0])
    r, i = resumer("m1", ["station", "cumul_mm"], ["station"], test, valeurs, base)
    assert i == 0 and r["variables"][0]["nom"] == "cumul_mm" and r["variables"][1]["sens"] == "categorie"
    e = r["exemple"]
    assert e["valeur_prevue"] == 51.0 and e["valeur_moyenne"] + sum(c["contribution"] for c in e["contributions"]) == 51.0


def test_sans_cle_de_signature_503(client, monkeypatch):
    monkeypatch.setenv("API_JWT_SECRET", "courte")
    assert client.post("/token", json={"utilisateur": "admin", "mot_de_passe": MDP["admin"]}).status_code == 503


# --- les schémas suivent params.yaml ---------------------------------------------------------------------------
def test_schemas_conformes_a_params():
    p = yaml.safe_load(Path("params.yaml").read_text())
    assert set(typing.get_args(schemas.StationPluie)) == set(p["nasa_power"]["stations"])
    assert set(typing.get_args(schemas.StationDebit)) == set(p["m2"]["stations"])
    assert list(typing.get_args(schemas.DateDecision)) == p["m1"]["dates_decision"]
    assert set(typing.get_args(schemas.Barrage)) == set(p["m4"]["noms"].values())
    from api.saison_en_cours import POINTS_NASA, URL_NASA
    assert POINTS_NASA == {k: (v["lat"], v["lon"]) for k, v in p["nasa_power"]["stations"].items()}
    assert set(POINTS_NASA) == set(p["m3"]["points_nasa"]) and URL_NASA == p["sources"]["nasa_power_api"]
    from api import projection as pj
    assert pj.POINTS_M1 == POINTS_NASA and pj.ALTITUDE_M1 == p["m1"]["facteurs"]["altitude_m"]
    assert pj.POINTS_M4 == {k: (v["lat"], v["lon"]) for k, v in p["nasa_power_tensift"]["stations"].items()}
    assert pj.DATES_M1 == p["m1"]["dates_decision"] and pj.URL_NASA == URL_NASA
    assert (pj.SEUIL_GRAND_MM3, pj.HORIZON_J) == (p["m4"]["seuil_grand_mm3"], p["m4"]["horizon_j"])
    assert pj.FENETRE_RECENTE_J == p["m1"]["facteurs"]["fenetre_recente_j"]
    assert dt.date(2023, 1, 1) == schemas.DemandeDebit(station="talaint", date="2023-01-01").date


def test_pourquoi_additif_et_trie():
    """« Pourquoi ? » : les contributions s'additionnent exactement à prévue − moyenne ; modèle linéaire → effets exacts."""
    import numpy as np
    import pandas as pd

    from api import pourquoi

    fond = pd.DataFrame({"a": [0.0, 1.0, 2.0, 3.0], "b": [10.0, 10.0, 12.0, 8.0], "c": ["x", "y", "x", "y"]})
    x = pd.Series({"a": 4.0, "b": 9.0, "c": "y"})

    def f(X):
        return 3 * X.a.to_numpy() - X.b.to_numpy() + np.where(X.c == "y", 5.0, 0.0)

    phi, moyenne, prevue = pourquoi.contributions(f, x, fond, ["a", "b", "c"])
    assert np.isclose(phi.sum(), prevue - moyenne)
    assert np.allclose(phi, [3 * (4 - 1.5), -(9 - 10), 5 * 0.5])        # linéaire : coefficient × (x − moyenne)
