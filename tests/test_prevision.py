"""Étape 8 : règles de risque (Spark SQL) appliquées aux prévisions M2 / M4 du flux."""
from __future__ import annotations

import datetime as dt
import os
import sys

import pytest

from src.spark import prevision

J = dt.date(2026, 11, 12)


@pytest.fixture(scope="module")
def spark():
    from pyspark.sql import SparkSession
    os.environ["PYSPARK_PYTHON"] = os.environ["PYSPARK_DRIVER_PYTHON"] = sys.executable
    yield (SparkSession.builder.master("local[1]").appName("test-prevision")
           .config("spark.sql.session.timeZone", "UTC").config("spark.ui.enabled", "false").getOrCreate())


def _prevision(modele, lieu, valeur_j, valeur, proba=None, crue=None, taux=None, cap=None):
    return (modele, lieu, J, J + dt.timedelta(days=1 if modele == "M2" else 7), "reel", valeur_j, valeur,
            valeur * 0.5, valeur * 2, proba, crue, taux, cap, "v1", dt.datetime(2026, 11, 12, 8))


def test_regles_de_risque(spark):
    p = prevision.PARAMS
    lignes = [
        _prevision("M2", "ait_melloul", 2.0, 30.0, proba=0.8, crue=True),       # ≥ 70 % → critique
        _prevision("M2", "talaint", 0.5, 4.0, proba=0.45, crue=False),          # ≥ 40 % → vigilance
        _prevision("M2", "x_calme", 0.1, 0.1, proba=0.05, crue=False),          # rien
        _prevision("M4", "lalla_takerkoust", 10.0, 9.0, taux=18.0, cap=50.0),   # < 20 % → critique
        _prevision("M4", "moulay_abderrahmane", 30.0, 26.0, taux=52.0, cap=50.0),  # − 8 points → baisse rapide
        _prevision("M4", "x_plein", 40.0, 40.0, taux=80.0, cap=50.0),           # rien
    ]
    spark.createDataFrame(lignes, prevision.COLONNES).createOrReplaceTempView("previsions_test")
    spark.createDataFrame([("ait_melloul", "Aït Melloul")], "lieu string, nom string") \
        .createOrReplaceTempView("lieux_test")
    r = {a.lieu: a for a in spark.sql(prevision.alertes_sql(p, "previsions_test", "lieux_test")).collect()}
    assert set(r) == {"ait_melloul", "talaint", "lalla_takerkoust", "moulay_abderrahmane"}
    assert (r["ait_melloul"].type, r["ait_melloul"].niveau) == ("crue", "critique")
    assert r["ait_melloul"].message.startswith("Crue possible à Aït Melloul le 2026-11-13")
    assert r["ait_melloul"].id == "crue|ait_melloul|2026-11-13"
    assert (r["talaint"].type, r["talaint"].niveau) == ("crue", "vigilance")
    assert (r["lalla_takerkoust"].type, r["lalla_takerkoust"].niveau) == ("reserve_basse", "critique")
    assert (r["moulay_abderrahmane"].type, r["moulay_abderrahmane"].niveau) == ("baisse_rapide", "vigilance")
