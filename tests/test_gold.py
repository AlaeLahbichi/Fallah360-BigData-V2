"""Étape 6 : requêtes Spark SQL de gold (fonctions de fenêtre), sur de petites tables en mémoire."""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import yaml

from src.spark import gold

PARAMS = yaml.safe_load(Path("params.yaml").read_text(encoding="utf-8"))
J = lambda s: dt.date.fromisoformat(s)



def _vues(spark, debits, barrages=(), meteo=None):
    spark.createDataFrame(debits, "lieu string, date date, debit_m3s double, source string") \
        .createOrReplaceTempView("debits")
    spark.createDataFrame(list(barrages) or [("x", J("2026-01-01"), 1.0, 1.0, "reel")],
                          "lieu string, date date, reserve_mm3 double, taux_remplissage_pct double, source string") \
        .createOrReplaceTempView("barrages")
    spark.createDataFrame([("lalla_takerkoust", 50.0)], "lieu string, capacite_mm3 double") \
        .createOrReplaceTempView("lieux")
    jours = [J("2026-08-01") + dt.timedelta(days=i) for i in range(10)]
    meteo = meteo or [(lieu, d, 1.0, 0.5, 20.0) for lieu in ("ybt", "agadir", "ait_melloul", "lalla_takerkoust")
                      for d in jours]
    spark.createDataFrame(meteo, "lieu string, date date, pluie_mm double, et0_mm double, temperature_c double") \
        .createOrReplaceTempView("meteo")
    spark.sql(gold.meteo_cumuls_sql(PARAMS)).createOrReplaceTempView("meteo_cumuls")


def test_decalages_exacts_et_cible_crue(spark):
    # 04/08 manquant : le débit « d'hier » du 05/08 est inconnu (NULL), pas celui du 03/08
    debits = [("ait_melloul", J(d), v, "reel") for d, v in
              [("2026-08-01", 1.0), ("2026-08-02", 2.0), ("2026-08-03", 15.0), ("2026-08-05", 3.0),
               ("2026-08-06", 4.0)]]
    p = {**PARAMS, "m2": {**PARAMS["m2"], "debut": "2026-08-01"}}
    _vues(spark, debits)
    r = {x.date.isoformat(): x for x in spark.sql(gold.features_m2_sql(p)).collect()}
    assert r["2026-08-03"].debit_j_1 == 2.0 and r["2026-08-03"].debit_j_2 == 1.0
    assert r["2026-08-05"].debit_j_1 is None              # 04/08 absent
    assert r["2026-08-02"].debit_j1 == 15.0 and r["2026-08-02"].crue_j1 == 1
    assert r["2026-08-03"].debit_j1 is None               # J+1 absent → pas de cible
    assert r["2026-08-06"].debit_max_7j == 15.0
    assert r["2026-08-03"].pluie_ybt_3j == 3.0 and r["2026-08-03"].mois_saison == 12   # août = 12e mois
    assert r["2026-08-01"].saison == 2025


def test_m4_reel_et_simule_ne_se_melangent_pas(spark):
    jours = [J("2026-08-01") + dt.timedelta(days=i) for i in range(9)]
    barrages = ([("lalla_takerkoust", d, 40.0 - i, 80.0, "reel") for i, d in enumerate(jours)]
                + [("lalla_takerkoust", d, 10.0, 20.0, "simule") for d in jours])
    _vues(spark, [("ait_melloul", J("2026-08-01"), 1.0, "reel")], barrages)
    r = {(x.source, x.date.isoformat()): x for x in spark.sql(gold.features_m4_sql(PARAMS)).collect()}
    reel = r[("reel", "2026-08-01")]
    assert reel.reserve_j7 == 33.0 and reel.delta_7j == -7.0 and reel.groupe == "grand"
    assert r[("reel", "2026-08-08")].variation_7j == -7.0
    assert r[("simule", "2026-08-08")].variation_7j == 0.0
    assert r[("reel", "2026-08-03")].reserve_j7 is None    # 10/08 hors série


def test_nouveaux_facteurs_m2(spark):
    jours = [J("2026-08-01") + dt.timedelta(days=i) for i in range(6)]
    debits = [("ait_melloul", d, v, "reel") for d, v in zip(jours, [1.0, 12.0, 20.0, 5.0, 2.0, 3.0], strict=True)]
    p = {**PARAMS, "m2": {**PARAMS["m2"], "debut": "2026-08-01"}}
    _vues(spark, debits)
    r = {x.date.isoformat(): x for x in spark.sql(gold.features_m2_sql(p)).collect()}
    j = r["2026-08-05"]
    assert j.jours_crue_30j == 2 and j.debit_max_30j == 20.0
    assert j.montee_3j == 2.0 - 12.0                      # débit J − débit J-3
    assert j.pluie_station_max_7j == 1.0 and j.pluie_station_14j == 5.0
    assert abs(j.saison_sin ** 2 + j.saison_cos ** 2 - 1) < 1e-9
