"""Couche de service de l'API (backend Spark).

Le backend Spark (api/backend.py) lit les tables gold (Delta Lake, MinIO) avec Spark SQL et sert les prévisions des
modèles MLlib M2 et M4 (registre MLflow, alias @champion). Ce module garde ce qui est commun : les noms des modèles
(params.yaml) et les erreurs que l'API transforme en réponses claires.
"""
from __future__ import annotations

from pathlib import Path

import yaml

NOMS = yaml.safe_load((Path(__file__).resolve().parents[1] / "params.yaml").read_text(encoding="utf-8"))["mlflow"]["modeles"]


class Introuvable(Exception):
    """La demande est bien formée, mais aucune donnée ne correspond (date hors période…) : 422."""


class Indisponible(Exception):
    """Le modèle ou les données ne sont pas encore disponibles : 503."""
