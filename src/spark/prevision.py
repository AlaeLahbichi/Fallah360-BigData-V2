"""Étape 8 : prévisions M2 / M4 avec les modèles champion (MLflow), règles de risque et alertes.

Le même code sert au flux (src/spark/streaming.py, chaque micro-lot de mesures) et au backend (api/, étape 9) :

  charger_modeles()      modèles @champion du registre MLflow (Spark PipelineModel) + leurs réglages (seuil de
                         décision, fourchettes d'erreur), chargés UNE fois par processus
  previsions_debits()    mesures de débit (station, date) → facteurs gold (même SQL qu'à l'étape 6) → M2
  previsions_barrages()  réserves (barrage, date, source) → facteurs gold → M4
  alertes_sql()          règles de risque (params.yaml, section alertes) en Spark SQL
  publier()              MERGE dans gold/predictions et gold/alertes ; les alertes NOUVELLES partent aussi dans
                         le topic Kafka « alertes » (Node-RED, étape 12). Rejouer un micro-lot ne renvoie rien.

Une prévision du flux se calcule avec l'historique (silver) + les mesures déjà arrivées par le flux (silver/*_flux)
+ le micro-lot : les décalages et cumuls (J-1, J-7, 30 jours, saison) ont ainsi toujours leurs jours passés.
"""
from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import yaml
from delta.tables import DeltaTable
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

from src.spark import gold
from src.spark.session import RACINE, cacher, chemin, kafka_bootstrap, liberer

log = logging.getLogger("prevision")
PARAMS = yaml.safe_load((RACINE / "params.yaml").read_text(encoding="utf-8"))
HISTORIQUE_J = 400          # jours relus avant le lot : cumul de saison (≤ 365 j) + fenêtres de 30 j

COLONNES = ("modele string, lieu string, date date, date_prevue date, source string, valeur_j double, "
            "valeur_prevue double, bas double, haut double, probabilite_crue double, crue_prevue boolean, "
            "taux_prevu_pct double, capacite_mm3 double, version_modele string, predit_le timestamp")


@dataclass
class Modele:
    nom: str
    version: str
    pipeline: object
    tags: dict = field(default_factory=dict)
    run_id: str | None = None
    charge_le: str = field(default_factory=lambda: datetime.now(UTC).isoformat(timespec="seconds"))

    def tag(self, cle: str, defaut: float = 0.0) -> float:
        return float(self.tags.get(cle, defaut))


_CACHE: dict[str, Modele] = {}
_VERROU = threading.Lock()
# Un nouveau champion (réentraînement, promotion) est pris sans redémarrage : toutes les MODELES_VERIF_S secondes,
# on compare les versions de l'alias @champion à celles chargées. _CACHE est modifié sur place : l'API et le
# streaming, qui gardent une référence à ce dictionnaire, voient aussitôt les nouveaux modèles.
VERIF_S = float(os.getenv("MODELES_VERIF_S", "300"))
_VERIFIE_LE = [0.0]


def versions_champion(params: dict = PARAMS) -> dict[str, str | None]:
    """{"debit", "crue", "barrages"} → version portant l'alias @champion (None si aucune)."""
    from mlflow.exceptions import MlflowException
    from mlflow.tracking import MlflowClient

    client, alias, sortie = MlflowClient(), params["mlflow"]["alias"], {}
    for cle, nom in params["mlflow"]["modeles"].items():
        try:
            sortie[cle] = str(client.get_model_version_by_alias(nom, alias).version)
        except MlflowException:
            sortie[cle] = None
    return sortie
# Les requêtes débits et barrages tournent dans le même processus : leurs MERGE dans gold sont faits l'un après
# l'autre (deux MERGE simultanés sur une même table Delta se gêneraient : ConcurrentAppendException).
_VERROU_GOLD = threading.Lock()


def charger_modeles(params: dict = PARAMS, recharger: bool = False) -> dict[str, Modele]:
    """{"debit", "crue", "barrages"} → modèle @champion. Un modèle sans champion est simplement absent."""
    import mlflow.spark
    from mlflow.exceptions import MlflowException
    from mlflow.tracking import MlflowClient

    with _VERROU:
        os.environ.setdefault("MLFLOW_TRACKING_URI", "http://localhost:5000")
        if _CACHE and not recharger:
            if time.time() - _VERIFIE_LE[0] < VERIF_S:
                return _CACHE
            _VERIFIE_LE[0] = time.time()
            try:
                actuelles = versions_champion(params)
            except Exception as e:  # noqa: BLE001 — MLflow injoignable : on garde les modèles chargés
                log.warning("vérification des champions impossible : %s", e)
                return _CACHE
            if actuelles == {cle: (m.version if (m := _CACHE.get(cle)) else None) for cle in actuelles}:
                return _CACHE
            log.info("nouveau champion %s : rechargement des modèles", actuelles)
        client, alias = MlflowClient(), params["mlflow"]["alias"]
        tmp = Path(os.getenv("FELLAH_TMP", "/tmp")) / "fellah360-mlflow"
        tmp.mkdir(parents=True, exist_ok=True)
        nouveaux: dict[str, Modele] = {}
        for cle, nom in params["mlflow"]["modeles"].items():
            try:
                v = client.get_model_version_by_alias(nom, alias)
            except MlflowException as e:                           # pas encore de champion
                log.warning("pas de modèle %s@%s : %s", nom, alias, e)
                continue
            pipeline = mlflow.spark.load_model(f"models:/{nom}@{alias}", dfs_tmpdir=str(tmp))
            nouveaux[cle] = Modele(nom, str(v.version), pipeline, dict(v.tags), v.run_id)
            log.info("modèle chargé : %s v%s", nom, v.version)
        _CACHE.clear()                                   # remplacement en une fois, sur place
        _CACHE.update(nouveaux)
        _VERIFIE_LE[0] = time.time()
        return _CACHE


# --- vues : historique + flux + micro-lot --------------------------------------------------------------------------
def _lire(spark: SparkSession, couche: str, table: str) -> DataFrame | None:
    c = chemin(couche, table)
    return spark.read.format("delta").load(c) if DeltaTable.isDeltaTable(spark, c) else None


def _periode(lot: DataFrame) -> tuple:
    r = lot.agg(F.min("date").alias("a"), F.max("date").alias("b")).first()
    return r.a, r.b


def vues_contexte(spark: SparkSession, params: dict, debut, fin) -> str:
    """Vues meteo_cumuls et lieux limitées à [debut - HISTORIQUE_J, fin] (les cumuls de saison restent justes).
    Les noms portent un suffixe unique : les requêtes débits et barrages partagent la session Spark (threads)."""
    s = uuid.uuid4().hex[:8]
    borne = f"date BETWEEN date_sub(DATE '{debut}', {HISTORIQUE_J}) AND DATE '{fin}'"
    spark.read.format("delta").load(chemin("silver", "meteo")).where(borne).createOrReplaceTempView(f"meteo_ctx_{s}")
    spark.sql(gold.meteo_cumuls_sql(params, f"meteo_ctx_{s}")).createOrReplaceTempView(f"meteo_cumuls_ctx_{s}")
    spark.read.format("delta").load(chemin("silver", "lieux")).createOrReplaceTempView(f"lieux_ctx_{s}")
    return s


def _serie(spark: SparkSession, table: str, lot: DataFrame, cles: list[str], colonnes: list[str],
           debut, fin) -> DataFrame:
    """Historique silver ∪ silver/<table>_flux ∪ micro-lot ; à clé égale, le micro-lot puis le flux l'emportent."""
    borne = F.col("date").between(F.date_sub(F.lit(debut), HISTORIQUE_J), F.lit(fin))
    morceaux = [lot.select(*colonnes).withColumn("_rang", F.lit(0))]
    flux = _lire(spark, "silver", f"{table}_flux")
    if flux is not None:
        morceaux.append(flux.where(borne).select(*colonnes).withColumn("_rang", F.lit(1)))
    morceaux.append(spark.read.format("delta").load(chemin("silver", table)).where(borne)
                    .select(*colonnes).withColumn("_rang", F.lit(2)))
    tout = morceaux[0]
    for m in morceaux[1:]:
        tout = tout.unionByName(m)
    from pyspark.sql.window import Window
    w = Window.partitionBy(*cles).orderBy("_rang")
    return tout.withColumn("_n", F.row_number().over(w)).where("_n = 1").drop("_n", "_rang")


# --- prévisions --------------------------------------------------------------------------------------------------
def _maintenant() -> F.Column:
    return F.current_timestamp()


def predire_m2(features: DataFrame, modeles: dict[str, Modele], params: dict = PARAMS) -> DataFrame | None:
    """Facteurs gold M2 (une ligne par station et jour J) → prévisions du débit et de la crue de J+1."""
    if "debit" not in modeles or "crue" not in modeles:
        return None
    from pyspark.ml.functions import vector_to_array
    deb, crue = modeles["debit"], modeles["crue"]
    colonnes = [c for c in params["m2"]["facteurs"]["utilises"] if not c.endswith("_idx")]
    f = features.dropna(subset=colonnes)
    reg = deb.pipeline.transform(f).select("station", "date", "source", "debit_j",
                                           F.col("prediction").alias("p_log"))
    cls = (crue.pipeline.transform(f).select("station", "date", vector_to_array("probability")[1].alias("proba")))
    base = F.log1p("debit_j") + F.col("p_log")
    vers_debit = lambda x: F.greatest(F.expm1(x), F.lit(0.0))
    sec = F.greatest(F.col("debit_j"), vers_debit(base)) < 1          # même régime qu'à l'entraînement
    q = lambda nom: F.when(sec, F.lit(deb.tag(f"residu_sec_{nom}"))).otherwise(F.lit(deb.tag(f"residu_ecoulement_{nom}")))
    seuil = crue.tag("seuil_decision", 0.5)
    return (reg.join(cls, ["station", "date"])
            .select(F.lit("M2").alias("modele"), F.col("station").alias("lieu"), "date",
                    F.date_add("date", 1).alias("date_prevue"), "source",
                    F.col("debit_j").alias("valeur_j"), vers_debit(base).alias("valeur_prevue"),
                    # fourchette 10 %–90 % élargie si besoin pour contenir la prévision (en régime sec, le modèle
                    # surestime un peu : les deux quantiles des résidus de validation y sont négatifs)
                    vers_debit(F.least(base, base + q("q10"))).alias("bas"),
                    vers_debit(F.greatest(base, base + q("q90"))).alias("haut"),
                    F.col("proba").alias("probabilite_crue"), (F.col("proba") >= seuil).alias("crue_prevue"),
                    F.lit(None).cast("double").alias("taux_prevu_pct"),
                    F.lit(None).cast("double").alias("capacite_mm3"),
                    F.lit(f"{deb.nom} v{deb.version} · {crue.nom} v{crue.version}").alias("version_modele"),
                    _maintenant().alias("predit_le")))


def predire_m4(features: DataFrame, modeles: dict[str, Modele], params: dict = PARAMS) -> DataFrame | None:
    """Facteurs gold M4 (une ligne par barrage, jour J, source) → réserve prévue à J+7."""
    if "barrages" not in modeles:
        return None
    m = modeles["barrages"]
    colonnes = [c for c in params["m4"]["facteurs"]["utilises"] if not c.endswith("_idx")]
    h = params["m4"]["horizon_j"]
    cap = F.col("capacite_mm3")
    borner = lambda x: F.least(F.greatest(x, F.lit(0.0)), cap)
    a = m.tag("amortissement", 1.0)                 # calé sur le réel d'août à l'entraînement
    reserve = lambda d: borner(F.col("reserve_j") + (F.lit(a) * F.col("prediction") + F.lit(d)) * cap)
    return (m.pipeline.transform(features.dropna(subset=colonnes))
            .select(F.lit("M4").alias("modele"), F.col("barrage").alias("lieu"), "date",
                    F.date_add("date", h).alias("date_prevue"), "source",
                    F.col("reserve_j").alias("valeur_j"), reserve(0.0).alias("valeur_prevue"),
                    reserve(min(m.tag("residu_rel_q10"), 0.0)).alias("bas"),
                    reserve(max(m.tag("residu_rel_q90"), 0.0)).alias("haut"),
                    F.lit(None).cast("double").alias("probabilite_crue"),
                    F.lit(None).cast("boolean").alias("crue_prevue"),
                    (100 * reserve(0.0) / cap).alias("taux_prevu_pct"), cap.alias("capacite_mm3"),
                    F.lit(f"{m.nom} v{m.version}").alias("version_modele"), _maintenant().alias("predit_le")))


def previsions_debits(spark: SparkSession, lot: DataFrame, modeles: dict, params: dict = PARAMS) -> DataFrame | None:
    """lot : lieu, date, debit_m3s, source (stations de débit). Rend les prévisions M2 de ces jours."""
    lot = lot.where(F.col("lieu").isin(params["m2"]["stations"]))
    if lot.isEmpty():
        return None
    debut, fin = _periode(lot)
    s = vues_contexte(spark, params, debut, fin)
    _serie(spark, "debits", lot, ["lieu", "date"], ["lieu", "date", "debit_m3s", "source"], debut, fin) \
        .createOrReplaceTempView(f"debits_ctx_{s}")
    p = {**params, "m2": {**params["m2"], "debut": str(debut)}}
    f = spark.sql(gold.features_m2_sql(p, f"debits_ctx_{s}", f"meteo_cumuls_ctx_{s}"))
    f = f.join(lot.select(F.col("lieu").alias("station"), "date"), ["station", "date"])
    return predire_m2(f, modeles, params)


def previsions_barrages(spark: SparkSession, lot: DataFrame, modeles: dict,
                        params: dict = PARAMS) -> DataFrame | None:
    """lot : lieu, date, reserve_mm3, taux_remplissage_pct, source. Rend les prévisions M4 de ces jours."""
    if lot.isEmpty():
        return None
    debut, fin = _periode(lot)
    s = vues_contexte(spark, params, debut, fin)
    colonnes = ["lieu", "date", "reserve_mm3", "taux_remplissage_pct", "source"]
    _serie(spark, "barrages", lot, ["lieu", "date", "source"], colonnes, debut, fin) \
        .createOrReplaceTempView(f"barrages_ctx_{s}")
    f = spark.sql(gold.features_m4_sql(params, f"barrages_ctx_{s}", f"lieux_ctx_{s}", f"meteo_cumuls_ctx_{s}"))
    f = f.join(lot.select(F.col("lieu").alias("barrage"), "date", "source"), ["barrage", "date", "source"])
    return predire_m4(f, modeles, params)


# --- règles de risque ---------------------------------------------------------------------------------------------
def alertes_sql(params: dict = PARAMS, vue: str = "previsions_lot", lieux: str = "lieux_alertes") -> str:
    """Sans CTE : Spark 4 refuse une CTE référencée deux fois sur un plan issu d'un modèle ML
    (PLAN_VALIDATION_FAILED_RULE_IN_BATCH, ReplaceCTERefWithRepartition)."""
    a = params["alertes"]
    c, r = a["crue"], a["reserve"]
    n = f"(SELECT p.*, coalesce(l.nom, p.lieu) AS nom_lieu FROM {vue} p LEFT JOIN {lieux} l ON l.lieu = p.lieu)"
    return f"""
    SELECT concat_ws('|', type, lieu, CAST(date_prevue AS STRING)) AS id, type, niveau, modele, lieu, nom_lieu,
           date, date_prevue, source, valeur_prevue, probabilite_crue, taux_prevu_pct, message, version_modele,
           current_timestamp() AS cree_le
    FROM (
      SELECT *, 'crue' AS type,
             CASE WHEN probabilite_crue >= {c['critique_proba']} THEN 'critique'
                  WHEN crue_prevue OR probabilite_crue >= {c['vigilance_proba']} THEN 'vigilance' END AS niveau,
             format_string('Crue possible à %s le %s : probabilité %d %%, débit prévu %.1f m³/s (%.1f à %.1f).',
                           nom_lieu, CAST(date_prevue AS STRING), CAST(round(100 * probabilite_crue) AS INT),
                           valeur_prevue, bas, haut) AS message
      FROM {n} WHERE modele = 'M2'
      UNION ALL
      SELECT *, CASE WHEN taux_prevu_pct < {r['vigilance_pct']} THEN 'reserve_basse' ELSE 'baisse_rapide' END,
             CASE WHEN taux_prevu_pct < {r['critique_pct']} THEN 'critique'
                  WHEN taux_prevu_pct < {r['vigilance_pct']} THEN 'vigilance'
                  WHEN 100 * (valeur_j - valeur_prevue) / capacite_mm3 >= {r['baisse_rapide_pct']}
                       THEN 'vigilance' END,
             format_string('Barrage %s le %s : réserve prévue %.1f Mm³ (%.0f %% de la capacité), %.1f au jour J.',
                           nom_lieu, CAST(date_prevue AS STRING), valeur_prevue, taux_prevu_pct, valeur_j)
      FROM {n} WHERE modele = 'M4'
    ) WHERE niveau IS NOT NULL
    """


# --- écriture ------------------------------------------------------------------------------------------------------
def _merge(spark: SparkSession, df: DataFrame, table: str, cles: list[str], mise_a_jour: bool = True) -> None:
    dest = chemin("gold", table)
    if not DeltaTable.isDeltaTable(spark, dest):
        df.limit(0).write.format("delta").partitionBy("modele").save(dest)
    fusion = (DeltaTable.forPath(spark, dest).alias("c")
              .merge(df.alias("n"), " AND ".join(f"c.{k} = n.{k}" for k in cles)))
    fusion = fusion.whenMatchedUpdateAll() if mise_a_jour else fusion
    fusion.whenNotMatchedInsertAll().execute()


def publier(spark: SparkSession, previsions: DataFrame | None, params: dict = PARAMS,
            kafka: bool = True) -> dict:
    """MERGE des prévisions et des alertes dans gold ; les alertes nouvelles partent dans Kafka. Idempotent."""
    if previsions is None:
        return {"previsions": 0, "alertes": 0, "nouvelles": 0}
    previsions = previsions.transform(cacher)
    n = previsions.count()
    if n == 0:
        return {"previsions": 0, "alertes": 0, "nouvelles": 0}
    tables = params["gold"]["tables"]
    with _VERROU_GOLD:
        return _publier(spark, previsions, n, tables, params, kafka)


def _publier(spark: SparkSession, previsions: DataFrame, n: int, tables: dict, params: dict, kafka: bool) -> dict:
    _merge(spark, previsions, tables["predictions"], ["modele", "lieu", "date", "source"])

    s = uuid.uuid4().hex[:8]
    previsions.createOrReplaceTempView(f"previsions_lot_{s}")
    spark.read.format("delta").load(chemin("silver", "lieux")).createOrReplaceTempView(f"lieux_alertes_{s}")
    alertes = spark.sql(alertes_sql(params, f"previsions_lot_{s}", f"lieux_alertes_{s}")).transform(cacher)
    dest = chemin("gold", tables["alertes"])
    if DeltaTable.isDeltaTable(spark, dest):
        nouvelles = alertes.join(spark.read.format("delta").load(dest).select("id"), "id", "left_anti")
    else:
        nouvelles = alertes
    nouvelles = nouvelles.transform(cacher)
    n_nouvelles = nouvelles.count()
    if alertes.count():
        _merge(spark, alertes, tables["alertes"], ["id"], mise_a_jour=False)
    if kafka and n_nouvelles:
        (nouvelles.select(F.col("lieu").alias("key"),
                          F.to_json(F.struct(*[F.col(c) for c in nouvelles.columns])).alias("value"))
         .write.format("kafka").option("kafka.bootstrap.servers", kafka_bootstrap())
         .option("topic", params["alertes"]["topic"]).save())
    resultat = {"previsions": n, "alertes": alertes.count(), "nouvelles": n_nouvelles}
    liberer(previsions, alertes, nouvelles)
    return resultat


def traiter_lot(type_: str):
    """Fonction appelée après le MERGE silver de chaque micro-lot (streaming.py) : prévoir, publier."""
    def apres(lot: DataFrame, id_lot: int) -> None:
        spark = lot.sparkSession
        modeles = charger_modeles()
        if not modeles:
            log.warning("aucun modèle champion : pas de prévision pour le lot %s", id_lot)
            return
        calcul = previsions_debits if type_ == "debits" else previsions_barrages
        r = publier(spark, calcul(spark, lot, modeles))
        if r["previsions"]:
            print(f"  lot {id_lot} {type_} : {r['previsions']} prévisions, {r['alertes']} alertes "
                  f"({r['nouvelles']} nouvelles → Kafka)", flush=True)
    return apres
