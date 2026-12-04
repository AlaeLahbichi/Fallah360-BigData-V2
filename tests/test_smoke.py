"""Tests de fumée de la phase 0 : l'environnement est prêt."""
import importlib
from pathlib import Path

import pytest
import yaml

RACINE = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("module", ["fairlearn", "flaml", "h2o", "interpret", "lime", "mlflow", "prefect", "shap", "sklearn"])
def test_bibliotheque_importable(module):
    importlib.import_module(module)


def test_params_lisible():
    params = yaml.safe_load((RACINE / "params.yaml").read_text())
    assert params["saison"]["mois_debut"] == 9


def test_env_example_complet():
    cles = {ligne.split("=")[0] for ligne in (RACINE / ".env.example").read_text().splitlines()
            if "=" in ligne and not ligne.startswith("#")}
    attendues = {"POSTGRES_USER", "POSTGRES_PASSWORD", "MINIO_ROOT_USER", "MINIO_ROOT_PASSWORD",
                 "MLFLOW_TRACKING_URI", "MLFLOW_S3_ENDPOINT_URL", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY",
                 "API_JWT_SECRET", "API_MDP_AGRICULTEUR", "API_MDP_CONSEILLER", "API_MDP_ADMIN"}
    assert attendues <= cles


def test_env_jamais_commite():
    assert ".env" in (RACINE / ".gitignore").read_text().splitlines()
