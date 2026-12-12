"""Couche de service de l'API (backend Spark).

Étape 9 : les points d'accès liront les tables gold (Delta Lake, MinIO) avec Spark SQL et serviront les prévisions
des modèles MLlib M2 et M4 (registre MLflow, alias @champion). Ce module garde pour l'instant ce qui est commun :
les noms des modèles et les erreurs que l'API transforme en réponses claires.
"""
from __future__ import annotations

NOMS = {"debit": "m2_debit", "barrages": "m4_barrages"}


class Introuvable(Exception):
    """La demande est bien formée, mais aucune donnée ne correspond (date hors période…) : 422."""


class Indisponible(Exception):
    """Le modèle ou les données ne sont pas encore disponibles : 503."""
