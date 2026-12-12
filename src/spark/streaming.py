"""Étape 5 : Spark Structured Streaming. Kafka → bronze/kafka (brut) → silver (MERGE) + agrégats par fenêtre.

Cinq requêtes, chacune avec son checkpoint dans MinIO (s3a://checkpoints/<requête>), donc reprise sans perte
après un arrêt :

  1. bronze_kafka          topics debits + barrages → bronze/kafka (Delta, ajout), messages bruts tels que
                           reçus : clé, valeur JSON, topic, partition, offset, horodatage Kafka.
  2. silver_debits_flux    bronze/kafka (lu en flux) → JSON décodé → doublons retirés (watermark sur la date
  3. silver_barrages_flux  de mesure) → MERGE dans silver/debits_flux et silver/barrages_flux, clé (lieu, date).
  4. agregats_debits       fenêtres glissantes de 7 jours (pas de 1 jour) par station : débit moyen, débit max,
                           jours de crue → MERGE dans silver/agregats_debits_7j.
  5. agregats_barrages     mêmes fenêtres par barrage : réserve au début et à la fin, variation
                           → MERGE dans silver/agregats_barrages_7j.

Étape 8 : après le MERGE silver de chaque micro-lot (requêtes 2 et 3), les modèles @champion (MLflow) prévoient
le débit et la crue de J+1 (M2) et la réserve de J+7 (M4) pour chaque jour reçu → MERGE dans gold/predictions ;
les règles de risque écrivent gold/alertes et envoient les alertes nouvelles dans le topic Kafka « alertes »
(src/spark/prevision.py).

Les tables *_flux sont séparées de la base historique (silver/debits, silver/barrages : étape 3), qu'elles
n'écrasent jamais. Un message reçu deux fois ne crée pas de doublon : il est écarté dans la limite du watermark,
et le MERGE sur (lieu, date) rend l'écriture idempotente (un micro-lot rejoué après une panne ne change rien).
Les agrégats gardent l'ensemble des mesures distinctes de chaque fenêtre (collect_set) : un doublon ne fausse
ni la moyenne ni le nombre de jours.

Usage :
  python -m src.spark.streaming              # en continu (Ctrl+C pour arrêter proprement)
  python -m src.spark.streaming --une-fois   # traite ce qui attend dans Kafka puis s'arrête (Prefect, tests)
  python -m src.spark.streaming --bilan      # compte messages Kafka / lignes bronze / lignes silver
  python -m src.spark.streaming --repartir   # efface tables *_flux, agrégats, bronze/kafka, gold/predictions,
                                             # gold/alertes et checkpoints
  python -m src.spark.streaming --sans-previsions   # flux sans M2 / M4

Prérequis : make services ; messages envoyés par make produire.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

import yaml
from delta.tables import DeltaTable
from pyspark.sql import Column, DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql import types as T

from src.spark.prevision import traiter_lot
from src.spark.session import chemin, kafka_bootstrap, session

RACINE = Path(__file__).resolve().parents[2]
CONF = yaml.safe_load((RACINE / "params.yaml").read_text(encoding="utf-8"))["flux"]
TOPICS = CONF["producteur"]["topics"]                      # {"debits": "debits", "barrages": "barrages"}

_COMMUN = [T.StructField("id", T.StringType()), T.StructField("type", T.StringType()),
           T.StructField("lieu", T.StringType()), T.StructField("date", T.StringType())]
SCHEMAS = {
    "debits": T.StructType(_COMMUN + [
        T.StructField("debit_m3s", T.DoubleType()), T.StructField("crue", T.BooleanType()),
        T.StructField("qualite", T.StringType()), T.StructField("source", T.StringType()),
        T.StructField("envoye_le", T.StringType())]),
    "barrages": T.StructType(_COMMUN + [
        T.StructField("reserve_mm3", T.DoubleType()), T.StructField("taux_remplissage_pct", T.DoubleType()),
        T.StructField("source", T.StringType()), T.StructField("envoye_le", T.StringType())]),
}
VALEURS = {"debits": ["debit_m3s", "crue", "qualite", "source"],
           "barrages": ["reserve_mm3", "taux_remplissage_pct", "source"]}
SCHEMA_BRONZE = T.StructType([
    T.StructField("cle", T.StringType()), T.StructField("valeur", T.StringType()),
    T.StructField("topic", T.StringType()), T.StructField("partition", T.IntegerType()),
    T.StructField("offset", T.LongType()), T.StructField("horodatage_kafka", T.TimestampType()),
    T.StructField("recu_le", T.TimestampType())])

BRONZE = chemin("bronze", "kafka")
TABLES_SILVER = ["debits_flux", "barrages_flux", "agregats_debits_7j", "agregats_barrages_7j"]
TABLES_GOLD = ["predictions", "alertes"]           # sorties de l'étape 8 (prévisions du flux)
PREVOIR = True                                     # --sans-previsions : silver seulement
REQUETES = ["bronze_kafka", "silver_debits_flux", "silver_barrages_flux", "agregats_debits", "agregats_barrages"]


def point(requete: str) -> str:
    """Checkpoint d'une requête. FLUX_CHECKPOINTS (ex. « k8s ») sépare les checkpoints d'un autre Kafka : les offsets
    d'un checkpoint ne valent que pour le broker qui les a produits."""
    prefixe = os.getenv("FLUX_CHECKPOINTS", "").strip("/")
    return chemin("checkpoints", f"{prefixe}/{requete}" if prefixe else requete)


# --- 1. Kafka → bronze/kafka ------------------------------------------------------------------------------------------
def preparer_bronze(spark: SparkSession) -> None:
    """Crée bronze/kafka vide s'il n'existe pas : les requêtes silver peuvent alors le lire dès le départ."""
    if not DeltaTable.isDeltaTable(spark, BRONZE):
        spark.createDataFrame([], SCHEMA_BRONZE).write.format("delta").partitionBy("topic").save(BRONZE)


def flux_bronze(spark: SparkSession) -> DataFrame:
    brut = (spark.readStream.format("kafka")
            .option("kafka.bootstrap.servers", kafka_bootstrap())
            .option("subscribe", ",".join(TOPICS.values()))
            .option("startingOffsets", "earliest")
            .option("failOnDataLoss", "false")              # messages expirés (rétention 7 j) : on continue
            .load())
    return brut.select(
        F.col("key").cast("string").alias("cle"), F.col("value").cast("string").alias("valeur"),
        "topic", "partition", "offset", F.col("timestamp").alias("horodatage_kafka"),
        F.current_timestamp().alias("recu_le"))


# --- 2-3. bronze/kafka → silver/*_flux --------------------------------------------------------------------------------
def mesures(spark: SparkSession, type_: str) -> DataFrame:
    """Messages d'un topic relus en flux depuis bronze/kafka, JSON décodé, avec watermark sur la date de mesure."""
    m = (spark.readStream.format("delta").load(BRONZE)
         .where(F.col("topic") == TOPICS[type_])
         .select(F.from_json("valeur", SCHEMAS[type_]).alias("m"))
         .select("m.*")
         .where(F.col("lieu").isNotNull() & F.col("date").isNotNull()))
    return (m.withColumn("date", F.to_date("date"))
            .withColumn("envoye_le", F.to_timestamp("envoye_le"))
            .withColumn("horodatage_mesure", F.col("date").cast("timestamp"))
            .withWatermark("horodatage_mesure", CONF["streaming"]["watermark"]))


def fusion(table: str, cles: list[str], apres=None):
    """Fonction foreachBatch : MERGE du micro-lot dans silver/<table> (créée au premier lot), clé `cles` ;
    puis `apres(lot, id_lot)` (prévisions M2 / M4 et alertes, étape 8), une fois le lot écrit dans silver.
    Le chemin est calculé ici, une fois : sur Databricks serverless, foreachBatch s'exécute dans un autre processus
    Python, qui ne voit pas l'environnement du notebook (FELLAH_VOLUME, DATABRICKS_RUNTIME_VERSION)."""
    dest = chemin("silver", table)

    def fusionner(lot: DataFrame, id_lot: int) -> None:
        lot = lot.dropDuplicates(cles)
        if lot.isEmpty():
            return
        spark = lot.sparkSession
        if not DeltaTable.isDeltaTable(spark, dest):
            lot.limit(0).write.format("delta").partitionBy("lieu").save(dest)
        condition = " AND ".join(f"c.{k} = n.{k}" for k in cles)
        (DeltaTable.forPath(spark, dest).alias("c").merge(lot.alias("n"), condition)
         .whenMatchedUpdateAll().whenNotMatchedInsertAll().execute())
        if apres is not None and PREVOIR:
            apres(lot, id_lot)
    return fusionner


def flux_silver(spark: SparkSession, type_: str) -> DataFrame:
    return (mesures(spark, type_)
            .dropDuplicatesWithinWatermark(["lieu", "date"])
            .select("lieu", "date", *VALEURS[type_], "envoye_le", F.current_timestamp().alias("traite_le")))


# --- 4-5. agrégats par fenêtre glissante --------------------------------------------------------------------------------
def _fenetre(spark: SparkSession, type_: str, *valeurs: str) -> DataFrame:
    """Ensemble des mesures distinctes (date, valeurs…) de chaque fenêtre et de chaque lieu, trié par date."""
    s = CONF["streaming"]
    m = mesures(spark, type_).where(F.col(valeurs[0]).isNotNull())
    return (m.groupBy(F.window("horodatage_mesure", s["fenetre"], s["glissement"]).alias("f"), "lieu")
            .agg(F.collect_set(F.struct("date", *valeurs)).alias("j"))
            .select("lieu", F.col("f.start").cast("date").alias("debut"),
                    F.date_sub(F.col("f.end").cast("date"), 1).alias("fin"),
                    F.array_sort("j").alias("j")))


def _somme(tableau: Column, champ: str) -> Column:
    return F.aggregate(tableau, F.lit(0.0), lambda acc, x: acc + x[champ])


def flux_agregats_debits(spark: SparkSession) -> DataFrame:
    w = _fenetre(spark, "debits", "debit_m3s", "crue")
    return w.select("lieu", "debut", "fin", F.size("j").alias("nb_jours"),
                    (_somme(F.col("j"), "debit_m3s") / F.size("j")).alias("debit_moyen_m3s"),
                    F.array_max(F.transform("j", lambda x: x["debit_m3s"])).alias("debit_max_m3s"),
                    F.size(F.filter("j", lambda x: x["crue"])).alias("jours_crue"),
                    F.current_timestamp().alias("traite_le"))


def flux_agregats_barrages(spark: SparkSession) -> DataFrame:
    w = _fenetre(spark, "barrages", "reserve_mm3")
    debut, fin = F.element_at("j", 1)["reserve_mm3"], F.element_at("j", -1)["reserve_mm3"]
    return w.select("lieu", "debut", "fin", F.size("j").alias("nb_jours"),
                    debut.alias("reserve_debut_mm3"), fin.alias("reserve_fin_mm3"),
                    (fin - debut).alias("variation_mm3"), F.current_timestamp().alias("traite_le"))


# --- lancement ----------------------------------------------------------------------------------------------------------
def lancer(df: DataFrame, nom: str, une_fois: bool, *, delta: str | None = None, fusionner=None,
           mode: str = "append"):
    e = df.writeStream.queryName(nom).option("checkpointLocation", point(nom)).outputMode(mode)
    e = e.trigger(availableNow=True) if une_fois else e.trigger(processingTime=CONF["streaming"]["declencheur"])
    if delta:
        return e.format("delta").partitionBy("topic").start(delta)
    return e.foreachBatch(fusionner).start()


def requetes_silver(spark: SparkSession, une_fois: bool) -> list:
    return [
        lancer(flux_silver(spark, "debits"), "silver_debits_flux", une_fois,
               fusionner=fusion("debits_flux", ["lieu", "date"], apres=traiter_lot("debits"))),
        lancer(flux_silver(spark, "barrages"), "silver_barrages_flux", une_fois,
               fusionner=fusion("barrages_flux", ["lieu", "date"], apres=traiter_lot("barrages"))),
        lancer(flux_agregats_debits(spark), "agregats_debits", une_fois, mode="update",
               fusionner=fusion("agregats_debits_7j", ["lieu", "debut"])),
        lancer(flux_agregats_barrages(spark), "agregats_barrages", une_fois, mode="update",
               fusionner=fusion("agregats_barrages_7j", ["lieu", "debut"])),
    ]


def demarrer(spark: SparkSession, une_fois: bool) -> None:
    preparer_bronze(spark)
    bronze = lancer(flux_bronze(spark), "bronze_kafka", une_fois, delta=BRONZE)
    if une_fois:                       # bronze d'abord, en entier : les requêtes silver le lisent ensuite
        bronze.awaitTermination()
        for q in requetes_silver(spark, une_fois=True):
            q.awaitTermination()
        return
    requetes = [bronze, *requetes_silver(spark, une_fois=False)]
    print("Flux lancé : " + ", ".join(q.name for q in requetes) + " · Ctrl+C pour arrêter", flush=True)
    try:
        spark.streams.awaitAnyTermination()
    except KeyboardInterrupt:
        print("Arrêt demandé : fin des micro-lots en cours…")
    finally:
        for q in requetes:
            q.stop()


# --- contrôles ----------------------------------------------------------------------------------------------------------
def bilan(spark: SparkSession) -> dict:
    """Messages dans Kafka, lignes dans bronze/kafka, lignes silver : sans perte ni doublon si tout concorde."""
    kafka = (spark.read.format("kafka").option("kafka.bootstrap.servers", kafka_bootstrap())
             .option("subscribe", ",".join(TOPICS.values())).option("startingOffsets", "earliest")
             .option("endingOffsets", "latest").load())
    bronze = spark.read.format("delta").load(BRONZE)
    resultat = {}
    for type_, topic in TOPICS.items():
        b = bronze.where(F.col("topic") == topic)
        nb_bronze = b.count()
        attendu = (b.select(F.from_json("valeur", SCHEMAS[type_]).alias("m"))
                   .select("m.lieu", "m.date").distinct().count())
        flux = chemin("silver", f"{type_}_flux")
        silver = spark.read.format("delta").load(flux) if DeltaTable.isDeltaTable(spark, flux) else None
        nb_silver = silver.count() if silver is not None else 0
        r = {
            "messages_kafka": kafka.where(F.col("topic") == topic).count(),
            "lignes_bronze": nb_bronze,
            "doublons_bronze": nb_bronze - b.select("partition", "offset").distinct().count(),
            "lieu_date_distincts": attendu,
            "lignes_silver": nb_silver,
            "doublons_silver": nb_silver - silver.select("lieu", "date").distinct().count() if nb_silver else 0,
        }
        r["ok"] = (r["messages_kafka"] == r["lignes_bronze"] and r["doublons_bronze"] == 0
                   and r["lignes_silver"] == r["lieu_date_distincts"] and r["doublons_silver"] == 0)
        resultat[type_] = r
    return resultat


def repartir(spark: SparkSession) -> None:
    """Efface les sorties du streaming (pas la base historique silver) pour rejouer depuis le début de Kafka."""
    jvm = spark.sparkContext._jvm
    conf = spark.sparkContext._jsc.hadoopConfiguration()
    gold = [chemin("gold", t) for t in TABLES_GOLD]
    for c in [BRONZE, *(chemin("silver", t) for t in TABLES_SILVER), *gold, *(point(n) for n in REQUETES)]:
        p = jvm.org.apache.hadoop.fs.Path(c)
        fs = p.getFileSystem(conf)
        if fs.exists(p):
            fs.delete(p, True)
            print(f"  effacé : {c}")


def main() -> None:
    p = argparse.ArgumentParser(description="Spark Structured Streaming : Kafka → bronze/kafka → silver (Delta).")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--une-fois", action="store_true", help="traite ce qui attend dans Kafka puis s'arrête")
    g.add_argument("--bilan", action="store_true", help="compte messages / lignes et vérifie la cohérence")
    g.add_argument("--repartir", action="store_true", help="efface les sorties du streaming et les checkpoints")
    p.add_argument("--sans-previsions", action="store_true", help="silver seulement (pas de M2 / M4, ni d'alertes)")
    a = p.parse_args()
    global PREVOIR
    PREVOIR = not a.sans_previsions

    spark = session("fellah360-streaming")
    if a.bilan:
        for type_, r in bilan(spark).items():
            print(f"{type_:9s} " + " · ".join(f"{k} {v}" for k, v in r.items()))
    elif a.repartir:
        repartir(spark)
    else:
        demarrer(spark, une_fois=a.une_fois)


if __name__ == "__main__":
    main()
