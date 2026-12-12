"""Étape 7 : modèles Spark MLlib M2 et M4, suivis dans MLflow (expérience, métriques, registre, alias champion).

  M2 · débit de J+1 (m2_debit_spark)  GBTRegressor de la correction à la persistance, en log :
       log(1 + débit J+1) − log(1 + débit J). Une crue de 900 m³/s ne domine pas l'erreur, et le modèle part de
       « demain comme aujourd'hui » pour apprendre ce qui change (pluie, montée de l'oued…)
  M2 · crue de J+1 (m2_crue_spark)    RandomForestClassifier, poids des classes équilibrés (≈ 2 % de jours de crue)
       + seuil de décision choisi sur la validation (F1 maximal)
       Réel seulement. Découpage chronologique par saison : entraînement 1981-2015 (validation croisée, une saison
       entière toujours dans le même pli), validation 2016-2019 (seuil, fourchette), test 2020-2023 (évaluation).
  M4 · réserve à J+7 (m4_barrages_spark)  GBTRegressor sur la variation à 7 jours rapportée à la capacité : un même modèle
       pour des barrages de 12 à 57 Mm³. Entraîné sur le SIMULÉ (années < annee_validation, validation croisée par
       années) ; sur le RÉEL, août cale la fourchette d'erreur et septembre → novembre sert à l'évaluation.

Portes de qualité, fixées avant l'entraînement (le modèle n'est promu @champion que s'il les passe ; sinon la version
est enregistrée et le champion précédent reste servi) :
  m2_debit_spark   RMSE ET MAE du test (en m³/s) < persistance. (Une première porte en échelle log a été
                   abandonnée : sur les jours à sec, la persistance y est exacte et masque les crues.)
  m2_crue_spark    rappel du test ≥ persistance ET AUC-PR ≥ 2 × taux de crue du test (mieux que le hasard) ;
                   on suit aussi le rappel des DÉBUTS de crue (débit de J < seuil), que la persistance rate toujours
  m4_barrages_spark  MAE de l'évaluation réelle < persistance
La version Delta des tables gold lues est notée dans MLflow (reproductibilité).

Accélération : Spark MLlib ne calcule que sur CPU (pas de backend GPU Metal sur Mac) ; on utilise tous les cœurs
(local[*]), les données en cache, des grilles courtes et `parallelism` (plusieurs modèles de la grille en même temps).
Usage : python -m src.spark.entrainement [--modeles m2 m4]
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import time
from pathlib import Path

import mlflow
import mlflow.spark
import yaml
from mlflow.tracking import MlflowClient
from pyspark.ml import Pipeline, PipelineModel
from pyspark.ml.classification import RandomForestClassifier
from pyspark.ml.evaluation import BinaryClassificationEvaluator, RegressionEvaluator
from pyspark.ml.feature import StringIndexer, VectorAssembler
from pyspark.ml.functions import vector_to_array
from pyspark.ml.regression import GBTRegressor
from pyspark.ml.tuning import CrossValidator, ParamGridBuilder
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

from src.spark.gold import destination, version_delta
from src.spark.session import RACINE, session

log = logging.getLogger("entrainement")
RAPPORT = RACINE / "reports" / "mllib" / "metriques.json"


# --- outils communs ------------------------------------------------------------------------------------------------
def lire_gold(spark: SparkSession, params: dict, cle: str) -> tuple[DataFrame, int, str]:
    chemin = destination(params, cle)
    version = version_delta(spark, chemin)
    df = spark.read.format("delta").option("versionAsOf", version).load(chemin)
    return df, version, chemin


def indexeurs(categoriels: list[str]) -> list[StringIndexer]:
    return [StringIndexer(inputCol=c, outputCol=f"{c}_idx", handleInvalid="keep") for c in categoriels]


def grille(estimateur, conf: dict) -> list:
    g = ParamGridBuilder()
    for nom, valeurs in conf.items():
        g = g.addGrid(estimateur.getParam(nom), valeurs)
    return g.build()


def validation_croisee(pipeline: Pipeline, estimateur, conf_grille: dict, evaluateur, conf: dict) -> CrossValidator:
    return CrossValidator(estimator=pipeline, estimatorParamMaps=grille(estimateur, conf_grille),
                          evaluator=evaluateur, foldCol="pli", numFolds=conf["plis_cv"],
                          parallelism=conf["parallelisme"],
                          seed=conf["graine"], collectSubModels=False)


def meilleurs_params(cv_modele, estimateur) -> tuple[dict, list[dict]]:
    """Paramètres retenus et score moyen de chaque point de la grille."""
    cartes = cv_modele.getEstimatorParamMaps()
    scores = [{"params": {p.name: v for p, v in c.items()}, "score_cv": round(float(s), 5)}
              for c, s in zip(cartes, cv_modele.avgMetrics, strict=True)]
    modele = cv_modele.bestModel.stages[-1]
    retenus = {p: modele.getOrDefault(modele.getParam(p)) for p in estimateur_params(estimateur)}
    return retenus, scores


def estimateur_params(estimateur) -> list[str]:
    noms = ["maxDepth", "stepSize", "maxIter", "numTrees", "minInstancesPerNode", "subsamplingRate", "maxBins"]
    return [n for n in noms if estimateur.hasParam(n)]


def importances(modele: PipelineModel, colonnes: list[str]) -> dict:
    imp = modele.stages[-1].featureImportances.toArray()
    return dict(sorted(((c, round(float(v), 4)) for c, v in zip(colonnes, imp, strict=True)),
                       key=lambda x: -x[1]))


def metriques_regression(df: DataFrame, label: str, prediction: str) -> dict:
    ev = RegressionEvaluator(labelCol=label, predictionCol=prediction)
    return {m: round(float(ev.evaluate(df, {ev.metricName: m})), 4) for m in ("rmse", "mae", "r2")} | {
        "n": df.count()}


def metriques_classification(df: DataFrame, proba: str, label: str, seuil: float) -> dict:
    r = (df.select(F.col(label).cast("int").alias("y"), (F.col(proba) >= seuil).cast("int").alias("p"))
         .agg(F.sum(F.col("y") * F.col("p")).alias("vp"), F.sum((1 - F.col("y")) * F.col("p")).alias("fp"),
              F.sum(F.col("y") * (1 - F.col("p"))).alias("fn"), F.count("*").alias("n")).first())
    vp, fp, fn = r.vp or 0, r.fp or 0, r.fn or 0
    precision = vp / (vp + fp) if vp + fp else 0.0
    rappel = vp / (vp + fn) if vp + fn else 0.0
    f1 = 2 * precision * rappel / (precision + rappel) if precision + rappel else 0.0
    sortie = {"precision": round(precision, 4), "rappel": round(rappel, 4), "f1": round(f1, 4),
              "vrais_positifs": vp, "faux_positifs": fp, "faux_negatifs": fn, "n": r.n}
    if proba != "persistance":
        for nom, metrique in (("auc_pr", "areaUnderPR"), ("auc_roc", "areaUnderROC")):
            ev = BinaryClassificationEvaluator(labelCol=label, rawPredictionCol=proba, metricName=metrique)
            sortie[nom] = round(float(ev.evaluate(df.withColumn(label, F.col(label).cast("double")))), 4)
    return sortie


def seuil_f1(df: DataFrame, proba: str, label: str) -> float:
    """Seuil de décision qui maximise le F1 (choisi sur la validation, jamais sur le test)."""
    candidats = [round(0.05 * i, 2) for i in range(1, 20)]
    return max(candidats, key=lambda s: metriques_classification(df, proba, label, s)["f1"])


def enregistrer(modele: PipelineModel, nom: str, promu: bool, alias: str, tags: dict) -> str:
    """Enregistre le modèle dans le registre ; alias champion seulement si la porte de qualité est passée."""
    info = mlflow.spark.log_model(modele, "modele", registered_model_name=nom)
    client = MlflowClient()
    version = str(info.registered_model_version)
    for cle, valeur in tags.items():
        client.set_model_version_tag(nom, version, cle, str(valeur))
    if promu:
        client.set_registered_model_alias(nom, alias, version)
    log.info("%s v%s enregistré%s", nom, version, f" et promu @{alias}" if promu else " (champion inchangé)")
    return version


def journaliser(params_run: dict, metriques: dict, artefacts: dict) -> None:
    mlflow.log_params({k: (json.dumps(v) if isinstance(v, (list, dict)) else v) for k, v in params_run.items()})
    plat = {}
    for jeu, valeurs in metriques.items():
        for k, v in valeurs.items():
            if isinstance(v, (int, float)):
                plat[f"{jeu}_{k}"] = v
    mlflow.log_metrics(plat)
    for nom, contenu in artefacts.items():
        mlflow.log_dict(contenu, f"{nom}.json")


# --- M2 ------------------------------------------------------------------------------------------------------------
def donnees_m2(spark: SparkSession, params: dict) -> tuple[DataFrame, dict]:
    m2 = params["m2"]
    df, version, chemin = lire_gold(spark, params, "features_m2")
    colonnes = [c for c in m2["facteurs"]["utilises"] if not c.endswith("_idx")]
    s = m2["split"]
    k = m2["entrainement"]["plis_cv"]
    df = (df.where("source = 'reel' AND source_cible = 'reel'")
          .dropna(subset=[*colonnes, "debit_j1"])
          .withColumn("label_log", F.log1p("debit_j1"))
          .withColumn("label", F.col("label_log") - F.log1p("debit_j"))
          .withColumn("crue_j1", F.col("crue_j1").cast("double"))
          .withColumn("jeu", F.when(F.col("saison") <= s["fin_train"], "train")
                      .when(F.col("saison") <= s["fin_validation"], "validation")
                      .when(F.col("saison") <= s["fin_test"], "test"))
          .where("jeu IS NOT NULL")
          .withColumn("pli", (F.col("saison") % k).cast("int"))
          .cache())
    return df, {"gold_features_m2": chemin, "gold_features_m2_version": version}


def entrainer_m2(spark: SparkSession, params: dict) -> dict:
    m2, conf_ml = params["m2"], params["mlflow"]
    conf = m2["entrainement"]
    df, source = donnees_m2(spark, params)
    train, val, test = (df.where(f"jeu = '{j}'") for j in ("train", "validation", "test"))
    colonnes = m2["facteurs"]["utilises"]
    pretraitement = [*indexeurs(m2["facteurs"]["categoriels"]),
                     VectorAssembler(inputCols=colonnes, outputCol="features")]
    tailles = {j: df.where(f"jeu = '{j}'").count() for j in ("train", "validation", "test")}
    resultats = {}

    # --- régression du débit de J+1 ---
    r = conf["regression"]
    gbt = GBTRegressor(labelCol="label", featuresCol="features", maxIter=r["max_iter"], seed=conf["graine"],
                       subsamplingRate=0.8, maxBins=32, cacheNodeIds=True)
    debut = time.time()
    cv = validation_croisee(Pipeline(stages=[*pretraitement, gbt]), gbt, r["grille"],
                            RegressionEvaluator(labelCol="label", metricName="rmse"), conf).fit(train)
    modele = cv.bestModel
    duree = round(time.time() - debut, 1)
    predire = lambda d: (modele.transform(d)
                         .withColumn("pred_log", F.log1p("debit_j") + F.col("prediction"))
                         .withColumn("debit_pred", F.greatest(F.expm1("pred_log"), F.lit(0.0)))
                         .withColumn("residu_log", F.col("label") - F.col("prediction"))
                         # régime de la fourchette : oued à sec si le débit du jour ET le débit prévu sont < 1 m³/s
                         .withColumn("regime", F.when(F.greatest("debit_j", "debit_pred") >= 1, "ecoulement")
                                     .otherwise("sec")))
    p_val, p_test = predire(val).cache(), predire(test).cache()
    # fourchette 10 %–90 % des résidus de la validation, par régime (oued à sec / en écoulement)
    fourchette = {reg: p_val.where(f"regime = '{reg}'").approxQuantile("residu_log", [0.1, 0.9], 0.001)
                  for reg in ("sec", "ecoulement")}
    couverture = p_test.join(spark.createDataFrame([(k, *v) for k, v in fourchette.items()], "regime string, "
                                                   "q10 double, q90 double"), "regime") \
        .where(F.col("residu_log").between(F.col("q10"), F.col("q90"))).count() / p_test.count()
    metriques = {
        "validation": metriques_regression(p_val, "debit_j1", "debit_pred"),
        "test": metriques_regression(p_test, "debit_j1", "debit_pred"),
        "test_log": metriques_regression(p_test, "label_log", "pred_log"),
        "test_persistance": metriques_regression(p_test, "debit_j1", "debit_j"),
        "test_persistance_log": metriques_regression(p_test.withColumn("p", F.log1p("debit_j")), "label_log", "p"),
    }
    metriques["test"]["couverture_fourchette_80"] = round(couverture, 3)
    retenus, scores = meilleurs_params(cv, gbt)
    promu = (metriques["test"]["rmse"] < metriques["test_persistance"]["rmse"]
             and metriques["test"]["mae"] < metriques["test_persistance"]["mae"])
    tags_fourchette = {f"residu_{reg}_{q}": round(v, 5) for reg, (q10, q90) in fourchette.items()
                       for q, v in (("q10", q10), ("q90", q90))}
    with mlflow.start_run(run_name="m2_debit", tags={"etape": "7", "modele": "M2", "cible": "debit_j1"}):
        journaliser({**source, **retenus, "algorithme": "GBTRegressor",
                     "cible": "log1p(debit_j1) - log1p(debit_j)", "grille": r["grille"], "plis_cv": conf["plis_cv"],
                     "facteurs": colonnes, "duree_cv_s": duree, **{f"lignes_{j}": n for j, n in tailles.items()},
                     **tags_fourchette, "porte_qualite": "rmse et mae du test (m3/s) < persistance"},
                    metriques, {"grille_cv": scores, "importances": importances(modele, colonnes)})
        version = enregistrer(modele, conf_ml["modeles"]["debit"], promu, conf_ml["alias"],
                              {**tags_fourchette, "porte_qualite": "passee" if promu else "refusee"})
    resultats["m2_debit"] = {"version": version, "promu": promu, "duree_cv_s": duree, "params": retenus,
                             "metriques": metriques, "fourchette_residu_log": fourchette, "lignes": tailles}

    # --- classification crue de J+1 (classes déséquilibrées : poids) ---
    c = conf["classification"]
    n_pos, n = train.where("crue_j1 = 1").count(), train.count()
    poids_pos, poids_neg = n / (2 * n_pos), n / (2 * (n - n_pos))
    ponderer = lambda d: d.withColumn("poids", F.when(F.col("crue_j1") == 1, poids_pos).otherwise(poids_neg))
    rf = RandomForestClassifier(labelCol="crue_j1", featuresCol="features", weightCol="poids",
                                numTrees=c["num_trees"], seed=conf["graine"], subsamplingRate=0.8,
                                featureSubsetStrategy="sqrt", maxBins=32, cacheNodeIds=True)
    debut = time.time()
    cv = validation_croisee(Pipeline(stages=[*pretraitement, rf]), rf, c["grille"],
                            BinaryClassificationEvaluator(labelCol="crue_j1", metricName="areaUnderPR"),
                            conf).fit(ponderer(train))
    modele = cv.bestModel
    duree = round(time.time() - debut, 1)
    predire = lambda d: (modele.transform(d).withColumn("proba", vector_to_array("probability")[1])
                         .withColumn("persistance", (F.col("debit_j") >= m2["seuil_crue_m3s"]).cast("double")))
    p_val, p_test = predire(val).cache(), predire(test).cache()
    seuil = seuil_f1(p_val, "proba", "crue_j1")
    metriques = {
        "validation": metriques_classification(p_val, "proba", "crue_j1", seuil),
        "test": metriques_classification(p_test, "proba", "crue_j1", seuil),
        "test_persistance": metriques_classification(p_test, "persistance", "crue_j1", 0.5),
    }
    seuil_crue = m2["seuil_crue_m3s"]
    debuts = p_test.where(f"crue_j1 = 1 AND debit_j < {seuil_crue}")
    n_debuts = debuts.count()
    metriques["test"]["debuts_crue"] = n_debuts
    metriques["test"]["rappel_debuts_crue"] = round(debuts.where(f"proba >= {seuil}").count() / n_debuts, 4) \
        if n_debuts else 0.0
    metriques["test_persistance"]["rappel_debuts_crue"] = 0.0
    taux = p_test.agg(F.avg("crue_j1")).first()[0]
    metriques["test"]["taux_crue"] = round(taux, 5)
    retenus, scores = meilleurs_params(cv, rf)
    promu = (metriques["test"]["rappel"] >= metriques["test_persistance"]["rappel"]
             and metriques["test"]["auc_pr"] >= 2 * taux)
    with mlflow.start_run(run_name="m2_crue", tags={"etape": "7", "modele": "M2", "cible": "crue_j1"}):
        journaliser({**source, **retenus, "algorithme": "RandomForestClassifier", "cible": "crue_j1",
                     "grille": c["grille"], "plis_cv": conf["plis_cv"], "facteurs": colonnes, "duree_cv_s": duree,
                     "poids_crue": round(poids_pos, 3), "poids_sans_crue": round(poids_neg, 3),
                     "seuil_decision": seuil, **{f"lignes_{j}": n for j, n in tailles.items()},
                     "porte_qualite": "rappel_test >= persistance et auc_pr >= 2 x taux de crue"},
                    metriques, {"grille_cv": scores, "importances": importances(modele, colonnes)})
        version = enregistrer(modele, conf_ml["modeles"]["crue"], promu, conf_ml["alias"],
                              {"seuil_decision": seuil, "porte_qualite": "passee" if promu else "refusee"})
    resultats["m2_crue"] = {"version": version, "promu": promu, "duree_cv_s": duree, "params": retenus,
                            "metriques": metriques, "seuil_decision": seuil, "crues_train": n_pos}
    return resultats


# --- M4 ------------------------------------------------------------------------------------------------------------
def entrainer_m4(spark: SparkSession, params: dict) -> dict:
    m4, conf_ml = params["m4"], params["mlflow"]
    conf = m4["entrainement"]
    df, version_gold, chemin = lire_gold(spark, params, "features_m4")
    colonnes = m4["facteurs"]["utilises"]
    bruts = [x for x in colonnes if not x.endswith("_idx")]
    df = df.dropna(subset=[*bruts, "reserve_j7"]).withColumn("pli", (F.col("annee") % conf["plis_cv"]).cast("int"))
    annee_val = m4["annee_validation"]
    train = df.where(f"source = 'simule' AND annee < {annee_val}").cache()
    val = df.where(f"source = 'simule' AND annee >= {annee_val}").cache()
    sr = m4["split_reel"]
    entre = lambda bornes: (f"source = 'reel' AND date BETWEEN DATE '{bornes[0]}' AND DATE '{bornes[1]}' "
                            f"AND date_add(date, {m4['horizon_j']}) <= DATE '{bornes[1]}'")
    calage = df.where(entre(sr["calage"])).cache()
    reel = df.where(entre(sr["evaluation"])).cache()
    tailles = {"train_simule": train.count(), "validation_simulee": val.count(), "calage_reel": calage.count(),
               "evaluation_reelle": reel.count()}

    r = conf["regression"]
    gbt = GBTRegressor(labelCol="delta_7j_rel", featuresCol="features", maxIter=r["max_iter"],
                       seed=conf["graine"], subsamplingRate=0.8, maxBins=32, cacheNodeIds=True)
    pipeline = Pipeline(stages=[*indexeurs(m4["facteurs"]["categoriels"]),
                                VectorAssembler(inputCols=colonnes, outputCol="features"), gbt])
    debut = time.time()
    cv = validation_croisee(pipeline, gbt, r["grille"],
                            RegressionEvaluator(labelCol="delta_7j_rel", metricName="rmse"), conf).fit(train)
    modele = cv.bestModel
    duree = round(time.time() - debut, 1)

    def predire(d: DataFrame) -> DataFrame:
        return (modele.transform(d)
                .withColumn("reserve_pred", F.least(F.greatest(F.col("reserve_j") + F.col("prediction")
                                                               * F.col("capacite_mm3"), F.lit(0.0)),
                                                    F.col("capacite_mm3")))
                .withColumn("delta_pred", F.col("reserve_pred") - F.col("reserve_j"))
                .withColumn("residu_rel", F.col("delta_7j_rel") - F.col("prediction")))

    p_val, p_reel = predire(val).cache(), predire(reel).cache()
    q10, q90 = predire(calage).approxQuantile("residu_rel", [0.1, 0.9], 0.001)     # fourchette calée sur août réel
    couverture = p_reel.where(F.col("residu_rel").between(q10, q90)).count() / max(p_reel.count(), 1)
    metriques = {
        "validation_simulee": metriques_regression(p_val, "reserve_j7", "reserve_pred"),
        "reel": metriques_regression(p_reel, "reserve_j7", "reserve_pred"),
        "reel_variation": metriques_regression(p_reel, "delta_7j", "delta_pred"),
        "reel_persistance": metriques_regression(p_reel, "reserve_j7", "reserve_j"),
        "reel_tendance": metriques_regression(p_reel.withColumn("t", F.col("reserve_j") + F.col("variation_7j")),
                                              "reserve_j7", "t"),
    }
    metriques["reel"]["couverture_fourchette_80"] = round(couverture, 3)
    par_barrage = {row.barrage: {"mae": round(row.mae, 3), "mae_persistance": round(row.mae_p, 3), "n": row.n}
                   for row in p_reel.groupBy("barrage").agg(
                       F.avg(F.abs(F.col("reserve_j7") - F.col("reserve_pred"))).alias("mae"),
                       F.avg(F.abs(F.col("reserve_j7") - F.col("reserve_j"))).alias("mae_p"),
                       F.count("*").alias("n")).collect()}
    retenus, scores = meilleurs_params(cv, gbt)
    promu = metriques["reel"]["mae"] < metriques["reel_persistance"]["mae"]
    with mlflow.start_run(run_name="m4_barrages", tags={"etape": "7", "modele": "M4", "cible": "reserve_j7"}):
        journaliser({"gold_features_m4": chemin, "gold_features_m4_version": version_gold, **retenus,
                     "algorithme": "GBTRegressor", "cible": "delta_7j_rel (variation / capacité)",
                     "entrainement": "simule", "evaluation": "reel", "grille": r["grille"],
                     "plis_cv": conf["plis_cv"], "facteurs": colonnes, "duree_cv_s": duree, **tailles,
                     "residu_rel_q10": q10, "residu_rel_q90": q90, "fourchette": "calée sur le réel d'août",
                     "porte_qualite": "mae_reel < persistance"},
                    metriques, {"grille_cv": scores, "importances": importances(modele, colonnes),
                                "par_barrage": par_barrage})
        version = enregistrer(modele, conf_ml["modeles"]["barrages"], promu, conf_ml["alias"],
                              {"residu_rel_q10": q10, "residu_rel_q90": q90,
                               "porte_qualite": "passee" if promu else "refusee"})
    return {"m4_barrages": {"version": version, "promu": promu, "duree_cv_s": duree, "params": retenus,
                            "metriques": metriques, "par_barrage": par_barrage,
                            "fourchette_residu_rel": [q10, q90], "lignes": tailles}}


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--params", default="params.yaml")
    ap.add_argument("--modeles", nargs="+", default=["m2", "m4"], choices=["m2", "m4"])
    a = ap.parse_args()
    params = yaml.safe_load(Path(a.params).read_text())
    spark = session("fellah360-entrainement")
    os.environ.setdefault("MLFLOW_TRACKING_URI", "http://localhost:5000")
    mlflow.set_experiment(params["mlflow"]["experience"])
    debut = time.time()
    resultats = json.loads(RAPPORT.read_text()) if RAPPORT.exists() else {}
    if "m2" in a.modeles:
        resultats.update(entrainer_m2(spark, params))
    if "m4" in a.modeles:
        resultats.update(entrainer_m4(spark, params))
    resultats["duree_totale_s"] = round(time.time() - debut, 1)
    RAPPORT.parent.mkdir(parents=True, exist_ok=True)
    RAPPORT.write_text(json.dumps(resultats, ensure_ascii=False, indent=2, default=str))
    log.info("entraînement terminé en %.0f s : %s", resultats["duree_totale_s"], RAPPORT)


if __name__ == "__main__":
    main()
