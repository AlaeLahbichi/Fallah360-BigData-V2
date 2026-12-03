"""Ce qui est commun à tous les modèles M2 (pluie → débit), quel que soit l'outil qui les a produits.

- `Persistance`, `Climatologie` : les deux références (sans apprentissage automatique).
- `proba_crue(outil, modele, X)` : probabilité de crue à J+1, pour tous les outils.
- `QuantilesDebit` : débit de J+1 en quantiles (q10, q50, q90) ; régression quantile LightGBM rendue fiable par
  MAPIE (calibration conforme sur la validation : 80 % des débits observés doivent tomber dans [q10, q90]).
- `ModeleM2` : enveloppe MLflow (pyfunc). Sortie : crue, p_crue, debit_q10, debit_q50, debit_q90.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from src.train.modele import STATIONS, _Base, preparer


class Persistance:
    """Référence « demain = aujourd'hui » : crue demain si crue aujourd'hui.

    Probabilité = debit_j / (2 × seuil), bornée à [0, 1] : elle passe 0,5 exactement au seuil de crue et suit
    le débit du jour (utile pour la PR-AUC, qui classe les jours du plus au moins risqué)."""

    def __init__(self, seuil: float):
        self.seuil = seuil

    def fit(self, X=None, y=None):
        return self

    def predict_proba_crue(self, X: pd.DataFrame) -> np.ndarray:
        return np.clip(X.debit_j.to_numpy(dtype=float) / (2 * self.seuil), 0, 1)


class Climatologie:
    """Référence : fréquence des crues dans le train, par station et par mois."""

    def fit(self, X: pd.DataFrame, y: pd.Series):
        t = pd.DataFrame({"station": X.station.astype(str).to_numpy(), "mois": X.mois_saison.to_numpy(),
                          "crue": (np.asarray(y) == "oui")})
        self.freq_ = t.groupby(["station", "mois"]).crue.mean().to_dict()
        self.defaut_ = float(t.crue.mean())
        return self

    def predict_proba_crue(self, X: pd.DataFrame) -> np.ndarray:
        return np.array([self.freq_.get((str(s), int(m)), self.defaut_)
                         for s, m in zip(X.station.astype(str), X.mois_saison)])


def proba_crue(outil: str, modele, X: pd.DataFrame) -> np.ndarray:
    if outil == "reference":
        return modele.predict_proba_crue(X)
    if outil == "h2o":
        import h2o

        types = {c: ("enum" if c == "station" else "real") for c in X.columns}  # jamais deviné (lignes vides)
        hf = h2o.H2OFrame(X.assign(station=X.station.astype(str)), column_types=types)
        return modele.predict(hf).as_data_frame(use_multi_thread=False)["oui"].to_numpy(dtype=float)
    p = np.asarray(modele.predict_proba(preparer(X)), dtype=float)
    classes = [str(c) for c in getattr(modele, "classes_", ["non", "oui"])]
    return p[:, classes.index("oui")]


def numerique(X: pd.DataFrame) -> pd.DataFrame:
    """Tout en nombres (station → code fixe) : MAPIE travaille sur des tableaux numériques."""
    return X.assign(station=X.station.astype(str).map({s: i for i, s in enumerate(STATIONS)})).astype(float)


class QuantilesDebit:
    """Débit de J+1 en quantiles. La régression se fait sur log(1 + débit) : beaucoup de jours à zéro, quelques
    crues énormes. La calibration conforme (MAPIE) corrige l'intervalle pour qu'il couvre le niveau voulu."""

    def __init__(self, niveau: float = 0.8, graine: int = 42):
        self.niveau, self.graine = niveau, graine

    def fit(self, X: pd.DataFrame, debit: pd.Series, X_cal: pd.DataFrame, debit_cal: pd.Series):
        from lightgbm import LGBMRegressor
        from mapie.regression import ConformalizedQuantileRegressor

        base = LGBMRegressor(objective="quantile", alpha=0.5, n_estimators=300, learning_rate=0.05, num_leaves=31,
                             min_child_samples=20, random_state=self.graine, verbose=-1)
        self.mapie_ = ConformalizedQuantileRegressor(base, confidence_level=self.niveau)
        self.mapie_.fit(numerique(X), np.log1p(debit.to_numpy(dtype=float)))
        self.mapie_.conformalize(numerique(X_cal), np.log1p(debit_cal.to_numpy(dtype=float)))
        return self

    def predict(self, X: pd.DataFrame) -> pd.DataFrame:
        q50, bornes = self.mapie_.predict_interval(numerique(X))
        b = bornes.reshape(len(X), 2, -1)[:, :, 0]
        q = np.clip(np.expm1(np.column_stack([b[:, 0], q50, b[:, 1]])), 0, None)
        q[:, 0] = np.minimum(q[:, 0], q[:, 1])
        q[:, 2] = np.maximum(q[:, 2], q[:, 1])
        return pd.DataFrame(q, columns=["debit_q10", "debit_q50", "debit_q90"], index=X.index)


class ModeleM2(_Base):
    """Enveloppe MLflow : entrée = facteurs M2, sortie = crue (oui/non), p_crue, débit en quantiles."""

    def __init__(self, outil: str, facteurs: list[str], seuil_decision: float, facteurs_quantiles: list[str]):
        self.outil = outil
        self.facteurs = facteurs
        self.seuil_decision = seuil_decision          # choisi sur la validation (meilleur F1 « crue »)
        self.facteurs_quantiles = facteurs_quantiles

    def __getstate__(self):
        return {k: v for k, v in self.__dict__.items() if k not in ("_modele", "_quantiles")}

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
        self._quantiles = joblib.load(context.artifacts["quantiles"])

    def predict(self, context, model_input: pd.DataFrame, params=None) -> pd.DataFrame:
        p = proba_crue(self.outil, self._modele, model_input[self.facteurs])
        out = self._quantiles.predict(model_input[self.facteurs_quantiles])
        out.insert(0, "p_crue", p.round(4))
        out.insert(0, "crue", np.where(p >= self.seuil_decision, "oui", "non"))
        return out
