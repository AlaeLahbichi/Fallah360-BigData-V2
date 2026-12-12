"""Vérifie le socle technique : Spark ↔ Kafka, Structured Streaming, Delta Lake dans MinIO.

    python -m src.spark.verifier_socle          (ou : make socle-verifier)

Prérequis : docker compose up -d minio minio-init kafka kafka-init (topic « socle »).
Trois contrôles, chacun sur des données de test marquées par un identifiant d'exécution :
  1. Kafka      Spark écrit 5 messages dans le topic « socle » puis les relit (lecture par lot) ;
  2. Streaming  un flux Structured Streaming lit ces messages dans Kafka et les écrit dans une table Delta
                de MinIO (s3a://bronze/_socle/flux), avec son checkpoint (s3a://checkpoints/_socle/flux) ;
  3. Delta      une table Delta (s3a://silver/_socle/table) : écriture, ajout, relecture, historique des
                versions et retour à la version 0 (« time travel »).
Les tables de test sont supprimées à la fin. Code de sortie 0 si tout passe, 1 sinon.
"""
from __future__ import annotations

import sys
import uuid

from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from src.spark.session import chemin, kafka_bootstrap, session

TOPIC = "socle"
N = 5


def _supprimer(spark: SparkSession, emplacement: str) -> None:
    jvm = spark.sparkContext._jvm
    p = jvm.org.apache.hadoop.fs.Path(emplacement)
    p.getFileSystem(spark.sparkContext._jsc.hadoopConfiguration()).delete(p, True)


def verifier_kafka(spark: SparkSession, execution: str) -> None:
    messages = spark.range(N).select(
        F.lit(execution).alias("key"),
        F.to_json(F.struct(F.lit(execution).alias("execution"), F.col("id").alias("numero"))).alias("value"))
    messages.write.format("kafka").option("kafka.bootstrap.servers", kafka_bootstrap()) \
        .option("topic", TOPIC).save()
    relus = (spark.read.format("kafka").option("kafka.bootstrap.servers", kafka_bootstrap())
             .option("subscribe", TOPIC).option("startingOffsets", "earliest").load()
             .where(F.col("key").cast("string") == execution))
    n = relus.count()
    assert n == N, f"Kafka : {n} message(s) relu(s) au lieu de {N}"


def verifier_streaming(spark: SparkSession, execution: str) -> None:
    table, point = chemin("bronze", "_socle/flux"), chemin("checkpoints", "_socle/flux")
    flux = (spark.readStream.format("kafka").option("kafka.bootstrap.servers", kafka_bootstrap())
            .option("subscribe", TOPIC).option("startingOffsets", "earliest").load()
            .select(F.col("key").cast("string").alias("execution"), F.col("value").cast("string").alias("message"),
                    F.col("timestamp").alias("recu_le")))
    requete = (flux.writeStream.format("delta").option("checkpointLocation", point)
               .trigger(availableNow=True).start(table))
    requete.awaitTermination(180)
    if requete.exception():
        raise requete.exception()
    n = spark.read.format("delta").load(table).where(F.col("execution") == execution).count()
    assert n == N, f"Streaming : {n} ligne(s) dans la table Delta au lieu de {N}"


def verifier_delta(spark: SparkSession) -> None:
    table = chemin("silver", "_socle/table")
    spark.range(10).withColumn("version", F.lit(0)).write.format("delta").mode("overwrite").save(table)
    spark.range(10, 15).withColumn("version", F.lit(1)).write.format("delta").mode("append").save(table)
    n = spark.read.format("delta").load(table).count()
    assert n == 15, f"Delta : {n} ligne(s) au lieu de 15"
    versions = spark.sql(f"DESCRIBE HISTORY delta.`{table}`").count()
    assert versions == 2, f"Delta : {versions} version(s) dans l'historique au lieu de 2"
    n0 = spark.read.format("delta").option("versionAsOf", 0).load(table).count()
    assert n0 == 10, f"Delta (time travel) : {n0} ligne(s) dans la version 0 au lieu de 10"


def main() -> int:
    spark = session("verifier-socle")
    execution = uuid.uuid4().hex[:12]
    print(f"Spark {spark.version} · Kafka {kafka_bootstrap()} · exécution {execution}")
    controles = [
        ("Kafka : écriture et relecture du topic « socle »", lambda: verifier_kafka(spark, execution)),
        ("Structured Streaming : Kafka → table Delta dans MinIO", lambda: verifier_streaming(spark, execution)),
        ("Delta Lake : écriture, ajout, historique, time travel", lambda: verifier_delta(spark)),
    ]
    echecs = 0
    for titre, controle in controles:
        try:
            controle()
            print(f"  ✅ {titre}")
        except Exception as e:  # noqa: BLE001  (on veut voir tous les contrôles, même après un échec)
            echecs += 1
            print(f"  ❌ {titre}\n     {type(e).__name__} : {str(e).splitlines()[0][:300]}")
    for couche, table in (("bronze", "_socle"), ("checkpoints", "_socle"), ("silver", "_socle")):
        _supprimer(spark, chemin(couche, table))
    spark.stop()
    print("Socle prêt." if not echecs else f"{echecs} contrôle(s) en échec.")
    return 1 if echecs else 0


if __name__ == "__main__":
    sys.exit(main())
