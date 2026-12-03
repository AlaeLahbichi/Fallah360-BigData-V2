"""Phase 2-3 : ET0, facteurs M1 sans fuite, références, plis par saison, générateur M0, sélection."""
import numpy as np
import pandas as pd
import pytest

from src.features.et0 import et0_fao56
from src.features.m1 import construire, facteurs_a_date, mois_saison
from src.train.m0 import ajuster, jours_restants, simuler
from src.train.modele import CLASSES, RegleCumulNormale, ToujoursNormale, probabilites
from src.train.registre import cle_selection
from src.train.train import plis

CONF_F = {"seuil_jour_pluie_mm": 1.0, "fenetre_recente_j": 30}


def test_et0_exemple_fao56():
    # FAO-56, exemple 18 (Uccle, 6 juillet) : ET0 = 3,9 mm/jour (ici humidité moyenne au lieu de min/max)
    m = pd.DataFrame({"T2M": [16.9], "T2M_MAX": [21.5], "T2M_MIN": [12.3], "RH2M": [73.5], "WS2M": [2.078],
                      "ALLSKY_SFC_SW_DWN": [22.07]}, index=pd.to_datetime(["2001-07-06"]))
    assert 3.6 < et0_fao56(m, 50.80, 100).iloc[0] < 4.2


def test_et0_hargreaves_si_rayonnement_absent():
    m = pd.DataFrame({"T2M": [20.0], "T2M_MAX": [27.0], "T2M_MIN": [13.0], "RH2M": [50.0], "WS2M": [2.0],
                      "ALLSKY_SFC_SW_DWN": [np.nan]}, index=pd.to_datetime(["2001-06-15"]))
    assert 4 < et0_fao56(m, 30.4, 30).iloc[0] < 8


def jours_synthetiques(pluie_par_date: dict) -> pd.DataFrame:
    dates = pd.date_range("2010-09-01", "2011-08-31")
    pluie = pd.Series(0.0, index=dates)
    for d, v in pluie_par_date.items():
        pluie[pd.Timestamp(d)] = v
    return pd.DataFrame({"station": "agadir", "saison": 2010, "date": dates, "pluie_mm": pluie.to_numpy(),
                         "PRECTOTCORR": pluie.to_numpy(), "et0_mm": 3.0, "T2M": 18.0, "RH2M": 60.0})


def test_facteurs_n_utilisent_que_le_passe():
    # 100 mm tombés le jour même de la décision ne doivent pas compter
    j = jours_synthetiques({"2010-10-10": 12.0, "2010-12-01": 100.0})
    f = facteurs_a_date(j, "12-01", CONF_F).iloc[0]
    assert f.cumul_mm == 12.0
    assert f.nb_jours_pluie == 1
    assert f.jours_depuis_pluie == (pd.Timestamp("2010-12-01") - pd.Timestamp("2010-10-10")).days
    assert f.pluie_recente_mm == 0.0
    assert f.et0_mm == pytest.approx(3.0 * 91)
    assert mois_saison("12-01") == 3 and mois_saison("03-01") == 6


def test_normales_calculees_sur_le_train_seulement():
    pluie = pd.concat([
        jours_synthetiques({"2010-10-10": 50.0}),
        jours_synthetiques({"2010-10-10": 500.0}).assign(saison=2020,
                                                         date=lambda d: d.date + pd.DateOffset(years=10)),
    ])
    nasa = pluie[["station", "date", "PRECTOTCORR", "et0_mm", "T2M", "RH2M"]]
    saisons = pd.DataFrame({"station": "agadir", "saison": [2010, 2020], "jeu": ["train", "test"],
                            "complete": True, "classe": ["normale", "seche"]})
    f = construire(pluie[["station", "saison", "date", "pluie_mm"]], nasa, saisons,
                   {"facteurs": CONF_F, "dates_decision": ["12-01"]})
    assert f.set_index("saison").ratio_normale.to_dict() == {2010: 1.0, 2020: 10.0}


def test_references():
    X = pd.DataFrame({"station": ["agadir"] * 6, "mois_saison": [3] * 6, "cumul_mm": [10, 20, 30, 40, 50, 60.0]})
    r = RegleCumulNormale().fit(X)
    p = probabilites("reference", r, pd.DataFrame({"station": ["agadir"] * 3, "mois_saison": [3] * 3,
                                                   "cumul_mm": [5.0, 35.0, 99.0]}))
    assert [CLASSES[i] for i in p.argmax(axis=1)] == ["seche", "normale", "humide"]
    assert (ToujoursNormale().predict_proba(X).argmax(axis=1) == 1).all()


def test_plis_ne_separent_jamais_une_saison():
    saisons = pd.Series([2001, 2001, 2002, 2003, 2003, 2004, 2005, 2006])
    p = plis(saisons, 3)
    for s in saisons.unique():
        assert len(set(p[saisons == s])) == 1
    assert set(p) == {0, 1, 2}


def test_m0_retrouve_les_probabilites_de_transition():
    rng = np.random.default_rng(0)
    dates = pd.date_range("1990-01-01", "2009-12-31")
    etat, vals = False, []
    for _ in dates:  # vraie chaîne : p01 = 0,2 ; p11 = 0,6 ; quantité gamma(k=0,8, θ=10)
        etat = rng.random() < (0.6 if etat else 0.2)
        vals.append(rng.gamma(0.8, 10) + 0.5 if etat else 0.0)
    par = ajuster(pd.DataFrame({"station": "x", "date": dates, "pluie_mm": vals}), 0.5, 15)
    assert par.p01.mean() == pytest.approx(0.2, abs=0.03)
    assert par.p11.mean() == pytest.approx(0.6, abs=0.04)
    _cumul, nb = simuler(par, jours_restants("09-01"), False, 2000, np.random.default_rng(1))
    assert nb.mean() == pytest.approx(365 * 0.2 / (1 - 0.6 + 0.2), rel=0.08)  # jours de pluie attendus


def test_jours_restants():
    assert len(jours_restants("03-01")) == 184
    assert len(jours_restants("09-01")) == 365


def test_selection_privilegie_precision_suffisante():
    df = pd.DataFrame({"execution": ["a", "b", "c"], "precision_seche_validation": [0.3, 0.6, 0.6],
                       "rappel_seche_validation": [1.0, 0.5, 0.7], "f1_macro_validation": [0.2, 0.5, 0.4]})
    assert list(cle_selection(df).execution) == ["c", "b", "a"]
