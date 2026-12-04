"""Intégration : l'API EN MARCHE (scoreur H2O compris) rend les MÊMES prévisions que l'entraînement.

Référence : predictions.csv du run de chaque @champion dans MLflow (validation + test, prédits à l'entraînement).
Tolérance = l'arrondi des sorties (4 décimales pour les probabilités, 2 ou 3 pour les débits, écarts, réserves).
Ne tourne que si API_URL est défini (sinon ignoré, comme dans la CI) :
    API_URL=http://localhost:8000 pytest tests/test_api_integration.py -v
"""
from __future__ import annotations

import os

import pandas as pd
import pytest

URL = os.getenv("API_URL")
pytestmark = pytest.mark.skipif(not URL, reason="API_URL non défini : lancer l'API (make api) pour ce test")
N_MAX = int(os.getenv("API_N_LIGNES", "200"))         # lignes comparées par modèle (toutes pour M1, M3, M4)


@pytest.fixture(scope="module")
def client():
    import httpx

    c = httpx.Client(base_url=URL, timeout=30)
    r = c.post("/token", json={"utilisateur": "admin", "mot_de_passe": os.environ["API_MDP_ADMIN"]})
    r.raise_for_status()
    c.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
    return c


def reference(nom: str) -> pd.DataFrame:
    import mlflow
    from mlflow import MlflowClient

    mv = MlflowClient().get_model_version_by_alias(nom, "champion")
    d = pd.read_csv(mlflow.artifacts.download_artifacts(run_id=mv.run_id, artifact_path="predictions.csv"))
    return d.sample(min(N_MAX, len(d)), random_state=0) if len(d) > N_MAX else d


def ecart_max(paires) -> float:
    return max(abs(a - b) for a, b in paires)


def test_m1_saison(client):
    d, paires = reference("m1_saison"), []
    for r in d.itertuples():
        p = client.post("/predict/saison", json={"station": r.station, "saison": int(r.saison),
                                                 "date_decision": r.date_decision}).json()
        assert p["classe_prevue"] == r.prevu
        paires += [(p["probabilites"][c], getattr(r, f"p_{c}")) for c in ("seche", "normale", "humide")]
    assert ecart_max(paires) <= 1e-4 + 1e-9


def test_m2_debit_scoreur_h2o(client):
    d, paires, debits = reference("m2_debit"), [], []
    for r in d.itertuples():
        p = client.post("/predict/debit", json={"station": r.station, "date": r.date}).json()
        assert p["crue_prevue"] == r.prevu
        paires.append((p["probabilite_crue"], r.p_crue))
        debits += [(p["debit_m3s"][q], getattr(r, f"debit_{q}")) for q in ("q10", "q50", "q90")]
    assert ecart_max(paires) <= 1e-4 + 1e-9
    assert ecart_max(debits) <= 1e-3 + 1e-9


def test_m3_rendement(client):
    d, paires = reference("m3_rendement"), []
    for r in d.itertuples():
        p = client.post("/predict/rendement", json={"produit": r.produit, "saison": int(r.saison)}).json()
        paires += [(p["ecart_rendement_pct"], r.prevu), (p["fourchette_pct"]["bas"], r.ecart_bas),
                   (p["fourchette_pct"]["haut"], r.ecart_haut)]
    assert ecart_max(paires) <= 0.01 + 1e-9


def test_m4_barrages_scoreur_h2o(client):
    d, paires = reference("m4_barrages"), []
    for r in d.itertuples():
        p = client.post("/predict/barrages", json={"barrage": r.barrage, "date": r.date}).json()
        paires += [(p["reserve_j7_mm3"], r.reserve_prevue), (p["fourchette_mm3"]["bas"], r.reserve_bas),
                   (p["fourchette_mm3"]["haut"], r.reserve_haut)]
    assert ecart_max(paires) <= 1e-3 + 1e-9
