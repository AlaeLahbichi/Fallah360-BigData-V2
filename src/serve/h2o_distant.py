"""Client du scoreur H2O (api/scoreur_h2o.py) : l'API n'embarque ni Java ni H2O.

Pourquoi : depuis H2O 3.46.0.12, l'export MOJO / POJO est réservé à l'offre payante « H2O-3 Secure » ; on garde donc
le modèle H2O binaire (celui de l'entraînement) dans un conteneur à part qui fait tourner H2O, et l'API lui envoie
les lignes à prédire. Même modèle et mêmes types de colonnes : mêmes prédictions qu'à l'entraînement.
"""
from __future__ import annotations

import math

import httpx
import pandas as pd


def _json(v):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    return v.item() if hasattr(v, "item") else v


class ModeleH2ODistant:
    def __init__(self, url: str, source: str, delai_s: float = 10.0):
        self.url = url.rstrip("/")
        self.source = source                       # models:/<nom>/<version> : le scoreur charge cette version
        self._client = httpx.Client(timeout=delai_s)

    def predict_frame(self, X: pd.DataFrame, types: dict[str, str]) -> pd.DataFrame:
        lignes = [{c: _json(v) for c, v in r.items()} for r in X.to_dict(orient="records")]
        rep = self._client.post(f"{self.url}/predire", json={"source": self.source, "types": types, "lignes": lignes})
        rep.raise_for_status()
        return pd.DataFrame(rep.json()["lignes"], index=X.index)
