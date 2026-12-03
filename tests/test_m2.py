"""Phase 4 · M2 (pluie → débit) : facteurs sans fuite, cible, références, poids et seuil de décision."""
import numpy as np
import pandas as pd

from src.features.m2 import construire
from src.train.m2 import poids, seuil_optimal
from src.train.modele_m2 import Climatologie, Persistance

CONF = {"stations": ["ait_melloul"], "pluviometres": ["ybt"], "debut": "2000-09-01", "seuil_crue_m3s": 10,
        "split": {"fin_train": 2000, "fin_validation": 2001, "fin_test": 2002},
        "facteurs": {"utilises": ["station", "mois_saison", "debit_j", "debit_j_1", "debit_max_7j",
                                  "pluie_ybt_3j", "pluie_nasa_7j", "cumul_nasa_saison", "bilan_30j"]}}


def donnees(debit: np.ndarray):
    dates = pd.date_range("2000-09-01", periods=len(debit), freq="D")
    d = pd.DataFrame({"station": "ait_melloul", "date": dates, "debit_m3s": debit})
    p = pd.DataFrame({"station": "ybt", "date": dates, "pluie_mm": np.arange(len(dates)) % 5.0})
    n = pd.DataFrame({"station": "ait_melloul", "date": dates, "PRECTOTCORR": 1.0, "et0_mm": 3.0, "T2M": 20.0,
                      "RH2M": 50.0})
    return d, p, n


def test_cible_est_le_lendemain_et_facteurs_sans_fuite():
    debit = np.random.default_rng(0).gamma(0.5, 4, 400)
    d, p, n = donnees(debit)
    f = construire(d, p, n, CONF)
    assert np.allclose(f.debit_j1.to_numpy(), debit[1:len(f) + 1])
    assert set(f.crue) <= {"oui", "non"} and ((f.debit_j1 >= 10) == (f.crue == "oui")).all()
    # changer le débit du jour 100 ne change aucun facteur des jours précédents (seulement leur cible)
    debit2 = debit.copy()
    debit2[100] = 999
    f2 = construire(donnees(debit2)[0], p, n, CONF)
    avant = f.date < pd.Timestamp("2000-09-01") + pd.Timedelta(days=100)
    facteurs = [c for c in CONF["facteurs"]["utilises"] if c != "station"]
    pd.testing.assert_frame_equal(f.loc[avant, facteurs], f2.loc[avant, facteurs])
    assert f2.loc[f2.date == pd.Timestamp("2000-09-01") + pd.Timedelta(days=99), "crue"].item() == "oui"


def test_references():
    X = pd.DataFrame({"station": ["ait_melloul"] * 4, "mois_saison": [3, 3, 4, 4], "debit_j": [0, 10, 20, 5.0]})
    p = Persistance(10).fit().predict_proba_crue(X)
    assert np.allclose(p, [0, 0.5, 1, 0.25])  # 0,5 exactement au seuil : crue aujourd'hui → crue demain
    c = Climatologie().fit(X, pd.Series(["non", "oui", "oui", "oui"])).predict_proba_crue(X)
    assert np.allclose(c, [0.5, 0.5, 1, 1])


def test_poids_equilibres_et_seuil():
    y = pd.Series(["oui"] * 2 + ["non"] * 98)
    w = poids(y, True)
    assert np.isclose(w[y == "oui"].sum(), w[y == "non"].sum())
    assert (poids(y, False) == 1).all()
    vrai = np.array([0, 0, 0, 1, 1])
    assert 0.3 < seuil_optimal(vrai, np.array([0.1, 0.2, 0.3, 0.8, 0.9])) <= 0.8
