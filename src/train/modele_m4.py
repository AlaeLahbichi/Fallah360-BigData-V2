"""Ce qui est commun à tous les modèles M4 (réserve des barrages à J+7), quel que soit l'outil.

- `ReserveInchangee`, `Tendance` : les deux références (sans apprentissage automatique).
- `reserve_prevue(reserve_j, variation, capacite)` : réserve à J+7, bornée entre 0 et la capacité.
- Préparation, prévision et fourchette conforme : les mêmes que M3 (modele_m3.py), sans écrêtage.
- `ModeleM4` : enveloppe MLflow (pyfunc). Sortie : variation_future_7j, reserve_j7, reserve_bas, reserve_haut (Mm³).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from src.train.modele import _Base
from src.train.modele_m3 import Fourchette, prevoir


class ReserveInchangee:
    """Référence du cahier des charges : la réserve dans 7 jours est celle du jour (variation prévue = 0)."""

    def fit(self, X=None, y=None):
        return self

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        return np.zeros(len(X))


class Tendance:
    """Référence : la réserve continue de varier comme sur les 7 derniers jours."""

    def fit(self, X=None, y=None):
        return self

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        return X.variation_7j.astype(float).fillna(0).to_numpy()


def reserve_prevue(reserve_j, variation, capacite) -> np.ndarray:
    return np.clip(np.asarray(reserve_j, dtype=float) + np.asarray(variation, dtype=float), 0,
                   np.asarray(capacite, dtype=float))


class ModeleM4(_Base):
    """Enveloppe MLflow : entrée = facteurs M4 (dont reserve_j et capacite_mm3), sortie = réserve à J+7."""

    def __init__(self, outil: str, facteurs: list[str], categories: dict[str, list[str]], fourchette: Fourchette):
        self.outil = outil
        self.facteurs = facteurs
        self.categories = categories
        self.fourchette = fourchette            # calibrée sur la validation (variation, Mm³)

    def __getstate__(self):
        return {k: v for k, v in self.__dict__.items() if k != "_modele"}

    def load_context(self, context):
        import joblib

        if self.outil == "h2o":
            import h2o

            # garder le serveur déjà connecté (entraînement : 54323) ; sinon h2o.init() irait sur 54321 (Flow)
            if h2o.connection() is None or not h2o.connection().connected:
                h2o.init(verbose=False)
            self._modele = h2o.load_model(context.artifacts["modele"])
        else:
            self._modele = joblib.load(context.artifacts["modele"])

    def predict(self, context, model_input: pd.DataFrame, params=None) -> pd.DataFrame:
        r, cap = model_input.reserve_j, model_input.capacite_mm3
        res = reserve_prevue(r, prevoir(self.outil, self._modele, model_input[self.facteurs], self.categories), cap)
        bas, haut = self.fourchette.predict(res - r.to_numpy(dtype=float))
        return pd.DataFrame({"variation_future_7j": (res - r).round(3), "reserve_j7": res.round(3),
                             "reserve_bas": reserve_prevue(r, bas, cap).round(3),
                             "reserve_haut": reserve_prevue(r, haut, cap).round(3)}, index=model_input.index)
