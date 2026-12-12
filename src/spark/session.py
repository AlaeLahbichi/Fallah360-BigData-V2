"""Session Spark du projet, la même pour tous les traitements (streaming, Spark SQL, MLlib, backend).

En local, la session est configurée pour :
  - Delta Lake (format des couches silver et gold) ;
  - MinIO, le data lake compatible S3 (buckets bronze / silver / gold / checkpoints), par le connecteur s3a ;
  - Kafka (topics debits, barrages, alertes), par le connecteur spark-sql-kafka.
Les connecteurs sont téléchargés depuis Maven Central au premier lancement, puis gardés en cache (~/.ivy2).

Sur Databricks, la session existe déjà : on la reprend telle quelle et les chemins pointent vers un Volume.

Réglages (.env, lu automatiquement s'il n'est pas déjà chargé) :
  S3_ENDPOINT (http://localhost:9000), AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY (ou MINIO_ROOT_USER / _PASSWORD),
  KAFKA_BOOTSTRAP (localhost:9094), SPARK_MASTER (local[*]), SPARK_DRIVER_MEMORY (4g),
  FELLAH_VOLUME (Databricks : /Volumes/fellah360/hydrotwin/donnees).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from pyspark.sql import SparkSession

RACINE = Path(__file__).resolve().parents[2]
VERSION_SPARK = "4.2.0"
VERSION_HADOOP = "3.5.0"           # celle des jars livrés avec PySpark 4.2.0 (hadoop-client-api-3.5.0.jar)
PAQUETS = [
    f"org.apache.spark:spark-sql-kafka-0-10_2.13:{VERSION_SPARK}",
    f"org.apache.hadoop:hadoop-aws:{VERSION_HADOOP}",
]
COUCHES = ("bronze", "silver", "gold", "checkpoints")


def charger_env(fichier: Path = RACINE / ".env") -> None:
    """Charge les variables de .env qui ne sont pas déjà définies (notebook, script lancé à la main)."""
    if not fichier.exists():
        return
    for ligne in fichier.read_text(encoding="utf-8").splitlines():
        ligne = ligne.strip()
        if not ligne or ligne.startswith("#") or "=" not in ligne:
            continue
        cle, valeur = ligne.split("=", 1)
        os.environ.setdefault(cle.strip(), valeur.strip().strip('"').strip("'"))


def sur_databricks() -> bool:
    return "DATABRICKS_RUNTIME_VERSION" in os.environ


def cacher(df):
    """df.cache() ; sur Databricks serverless (Spark Connect), où le cache est interdit, df tel quel.
    S'emploie avec transform : df.transform(cacher)."""
    return df if sur_databricks() else df.cache()


def liberer(*dfs) -> None:
    """unpersist() des DataFrames mis en cache par cacher (rien sur Databricks)."""
    if not sur_databricks():
        for df in dfs:
            df.unpersist()


def kafka_bootstrap() -> str:
    return os.getenv("KAFKA_BOOTSTRAP", "localhost:9094")


def chemin(couche: str, table: str) -> str:
    """Emplacement d'une table : s3a://<couche>/<table> en local, un dossier du Volume sur Databricks."""
    if couche not in COUCHES:
        raise ValueError(f"couche inconnue : {couche} (attendu : {', '.join(COUCHES)})")
    if sur_databricks():
        return f"{os.getenv('FELLAH_VOLUME', '/Volumes/fellah360/hydrotwin/donnees')}/{couche}/{table}"
    return f"s3a://{couche}/{table}"


def session(nom: str = "fellah360") -> SparkSession:
    """Rend la session Spark (la crée au premier appel, la réutilise ensuite)."""
    if sur_databricks():
        return SparkSession.builder.getOrCreate()

    from delta import configure_spark_with_delta_pip

    charger_env()
    # les workers Python (UDF pandas, applyInPandas) utilisent le même interpréteur que le driver (.venv),
    # même si PYSPARK_PYTHON pointe ailleurs dans le shell (autre projet)
    os.environ["PYSPARK_PYTHON"] = os.environ["PYSPARK_DRIVER_PYTHON"] = sys.executable
    cle = os.getenv("AWS_ACCESS_KEY_ID") or os.getenv("MINIO_ROOT_USER", "")
    secret = os.getenv("AWS_SECRET_ACCESS_KEY") or os.getenv("MINIO_ROOT_PASSWORD", "")
    constructeur = (
        SparkSession.builder.appName(nom)
        .master(os.getenv("SPARK_MASTER", "local[*]"))
        .config("spark.driver.memory", os.getenv("SPARK_DRIVER_MEMORY", "4g"))
        .config("spark.sql.session.timeZone", "UTC")         # des dates journalières : aucun décalage horaire
        .config("spark.sql.shuffle.partitions", os.getenv("SPARK_PARTITIONS", "8"))
        .config("spark.ui.showConsoleProgress", "false")
        # Les requêtes gold empilent des dizaines de colonnes de fenêtre : l'inférence des contraintes du planificateur
        # (simple optimisation) y croît de façon explosive et épuise la mémoire du driver. On la coupe.
        .config("spark.sql.constraintPropagation.enabled", "false")
        # Delta Lake
        .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
        .config("spark.sql.catalog.spark_catalog", "org.apache.spark.sql.delta.catalog.DeltaCatalog")
        # MinIO par le connecteur s3a (adresses « chemin » : http://minio:9000/<bucket>/..., sans TLS en local)
        .config("spark.hadoop.fs.s3a.impl", "org.apache.hadoop.fs.s3a.S3AFileSystem")
        .config("spark.hadoop.fs.s3a.endpoint", os.getenv("S3_ENDPOINT", "http://localhost:9000"))
        .config("spark.hadoop.fs.s3a.endpoint.region", "us-east-1")
        .config("spark.hadoop.fs.s3a.access.key", cle)
        .config("spark.hadoop.fs.s3a.secret.key", secret)
        .config("spark.hadoop.fs.s3a.path.style.access", "true")
        .config("spark.hadoop.fs.s3a.connection.ssl.enabled", "false")
        .config("spark.hadoop.fs.s3a.aws.credentials.provider",
                "org.apache.hadoop.fs.s3a.SimpleAWSCredentialsProvider")
    )
    spark = configure_spark_with_delta_pip(constructeur, extra_packages=PAQUETS).getOrCreate()
    spark.sparkContext.setLogLevel(os.getenv("SPARK_LOG_LEVEL", "WARN"))
    return spark
