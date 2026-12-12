"""Étape 6 : silver → gold (Delta Lake, MinIO), en Spark SQL.

Tout est écrit en SQL, avec des fonctions de fenêtre :
  - décalages exacts dans le temps : la valeur d'il y a k jours est lue par une fenêtre
    RANGE BETWEEN k PRECEDING AND k PRECEDING ordonnée par unix_date(date). Un jour manquant donne NULL, jamais la
    valeur d'un autre jour (ce que ferait un simple LAG sur des lignes) ;
  - cumuls glissants sur 3, 7 et 30 jours (RANGE BETWEEN n-1 PRECEDING AND CURRENT ROW) ;
  - cumul depuis le début de la saison hydrologique (ROWS UNBOUNDED PRECEDING) ;
  - rangs (RANK) et normales (AVG … OVER PARTITION) pour les agrégats décisionnels.

Tables écrites :
  gold/features_m2                  station, date, facteurs du jour J, cible débit de J+1 et crue de J+1
  gold/features_m4                  barrage, date, source, facteurs du jour J, cible réserve de J+7
  gold/agregats/crues_annuelles     par station et saison : jours de crue, débit max, volume écoulé, rang
  gold/agregats/debits_mensuels     par station et mois : débit moyen et max, écart à la normale du mois
  gold/agregats/barrages_saisons    par barrage, saison climatique et source : remplissage moyen, min, max

Les mêmes requêtes servent au flux (étape 8) : features_m2_sql / features_m4_sql prennent les noms des vues.
Usage : python -m src.spark.gold [--params params.yaml]
"""
from __future__ import annotations

import argparse
import json
import logging
import time
from pathlib import Path

import yaml
from pyspark.sql import DataFrame, SparkSession

from src.spark.session import RACINE, cacher, chemin, session

log = logging.getLogger("gold")
RAPPORT = RACINE / "reports" / "gold" / "resume.json"


def _saison(params: dict, col: str = "date") -> str:
    """Année de début de la saison hydrologique (septembre → août)."""
    m = params["saison"]["mois_debut"]
    return f"(year({col}) - CASE WHEN month({col}) < {m} THEN 1 ELSE 0 END)"


def _fenetre(partition: str, debut: int, fin: int = 0) -> str:
    """Fenêtre sur des JOURS (pas des lignes) : RANGE sur le numéro du jour. k > 0 : passé, k < 0 : futur."""
    borne = lambda k: "CURRENT ROW" if k == 0 else (f"{k} PRECEDING" if k > 0 else f"{-k} FOLLOWING")
    return f"OVER (PARTITION BY {partition} ORDER BY unix_date(date) RANGE BETWEEN {borne(debut)} AND {borne(fin)})"


def _saisonnalite(col: str) -> str:
    """Jour de l'année en sinus / cosinus : décembre et janvier sont voisins (ce que « mois » ne dit pas)."""
    a = f"2 * pi() * dayofyear({col}) / 365.25"
    return f"sin({a}) AS saison_sin, cos({a}) AS saison_cos"


def meteo_cumuls_sql(params: dict, meteo: str = "meteo") -> str:
    """Pluie du jour, cumuls (3, 7, 14, 30, 90 jours, saison), pluie max sur 7 jours, bilan pluie − ET0, ET0 sur
    7 jours, par lieu."""
    p = "coalesce(pluie_mm, 0)"
    w = lambda n: _fenetre("lieu", n - 1)
    return f"""
    SELECT lieu, date,
           {p}                                         AS pluie_j,
           sum({p}) {w(3)}                              AS pluie_3j,
           sum({p}) {w(7)}                              AS pluie_7j,
           sum({p}) {w(14)}                             AS pluie_14j,
           sum({p}) {w(30)}                             AS pluie_30j,
           sum({p}) {w(90)}                             AS pluie_90j,
           max({p}) {w(7)}                              AS pluie_max_7j,
           sum({p}) OVER (PARTITION BY lieu, {_saison(params)} ORDER BY date
                          ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS cumul_pluie_saison,
           sum({p} - coalesce(et0_mm, 0)) {w(30)}       AS bilan_30j,
           sum(coalesce(et0_mm, 0)) {w(7)}              AS et0_7j,
           temperature_c                                AS t2m_j
    FROM {meteo}
    """


def features_m2_sql(params: dict, debits: str = "debits", meteo_cumuls: str = "meteo_cumuls") -> str:
    m2 = params["m2"]
    stations = ", ".join(f"'{s}'" for s in m2["stations"])
    ybt, agadir = m2["pluviometres"]
    w = lambda a, b=0: _fenetre("station", a, b)
    seuil = m2["seuil_crue_m3s"]
    return f"""
    WITH d AS (
      SELECT lieu AS station, date, debit_m3s, source FROM {debits} WHERE lieu IN ({stations})
    ),
    f AS (
      SELECT station, date, source,
             debit_m3s                                  AS debit_j,
             first_value(debit_m3s) {w(1, 1)}           AS debit_j_1,
             first_value(debit_m3s) {w(2, 2)}           AS debit_j_2,
             first_value(debit_m3s) {w(3, 3)}           AS debit_j_3,
             max(debit_m3s) {w(6)}                      AS debit_max_7j,
             avg(debit_m3s) {w(6)}                      AS debit_moy_7j,
             avg(debit_m3s) {w(29)}                     AS debit_moy_30j,
             max(debit_m3s) {w(29)}                     AS debit_max_30j,
             sum(CAST(debit_m3s >= {seuil} AS INT)) {w(29)} AS jours_crue_30j,
             first_value(debit_m3s) {w(-1, -1)}         AS debit_j1,
             first_value(source) {w(-1, -1)}            AS source_cible
      FROM d
    )
    SELECT f.station, f.date, {_saison(params, 'f.date')} AS saison,
           (month(f.date) + 3) % 12 + 1                 AS mois_saison,
           {_saisonnalite('f.date')},
           f.source, f.source_cible,
           f.debit_j, f.debit_j_1, f.debit_j_2, f.debit_j - f.debit_j_1 AS montee_j,
           f.debit_j - f.debit_j_3                      AS montee_3j,
           f.debit_max_7j, f.debit_moy_7j, f.debit_moy_30j, f.debit_max_30j, f.jours_crue_30j,
           f.debit_j / (f.debit_moy_30j + 0.1)          AS ratio_debit_30j,
           y.pluie_j  AS pluie_{ybt}_j,  y.pluie_3j AS pluie_{ybt}_3j,  y.pluie_7j AS pluie_{ybt}_7j,
           y.pluie_30j AS pluie_{ybt}_30j,
           a.pluie_j  AS pluie_{agadir}_j, a.pluie_3j AS pluie_{agadir}_3j, a.pluie_7j AS pluie_{agadir}_7j,
           s.pluie_j  AS pluie_station_j, s.pluie_3j AS pluie_station_3j, s.pluie_7j AS pluie_station_7j,
           s.pluie_14j AS pluie_station_14j, s.pluie_30j AS pluie_station_30j,
           s.pluie_90j AS pluie_station_90j, s.pluie_max_7j AS pluie_station_max_7j,
           s.cumul_pluie_saison, s.bilan_30j, s.t2m_j,
           f.debit_j1,
           CAST(f.debit_j1 >= {seuil} AS INT) AS crue_j1
    FROM f
    LEFT JOIN {meteo_cumuls} y ON y.lieu = '{ybt}' AND y.date = f.date
    LEFT JOIN {meteo_cumuls} a ON a.lieu = '{agadir}' AND a.date = f.date
    LEFT JOIN {meteo_cumuls} s ON s.lieu = f.station AND s.date = f.date
    WHERE f.date >= DATE '{m2['debut']}'
    """


def features_m4_sql(params: dict, barrages: str = "barrages", lieux: str = "lieux",
                    meteo_cumuls: str = "meteo_cumuls") -> str:
    """Une série par barrage ET par source : réel et simulé ne se mélangent jamais dans un décalage."""
    m4 = params["m4"]
    h = m4["horizon_j"]
    w = lambda a, b=0: _fenetre("barrage, source", a, b)
    return f"""
    WITH b AS (
      SELECT lieu AS barrage, date, source, reserve_mm3, taux_remplissage_pct FROM {barrages}
    ),
    f AS (
      SELECT barrage, date, source, reserve_mm3 AS reserve_j, taux_remplissage_pct AS taux_j,
             first_value(reserve_mm3) {w(1, 1)}         AS reserve_j_1,
             first_value(reserve_mm3) {w(3, 3)}         AS reserve_j_3,
             first_value(reserve_mm3) {w(7, 7)}         AS reserve_j_7,
             first_value(reserve_mm3) {w(14, 14)}       AS reserve_j_14,
             first_value(reserve_mm3) {w(30, 30)}       AS reserve_j_30,
             first_value(reserve_mm3) {w(-h, -h)}       AS reserve_j7
      FROM b
    )
    SELECT f.barrage, f.date, f.source, year(f.date) AS annee, month(f.date) AS mois,
           {_saisonnalite('f.date')},
           CASE WHEN l.capacite_mm3 >= {m4['seuil_grand_mm3']} THEN 'grand' ELSE 'petit' END AS groupe,
           l.capacite_mm3, f.reserve_j, f.taux_j,
           f.reserve_j - f.reserve_j_1 AS variation_1j,
           f.reserve_j - f.reserve_j_3 AS variation_3j,
           f.reserve_j - f.reserve_j_7 AS variation_7j,
           f.reserve_j - f.reserve_j_14 AS variation_14j,
           f.reserve_j - f.reserve_j_30 AS variation_30j,
           m.pluie_7j, m.pluie_30j, m.pluie_90j, m.et0_7j, m.bilan_30j, m.t2m_j,
           f.reserve_j7,
           f.reserve_j7 - f.reserve_j                   AS delta_7j,
           (f.reserve_j7 - f.reserve_j) / l.capacite_mm3 AS delta_7j_rel
    FROM f
    JOIN {lieux} l ON l.lieu = f.barrage
    LEFT JOIN {meteo_cumuls} m ON m.lieu = f.barrage AND m.date = f.date
    """


def crues_annuelles_sql(params: dict) -> str:
    seuil = params["m2"]["seuil_crue_m3s"]
    return f"""
    SELECT station, saison, nb_jours, jours_crue, debit_max_m3s, debit_moyen_m3s, volume_mm3, pluie_ybt_mm, source,
           RANK() OVER (PARTITION BY station ORDER BY debit_max_m3s DESC) AS rang_debit_max,
           round(avg(jours_crue) OVER (PARTITION BY station), 2)          AS jours_crue_moyen
    FROM (
      SELECT station, saison, count(*) AS nb_jours,
             sum(CAST(debit_j >= {seuil} AS INT))             AS jours_crue,
             round(max(debit_j), 3)                          AS debit_max_m3s,
             round(avg(debit_j), 3)                          AS debit_moyen_m3s,
             round(sum(debit_j) * 86400 / 1e6, 2)            AS volume_mm3,
             round(sum(pluie_ybt_j), 1)                      AS pluie_ybt_mm,
             CASE WHEN min(source) = max(source) THEN min(source) ELSE 'mixte' END AS source
      FROM features_m2 GROUP BY station, saison
    )
    """


def debits_mensuels_sql(params: dict) -> str:
    seuil = params["m2"]["seuil_crue_m3s"]
    return f"""
    SELECT *, round(100 * (debit_moyen_m3s / nullif(normale_m3s, 0) - 1), 1) AS ecart_normale_pct
    FROM (
      SELECT station, annee, mois, debit_moyen_m3s, debit_max_m3s, jours_crue, source,
             round(avg(debit_moyen_m3s) OVER (PARTITION BY station, mois), 3) AS normale_m3s
      FROM (
        SELECT lieu AS station, year(date) AS annee, month(date) AS mois,
               round(avg(debit_m3s), 3) AS debit_moyen_m3s, round(max(debit_m3s), 3) AS debit_max_m3s,
               sum(CAST(debit_m3s >= {seuil} AS INT)) AS jours_crue,
               CASE WHEN min(source) = max(source) THEN min(source) ELSE 'mixte' END AS source
        FROM debits GROUP BY lieu, year(date), month(date)
      )
    )
    """


def barrages_saisons_sql() -> str:
    saison_climat = ("CASE WHEN month(date) IN (12, 1, 2) THEN 'hiver' WHEN month(date) IN (3, 4, 5) THEN 'printemps' "
                     "WHEN month(date) IN (6, 7, 8) THEN 'ete' ELSE 'automne' END")
    annee = "CASE WHEN month(date) = 12 THEN year(date) + 1 ELSE year(date) END"   # décembre ouvre l'hiver suivant
    return f"""
    SELECT *, round(taux_moyen_pct - avg(taux_moyen_pct) OVER (PARTITION BY barrage, saison_climatique, source), 1)
              AS ecart_normale_pts
    FROM (
      SELECT lieu AS barrage, {annee} AS annee, {saison_climat} AS saison_climatique, source,
             count(*) AS nb_jours,
             round(avg(taux_remplissage_pct), 1) AS taux_moyen_pct,
             round(min(taux_remplissage_pct), 1) AS taux_min_pct,
             round(max(taux_remplissage_pct), 1) AS taux_max_pct,
             round(max_by(reserve_mm3, date), 3) AS reserve_fin_mm3
      FROM barrages GROUP BY lieu, {annee}, {saison_climat}, source
    )
    """


# --- exécution ---------------------------------------------------------------------------------------------------
def vues_silver(spark: SparkSession, params: dict) -> None:
    for t in ("lieux", "meteo", "debits", "barrages"):
        spark.read.format("delta").load(chemin("silver", t)).createOrReplaceTempView(t)
    spark.sql(meteo_cumuls_sql(params)).createOrReplaceTempView("meteo_cumuls")


def destination(params: dict, cle: str) -> str:
    return chemin("gold", params["gold"]["tables"][cle])


def ecrire(df: DataFrame, params: dict, cle: str, partition: str | None = None) -> str:
    sortie = destination(params, cle)
    ecriture = df.write.format("delta").mode("overwrite").option("overwriteSchema", "true")
    (ecriture.partitionBy(partition) if partition else ecriture).save(sortie)
    return sortie


def version_delta(spark: SparkSession, table: str) -> int:
    from delta.tables import DeltaTable
    return int(DeltaTable.forPath(spark, table).history(1).collect()[0]["version"])


def construire(params: dict) -> dict:
    debut = time.time()
    spark = session("fellah360-gold")
    vues_silver(spark, params)
    spark.table("meteo_cumuls").transform(cacher)

    sorties = {
        "features_m2": ecrire(spark.sql(features_m2_sql(params)), params, "features_m2", "station"),
        "features_m4": ecrire(spark.sql(features_m4_sql(params)), params, "features_m4", "barrage"),
    }
    spark.read.format("delta").load(sorties["features_m2"]).createOrReplaceTempView("features_m2")
    sorties["crues_annuelles"] = ecrire(spark.sql(crues_annuelles_sql(params)), params, "crues_annuelles")
    sorties["debits_mensuels"] = ecrire(spark.sql(debits_mensuels_sql(params)), params, "debits_mensuels")
    sorties["barrages_saisons"] = ecrire(spark.sql(barrages_saisons_sql()), params, "barrages_saisons")

    def resume(cle: str, groupe: str) -> list[dict]:
        spark.read.format("delta").load(sorties[cle]).createOrReplaceTempView("t")
        return [r.asDict() for r in spark.sql(
            f"SELECT {groupe}, count(*) AS lignes, CAST(min(date) AS STRING) AS debut, "
            f"CAST(max(date) AS STRING) AS fin FROM t GROUP BY {groupe} ORDER BY {groupe}").collect()]

    rapport = {
        "tables": {cle: {"chemin": c, "version_delta": version_delta(spark, c)} for cle, c in sorties.items()},
        "features_m2": resume("features_m2", "station, source"),
        "features_m4": resume("features_m4", "source"),
        "agregats": {cle: spark.read.format("delta").load(sorties[cle]).count()
                     for cle in ("crues_annuelles", "debits_mensuels", "barrages_saisons")},
    }
    spark.read.format("delta").load(sorties["features_m4"]).createOrReplaceTempView("f4")
    rapport["m4_paires_reelles"] = spark.sql(
        "SELECT count(*) FROM f4 WHERE source = 'reel' AND reserve_j7 IS NOT NULL AND variation_7j IS NOT NULL"
    ).first()[0]
    rapport["duree_s"] = round(time.time() - debut, 1)
    RAPPORT.parent.mkdir(parents=True, exist_ok=True)
    RAPPORT.write_text(json.dumps(rapport, ensure_ascii=False, indent=2, default=str))
    log.info("gold écrit en %.0f s : %s", rapport["duree_s"], RAPPORT)
    return rapport


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--params", default="params.yaml")
    construire(yaml.safe_load(Path(ap.parse_args().params).read_text()))


if __name__ == "__main__":
    main()
