"""Phase 8 · tests de la logique d'automatisation (sans cluster, sans Node-RED, sans API)."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from src.flows import commun, ingest_flow, predict_flow, simulate_flow
from src.monitor import derive
from src.simulate import monte_carlo
from src.train import m0

CONF = {"seuil_surveiller": 0.1, "seuil_reentrainer": 0.2}


# --- dérive (PSI) -------------------------------------------------------------------------------------------------
def test_psi_meme_distribution_proche_de_zero():
    rng = np.random.default_rng(0)
    assert derive.psi(rng.normal(size=5000), rng.normal(size=5000)) < 0.02


def test_psi_distribution_decalee_au_dessus_du_seuil():
    rng = np.random.default_rng(0)
    assert derive.psi(rng.normal(size=5000), rng.normal(1.0, 1, size=5000)) > 0.2


def test_psi_trop_peu_de_valeurs():
    assert derive.psi([1.0, 2.0], [1.0]) is None
    assert derive.psi(np.arange(100.0), []) is None


def test_psi_variable_constante():
    assert derive.psi(np.zeros(100), np.zeros(50)) == pytest.approx(0.0)


@pytest.mark.parametrize(("valeur", "attendu"), [(None, "non_mesurable"), (0.05, "stable"), (0.1, "a_surveiller"),
                                                 (0.2, "a_surveiller"), (0.21, "derive")])
def test_statut_seuils(valeur, attendu):
    assert derive.statut(valeur, CONF) == attendu


def test_separer_coupure_par_saison():
    df = pd.DataFrame({"saison": [2020, 2021, 2022, 2023], "x": [1, 2, 3, 4]})
    ref, nou = derive.separer(df, {"temps": "saison"}, 2021)
    assert ref.saison.tolist() == [2020, 2021] and nou.saison.tolist() == [2022, 2023]


def test_separer_memes_mois_et_barrages_reels():
    dates = pd.date_range("2020-01-01", "2024-12-31", freq="D")
    df = pd.DataFrame({"date": dates, "x": 1.0, "source": np.where(dates.year == 2021, "simule", "reel")})
    mconf = {"temps": "date", "meme_mois": True, "reference_reelle": True}
    ref, nou = derive.separer(df, mconf, "2024-10-31")
    assert set(pd.to_datetime(nou.date).dt.month) == {11, 12}
    assert set(pd.to_datetime(ref.date).dt.month) == {11, 12}       # comparé aux mêmes mois
    assert (ref.source == "reel").all()


def test_decaler_simule_une_derive():
    rng = np.random.default_rng(1)
    ref = pd.DataFrame({"x": rng.normal(size=500)})
    nou = pd.DataFrame({"x": rng.normal(size=500)})
    assert derive.psi(ref.x, derive.decaler(nou, ref, ["x"]).x) > 0.2


# --- Monte-Carlo ----------------------------------------------------------------------------------------------------
def test_monte_carlo_identique_a_m0():
    par = pd.DataFrame({"mois": range(1, 13), "p01": 0.1, "p11": 0.5, "k": 0.7, "theta": 8.0})
    mj = m0.jours_restants("11-01")
    attendu, _ = m0.simuler(par, mj, False, 300, np.random.default_rng(42))
    obtenu = monte_carlo.simuler(par.p01, par.p11, par.k, par.theta, mj, False, 300, np.random.default_rng(42))
    np.testing.assert_allclose(obtenu, attendu)


def test_executer_lot_ajoute_le_cumul_observe():
    lot = {"p01": [0.0] * 12, "p11": [0.0] * 12, "k": [1.0] * 12, "theta": [1.0] * 12, "mois_jours": [11] * 30,
           "pluie_hier": False, "n": 10, "graine": 3, "cumul_obs": 42.0}
    np.testing.assert_allclose(monte_carlo.executer_lot(lot), 42.0)      # jamais de pluie : cumul observé seul


def test_manifeste_job_limites():
    sim = {"parallelisme": 4, "image": "fellah360-api:0.2", "cpu": "500m", "memoire": "256Mi"}
    job = simulate_flow.manifeste_job("test", 8, sim)
    spec = job["spec"]
    assert spec["completionMode"] == "Indexed" and spec["completions"] == 8 and spec["parallelism"] == 4
    limites = spec["template"]["spec"]["containers"][0]["resources"]["limits"]
    assert limites == {"cpu": "500m", "memory": "256Mi"}


# --- prévisions et alertes ------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("jour", "attendu"), [(date(2026, 9, 15), "11-01"), (date(2026, 11, 1), "11-01"),
                                               (date(2026, 12, 4), "01-01"), (date(2027, 6, 1), "03-01")])
def test_prochaine_date_decision(jour, attendu):
    assert predict_flow.prochaine_date_decision(jour) == attendu


def test_mois_courant_borne_a_la_saison():
    assert predict_flow.mois_courant(date(2026, 5, 1)) == 9
    assert predict_flow.mois_courant(date(2026, 12, 4)) == 12
    assert predict_flow.mois_courant(date(2027, 10, 1)) == 8


def _reponse(classe: str, taux: float) -> dict:
    return {
        "alertes": [{"type": "crue", "niveau": "alerte", "message": "Aoulouz : débit élevé", "modele": "m2"},
                    {"type": "autre", "niveau": "info", "message": "x : y", "modele": "m2"}],
        "saison": {"agadir": {"modele": {"nom": "m1_saison"}, "date_decision": "01-01",
                              "scenarios": [{"scenario": "normale", "classe_prevue": classe,
                                             "probabilites": {"seche": 0.6}}]}},
        "barrages": {"ybt": {"modele": {"nom": "m4_barrages"}, "date_cible": "décembre",
                             "scenarios": [{"scenario": "normale", "taux_remplissage_pct": taux, "reserve_mm3": 50.0}]}},
    }


def test_alertes_du_jour():
    types = sorted(a["type"] for a in predict_flow.alertes_du_jour(_reponse("seche", 12.0)))
    assert types == ["crue", "reserve_basse", "secheresse"]
    assert [a["type"] for a in predict_flow.alertes_du_jour(_reponse("normale", 60.0))] == ["crue"]


def test_alertes_du_jour_sans_doublon():
    r = _reponse("seche", 60.0)
    r["alertes"].append({"type": "secheresse", "niveau": "alerte", "message": "agadir : saison sèche", "modele": "m1"})
    assert sorted(a["type"] for a in predict_flow.alertes_du_jour(r)) == ["crue", "secheresse"]


def test_cle_alerte_type_et_lieu():
    a = {"type": "crue", "message": "Aoulouz : débit élevé demain"}
    b = {"type": "crue", "message": "Aoulouz : autre texte"}
    assert predict_flow.cle_alerte(a) == predict_flow.cle_alerte(b) == "crue:Aoulouz"


# --- dépôt de fichiers ----------------------------------------------------------------------------------------------
JEU = "pluie-journaliere-du-barrage-y-b-tachfine-1967-2024"


def test_fichiers_deposes(tmp_path):
    (tmp_path / JEU).mkdir()
    (tmp_path / JEU / "a.xlsx").write_text("x")
    (tmp_path / JEU / "notes.txt").write_text("x")
    (tmp_path / JEU / ".~lock.xlsx").write_text("x")
    (tmp_path / "traites" / "x").mkdir(parents=True)
    (tmp_path / "traites" / "x" / "b.xlsx").write_text("x")
    assert [p.name for p in ingest_flow.fichiers_deposes(tmp_path)] == ["a.xlsx"]
    assert ingest_flow.fichiers_deposes(tmp_path / "absent") == []


def test_importer_depot(tmp_path, monkeypatch):
    import logging
    monkeypatch.setattr(ingest_flow, "get_run_logger", lambda: logging.getLogger("test"))
    depot, brut = tmp_path / "depot", tmp_path / "brut"
    (depot / JEU).mkdir(parents=True)
    (depot / JEU / "a.xlsx").write_text("x")
    (depot / "inconnu").mkdir()
    (depot / "inconnu" / "b.xlsx").write_text("x")
    assert ingest_flow.importer_depot.fn(depot, brut) == [f"{JEU}/a.xlsx"]
    assert (brut / JEU / "a.xlsx").exists() and not (depot / JEU / "a.xlsx").exists()
    assert len(list((depot / "traites").glob("*/a.xlsx"))) == 1
    assert (depot / "inconnu" / "b.xlsx").exists()                         # dossier inconnu : laissé en place


# --- événements Node-RED --------------------------------------------------------------------------------------------
def test_envoyer_node_red_injoignable(monkeypatch):
    monkeypatch.setenv("NODERED_URL", "http://127.0.0.1:9/evenement")
    assert commun.envoyer("derive", "alerte", "t", "m", "test") is False


def test_envoyer_niveau_inconnu():
    with pytest.raises(AssertionError):
        commun.envoyer("derive", "grave", "t", "m", "test")
