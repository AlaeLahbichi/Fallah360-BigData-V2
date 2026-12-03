"""Phase 4 · M4 (réserve des barrages à J+7) : lecture des fichiers, calage, simulation, facteurs sans fuite, jeux,
références et bornes de la réserve prévue."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.features.m4 import (
    CIBLE,
    caler_prelevements,
    facteurs_barrage,
    jeu_reel,
    lire_fichier_barrages,
    mois_du_fichier,
    simuler,
)
from src.train.modele_m4 import ReserveInchangee, Tendance, reserve_prevue

SIM = {"coef_evaporation_lac": 1.0, "profondeur_moyenne_m": 20, "prelevement_min_rel": 0.0,
       "profil_prelevements": [1.0] * 12, "persistance_bruit": 0.9, "bruit_prelevements": 0.0,
       "reserve_initiale_rel": 0.5, "seuil_economie_rel": 0.4}
SPLIT = {"calage": ["2026-08-01", "2026-08-31"], "validation": ["2026-09-01", "2026-09-30"],
         "test": ["2026-10-01", "2026-10-31"]}
DOSSIER = Path("data/raw/datagov/situation-journaliere-des-barrages-dans-le-bassin-du-tensift")


def test_mois_du_nom_de_fichier():
    assert mois_du_fichier("data_barrages_tensift_aout_2026__0b69e96f.xlsx") == (2026, 8)
    assert mois_du_fichier("Data_Barrages_Tensift_Sept_2026__57580e59.xlsx") == (2026, 9)
    assert mois_du_fichier("Data_Barrages_Tensift_Oct_2026__aae7d44c.xlsx") == (2026, 10)


@pytest.mark.skipif(not DOSSIER.exists(), reason="données data.gov.ma absentes (dvc pull)")
def test_lecture_des_deux_mises_en_page():
    import yaml

    noms = yaml.safe_load(Path("params.yaml").read_text())["m4"]["noms"]
    for f in DOSSIER.glob("*.xlsx"):
        d = lire_fichier_barrages(f, noms)
        assert d.barrage.nunique() == 5 and d.date.dt.day.min() == 1 and d.date.dt.day.max() >= 30
        assert (d.reserve_mm3 <= d.capacite_mm3).all() and (d.reserve_mm3 > 0).all()


def test_calage_sur_aout_seulement():
    dates = pd.date_range("2026-08-01", "2026-09-30")
    r = np.r_[40 - 0.1 * np.arange(31), 30 - 1.0 * np.arange(30)]      # septembre : forte baisse, ignorée
    reel = pd.DataFrame({"barrage": "b", "date": dates, "reserve_mm3": r, "capacite_mm3": 50.0})
    climat = {"b": pd.DataFrame({"et0": 0.0}, index=dates)}
    assert np.isclose(caler_prelevements(reel, climat, SIM, SPLIT["calage"])["b"], 0.1)


def test_simulation_bornee_entre_0_et_la_capacite():
    dates = pd.date_range("2000-01-01", periods=400)
    climat = pd.DataFrame({"et0": 5.0}, index=dates)
    rng = np.random.default_rng(0)
    crue = pd.Series(0.0, index=dates)
    crue.iloc[10] = 1000.0                                        # crue énorme : le barrage déverse
    r = simuler(50.0, 0.5, crue, climat, SIM, rng)
    assert r.max() == 50.0 and r.min() >= 0
    seche = simuler(50.0, 0.5, pd.Series(0.0, index=dates), climat, SIM, rng)
    assert seche.is_monotonic_decreasing and seche.iloc[-1] >= 0
    # sous 40 % de remplissage, les prélèvements diminuent : la baisse ralentit
    baisse = -seche.diff()
    assert baisse[seche < 0.2 * 50].mean() < baisse[seche > 0.45 * 50].mean()


def test_facteurs_sans_fuite_et_jeux():
    dates = pd.date_range("2026-07-01", "2026-10-31")
    r = pd.Series(np.arange(len(dates), dtype=float), index=dates)
    g = pd.DataFrame({"date": dates, "reserve_mm3": r.to_numpy(), "capacite_mm3": 500.0})
    climat = pd.DataFrame({"pluie": 1.0, "et0": 2.0, "t2m": 20.0}, index=pd.date_range("2026-06-01", "2026-10-31"))
    f = facteurs_barrage(g, climat, 7).set_index("date")
    j = pd.Timestamp("2026-08-10")
    assert f.loc[j, "variation_7j"] == 7 and f.loc[j, CIBLE] == 7 and f.loc[j, "reserve_j7"] == r[j] + 7
    assert f.loc[pd.Timestamp("2026-07-01"), "pluie_nasa_30j"] == 30   # cumul avec les jours d'avant la série
    jeu = jeu_reel(pd.Series(pd.to_datetime(["2026-08-24", "2026-08-25", "2026-09-23", "2026-09-24",
                                              "2026-10-24"])), SPLIT, 7)
    assert jeu.tolist()[0] == "train" and pd.isna(jeu.iloc[1]) and jeu.iloc[2] == "validation"
    assert pd.isna(jeu.iloc[3]) and jeu.iloc[4] == "test"


def test_references_et_bornes():
    X = pd.DataFrame({"variation_7j": [-1.0, np.nan, 2.0]})
    assert (ReserveInchangee().predict(X) == 0).all()
    assert np.allclose(Tendance().predict(X), [-1, 0, 2])
    assert np.allclose(reserve_prevue([1.0, 49.0, 20.0], [-3.0, 5.0, 1.5], [50.0, 50.0, 50.0]), [0, 50, 21.5])
