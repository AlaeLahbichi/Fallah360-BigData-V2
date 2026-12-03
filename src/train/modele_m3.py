"""Ce qui est commun à tous les modèles M3 (écart de rendement par culture), quel que soit l'outil.

- `MoyenneHistorique`, `Persistance` : les deux références (sans apprentissage automatique).
- `preparer_m3(X, categories)` : types stables pour tous les outils (catégories fixes, le reste en nombres).
- `prevoir(outil, modele, X, categories)` : écart de rendement prévu (points de %), pour tous les outils.
- `Fourchette` : intervalle conforme autour de la prévision (quantiles des erreurs de validation).
- `ModeleM3` : enveloppe MLflow (pyfunc). Sortie : ecart_rendement_pct, ecart_bas, ecart_haut.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from src.train.modele import _Base


def preparer_m3(X: pd.DataFrame, categories: dict[str, list[str]]) -> pd.DataFrame:
    X = X.copy()
    for c in X.columns:
        X[c] = pd.Categorical(X[c].astype(str), categories=categories[c]) if c in categories else X[c].astype(float)
    return X


class MoyenneHistorique:
    """Référence : le rendement de la saison est le rendement moyen du produit (écart prévu = 0)."""

    def fit(self, X=None, y=None):
        return self

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        return np.zeros(len(X))


class Persistance:
    """Référence : même écart que la saison précédente (0 si inconnu)."""

    def fit(self, X=None, y=None):
        return self

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        return X.ecart_n_1.astype(float).fillna(0).to_numpy()


def prevoir(outil: str, modele, X: pd.DataFrame, categories: dict[str, list[str]]) -> np.ndarray:
    if outil == "reference":
        return modele.predict(X)
    if outil == "h2o":
        import h2o

        types = {c: ("enum" if c in categories else "real") for c in X.columns}
        hf = h2o.H2OFrame(X.astype({c: str for c in categories if c in X}), column_types=types)
        return modele.predict(hf).as_data_frame(use_multi_thread=False)["predict"].to_numpy(dtype=float)
    return np.asarray(modele.predict(preparer_m3(X, categories)), dtype=float)


class Fourchette:
    """Intervalle conforme « split » : prévision + quantiles des erreurs (observé − prévu) de la validation.
    Avec niveau 0,8 : bornes aux quantiles 10 % et 90 % des erreurs."""

    def __init__(self, niveau: float = 0.8, borne: float = 100.0):
        self.niveau, self.borne = niveau, borne

    def fit(self, observe: np.ndarray, prevu: np.ndarray):
        e = np.asarray(observe, dtype=float) - np.asarray(prevu, dtype=float)
        a = (1 - self.niveau) / 2
        self.bas_, self.haut_ = float(np.quantile(e, a)), float(np.quantile(e, 1 - a))
        return self

    def predict(self, prevu: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        p = np.asarray(prevu, dtype=float)
        return np.clip(p + self.bas_, -self.borne, self.borne), np.clip(p + self.haut_, -self.borne, self.borne)


class ModeleM3(_Base):
    """Enveloppe MLflow : entrée = facteurs M3, sortie = écart de rendement prévu et sa fourchette."""

    def __init__(self, outil: str, facteurs: list[str], categories: dict[str, list[str]], fourchette: Fourchette):
        self.outil = outil
        self.facteurs = facteurs
        self.categories = categories
        self.fourchette = fourchette            # calibrée sur la validation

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
        p = np.clip(prevoir(self.outil, self._modele, model_input[self.facteurs], self.categories),
                    -self.fourchette.borne, self.fourchette.borne)
        bas, haut = self.fourchette.predict(p)
        return pd.DataFrame({"ecart_rendement_pct": p.round(2), "ecart_bas": bas.round(2),
                             "ecart_haut": haut.round(2)}, index=model_input.index)
