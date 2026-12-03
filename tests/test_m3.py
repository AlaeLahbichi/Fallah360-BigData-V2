"""Phase 4 · M3 (écart de rendement) : cible sans fuite, produits incomplets, références, fourchette, catégories."""
import numpy as np
import pandas as pd

from src.features.m3 import construire
from src.train.m3 import categories_de
from src.train.modele_m3 import Fourchette, MoyenneHistorique, Persistance, preparer_m3

CONF = {"saisons_completes": 4, "ecretage_pct": 100,
        "type_filiere": {"pluviale": ["Céréales"], "irriguee": ["Agrumes"]},
        "split": {"fin_train": 2011, "fin_validation": 2012, "fin_test": 2013},
        "facteurs": {"utilises": ["filiere", "type_culture", "ecart_surface_pct", "ecart_n_1", "pluie_nationale_mm"],
                     "categoriels": ["filiere", "type_culture"]}}


def production(rendements: dict[str, list[float]]) -> pd.DataFrame:
    lignes = []
    for produit, rdts in rendements.items():
        filiere = "Céréales" if produit == "Blé" else "Agrumes"
        for i, r in enumerate(rdts):
            lignes.append({"filiere": filiere, "produit": produit, "saison": 2010 + i, "surface_ha": 100.0,
                           "production_t": 100.0 * r, "rendement_t_ha": r})
    return pd.DataFrame(lignes)


def test_cible_relative_a_la_moyenne_d_entrainement_seulement():
    prod = production({"Blé": [1.0, 3.0, 2.0, 10.0], "Orange": [20.0, 20.0, 30.0, 10.0]})
    climat = pd.DataFrame(index=pd.Index([2010, 2011, 2012, 2013], name="saison"))
    f = construire(prod, climat, pd.Series({2012: 300.0}), CONF).set_index(["produit", "saison"])
    # moyenne d'entraînement du blé = 2 (saisons 2010-2011) : la saison test à 10 t/ha est écrêtée à +100 %
    assert np.isclose(f.loc[("Blé", 2012), "ecart_rendement_pct"], 0)
    assert np.isclose(f.loc[("Blé", 2013), "ecart_rendement_pct"], 100)
    assert np.isclose(f.loc[("Orange", 2012), "ecart_rendement_pct"], 50)
    # l'écart de la saison passée est bien celui de n−1, jamais celui de la saison prévue
    assert np.isclose(f.loc[("Blé", 2011), "ecart_n_1"], -50) and np.isnan(f.loc[("Blé", 2010), "ecart_n_1"])
    assert f.loc[("Blé", 2010), "type_culture"] == "pluviale" and f.loc[("Orange", 2010), "jeu"] == "train"
    assert f.loc[("Blé", 2012), "pluie_nationale_mm"] == 300 and np.isnan(f.loc[("Blé", 2011), "pluie_nationale_mm"])


def test_produit_incomplet_ecarte():
    prod = production({"Blé": [1.0, 3.0, 2.0, 2.0], "Orange": [20.0, 20.0, 30.0]})
    f = construire(prod, pd.DataFrame(index=pd.Index([2010], name="saison")), pd.Series(dtype=float), CONF)
    assert set(f.produit) == {"Blé"}


def test_references_et_fourchette():
    X = pd.DataFrame({"ecart_n_1": [10.0, np.nan, -30.0]})
    assert (MoyenneHistorique().predict(X) == 0).all()
    assert np.allclose(Persistance().predict(X), [10, 0, -30])
    obs, prevu = np.arange(-50, 51, dtype=float), np.zeros(101)
    f = Fourchette(0.8, 100).fit(obs, prevu)
    bas, haut = f.predict(prevu)
    assert np.isclose(f.bas_, -40) and np.isclose(f.haut_, 40)
    assert np.isclose(((obs >= bas) & (obs <= haut)).mean(), 81 / 101)
    assert f.predict(np.array([90.0]))[1][0] == 100  # bornée à ±100


def test_categories_fixes():
    cats = categories_de(CONF)
    X = preparer_m3(pd.DataFrame({"filiere": ["Agrumes"], "type_culture": ["irriguee"], "x": [1]}), cats)
    assert list(X.filiere.cat.categories) == ["Agrumes", "Céréales"] and X.x.dtype == float
