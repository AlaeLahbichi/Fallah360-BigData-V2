"""Ce qui est commun à tous les modèles M1, quel que soit l'outil qui les a produits.

- `RegleCumulNormale`, `ToujoursNormale` : les deux références (sans apprentissage automatique).
- `probabilites(outil, modele, X)` : probabilités des 3 classes, dans l'ordre CLASSES, pour tous les outils.
- `ModeleM1` : enveloppe MLflow (pyfunc). L'API charge n'importe quel champion de la même façon et reçoit
  toujours les colonnes classe, p_seche, p_normale, p_humide.
"""
from __future__ import annotations

import os

import numpy as np
import pandas as pd

try:
    import mlflow.pyfunc

    _Base = mlflow.pyfunc.PythonModel
except ImportError:  # pragma: no cover
    _Base = object

CLASSES = ["seche", "normale", "humide"]
STATIONS = ["agadir", "ait_melloul", "talaint", "ybt"]


def preparer(X: pd.DataFrame) -> pd.DataFrame:
    """Types stables pour tous les outils : station en catégorie (liste fixe), le reste en nombres."""
    X = X.copy()
    for c in X.columns:
        X[c] = pd.Categorical(X[c].astype(str), categories=STATIONS) if c == "station" else X[c].astype(float)
    return X


class RegleCumulNormale:
    """Référence : le tercile du cumul actuel parmi les cumuls à la même date des saisons d'entraînement."""

    def fit(self, X: pd.DataFrame, y=None):
        q = X.groupby(["station", "mois_saison"], observed=True).cumul_mm.quantile([1 / 3, 2 / 3]).unstack()
        self.seuils_ = {(str(s), int(m)): (r.iloc[0], r.iloc[1]) for (s, m), r in q.iterrows()}
        return self

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        out = np.full((len(X), 3), 1 / 3)
        for i, (s, m, c) in enumerate(zip(X.station.astype(str), X.mois_saison, X.cumul_mm)):
            t = self.seuils_.get((s, int(m)))
            if t is not None and np.isfinite(c):
                k = 0 if c <= t[0] else 2 if c >= t[1] else 1
                out[i] = np.eye(3)[k]
        return out


class ToujoursNormale:
    """Référence : prévoit toujours « normale » (la climatologie)."""

    def fit(self, X=None, y=None):
        return self

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        return np.tile([0.0, 1.0, 0.0], (len(X), 1))


def _reordonner(p: np.ndarray, classes) -> np.ndarray:
    classes = [str(c) for c in classes]
    return np.column_stack([p[:, classes.index(c)] if c in classes else np.zeros(len(p)) for c in CLASSES])


def charger_h2o(chemin: str, source: str | None = None):
    """Modèle H2O d'une enveloppe MLflow.

    - API (variable SCOREUR_H2O_URL) : le modèle reste dans le conteneur « scoreur H2O » (api/scoreur_h2o.py),
      qui garde Java hors de l'image de l'API ; `source` = models:/<nom>/<version> l'identifie ;
    - entraînement et rapports : serveur H2O local."""
    url = os.getenv("SCOREUR_H2O_URL")
    if url and source:
        from src.serve.h2o_distant import ModeleH2ODistant

        return ModeleH2ODistant(url, source)
    import h2o

    # garder le serveur déjà connecté (entraînement : 54323) ; sinon h2o.init() irait sur 54321 (Flow)
    if h2o.connection() is None or not h2o.connection().connected:
        h2o.init(verbose=False)
    return h2o.load_model(chemin)


def predire_h2o(modele, X: pd.DataFrame, types: dict[str, str]) -> pd.DataFrame:
    """Prédiction H2O (tableau de H2O : « predict », puis une probabilité par classe) : dans le serveur H2O local,
    ou par le scoreur H2O (même modèle, mêmes types de colonnes, donc mêmes prédictions)."""
    if hasattr(modele, "predict_frame"):
        return modele.predict_frame(X, types)
    import h2o

    texte = {c: str for c, t in types.items() if t == "enum" and c in X}
    hf = h2o.H2OFrame(X.astype(texte), column_types=types)
    return modele.predict(hf).as_data_frame(use_multi_thread=False)


def probabilites(outil: str, modele, X: pd.DataFrame) -> np.ndarray:
    if outil == "h2o":
        pred = predire_h2o(modele, X, {"station": "enum"})
        return pred[CLASSES].to_numpy(dtype=float)
    X = preparer(X)
    p = modele.predict_proba(X)
    classes = getattr(modele, "classes_", CLASSES)
    return _reordonner(np.asarray(p, dtype=float), classes)


def classes_prevues(p: np.ndarray) -> np.ndarray:
    return np.array(CLASSES)[p.argmax(axis=1)]


class ModeleM1(_Base):
    """Enveloppe MLflow : entrée = facteurs M1, sortie = classe + probabilités."""

    def __init__(self, outil: str, facteurs: list[str]):
        self.outil = outil
        self.facteurs = facteurs

    def __getstate__(self):
        # Le modèle chargé (lié au serveur H2O, ou déjà dans les artefacts) n'est jamais sérialisé avec l'enveloppe.
        return {k: v for k, v in self.__dict__.items() if k != "_modele"}

    def load_context(self, context):
        if self.outil == "h2o":
            self._modele = charger_h2o(context.artifacts["modele"], getattr(context, "source", None))
        else:
            import joblib

            self._modele = joblib.load(context.artifacts["modele"])

    def predict(self, context, model_input: pd.DataFrame, params=None) -> pd.DataFrame:
        p = probabilites(self.outil, self._modele, model_input[self.facteurs])
        out = pd.DataFrame(p, columns=[f"p_{c}" for c in CLASSES], index=model_input.index)
        out.insert(0, "classe", classes_prevues(p))
        return out
