"""Étape 7 : modèles Spark MLlib M2 et M4, suivis dans MLflow (expérience, métriques, registre, alias champion).

  M2 · débit de J+1 (m2_debit_spark)  régression de la correction à la persistance, en log :
       log(1 + débit J+1) − log(1 + débit J). Une crue de 900 m³/s ne domine pas l'erreur, et le modèle part de
       « demain comme aujourd'hui » pour apprendre ce qui change (pluie, montée de l'oued…)
  M2 · crue de J+1 (m2_crue_spark)    classification, poids des classes équilibrés (≈ 2 % de jours de crue)
       + seuil de décision choisi sur la validation (F2 : le rappel compte double, rater une crue coûte cher)
       Réel seulement. Découpage chronologique par saison : entraînement 1981-2015 (validation croisée, une saison
       entière toujours dans le même pli), validation 2016-2019 (algorithme, seuil, fourchette), test 2020-2023.
  M4 · réserve à J+7 (m4_barrages_spark)  régression de la variation à 7 jours rapportée à la capacité : un même
       modèle pour des barrages de 12 à 57 Mm³. Entraîné sur le SIMULÉ (validation croisée par années) ; sur le RÉEL,
       août choisit l'algorithme, cale l'amortissement et la fourchette ; septembre → novembre sert à l'évaluation.

Pour chaque cible, DEUX algorithmes (GBT et Random Forest) sont réglés par validation croisée ; le meilleur sur la
validation est retenu. Le rapport donne aussi :
  - la compétence face à la persistance (1 − erreur du modèle / erreur de la persistance) ;
  - un intervalle de confiance à 95 % de l'écart modèle − persistance (bootstrap par blocs de jours voisins) ;
  - une ablation : le même modèle sans les facteurs météo, pour mesurer ce que la pluie apporte ;
  - pour la crue, la règle « débit prévu par la régression ≥ seuil », à comparer au classifieur.

Portes de qualité, fixées avant l'entraînement. Le modèle n'est promu @champion que s'il passe sa porte ET fait
mieux que le champion en place sur le même test (RMSE du débit, AUC-PR de la crue, MAE réelle de M4) ; sinon la
version est enregistrée et le champion précédent reste servi :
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
import numpy as np
import yaml
from mlflow.tracking import MlflowClient
from pyspark.ml import Pipeline, PipelineModel
from pyspark.ml.classification import GBTClassifier, RandomForestClassifier
from pyspark.ml.evaluation import BinaryClassificationEvaluator, RegressionEvaluator
from pyspark.ml.feature import StringIndexer, VectorAssembler
from pyspark.ml.functions import vector_to_array
from pyspark.ml.regression import GBTRegressor, RandomForestRegressor
from pyspark.ml.tuning import CrossValidator, ParamGridBuilder
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

from src.spark.gold import destination, version_delta
from src.spark.session import RACINE, cacher, session

log = logging.getLogger("entrainement")
RAPPORT = RACINE / "reports" / "mllib" / "metriques.json"
NOMS_ALGOS = {"gbt": {"regression": "GBTRegressor", "classification": "GBTClassifier"},
              "rf": {"regression": "RandomForestRegressor", "classification": "RandomForestClassifier"}}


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
    fb = lambda b: (1 + b * b) * precision * rappel / (b * b * precision + rappel) if precision + rappel else 0.0
    sortie = {"precision": round(precision, 4), "rappel": round(rappel, 4), "f1": round(fb(1), 4),
              "f2": round(fb(2), 4),
              "vrais_positifs": vp, "faux_positifs": fp, "faux_negatifs": fn, "n": r.n}
    if proba not in ("persistance", "via_debit"):
        for nom, metrique in (("auc_pr", "areaUnderPR"), ("auc_roc", "areaUnderROC")):
            ev = BinaryClassificationEvaluator(labelCol=label, rawPredictionCol=proba, metricName=metrique)
            sortie[nom] = round(float(ev.evaluate(df.withColumn(label, F.col(label).cast("double")))), 4)
    return sortie


def seuil_fbeta(df: DataFrame, proba: str, label: str, beta: float) -> float:
    """Seuil de décision qui maximise le F-bêta (choisi sur la validation, jamais sur le test). À score égal, le
    seuil le plus haut (moins de fausses alertes)."""
    pdf = df.select(F.col(label).cast("int").alias("y"), F.col(proba).alias("p")).toPandas()
    y, pr = pdf["y"].to_numpy(), pdf["p"].to_numpy()

    def score(seuil: float) -> float:
        a = pr >= seuil
        vp, fp, fn = int((a & (y == 1)).sum()), int((a & (y == 0)).sum()), int((~a & (y == 1)).sum())
        return (1 + beta**2) * vp / ((1 + beta**2) * vp + beta**2 * fn + fp) if vp else 0.0

    candidats = [round(0.05 * i, 2) for i in range(1, 20)]
    return max(candidats, key=lambda x: (round(score(x), 6), x))


# --- algorithmes candidats, ablation, bootstrap ----------------------------------------------------------------------
def candidats(tache: str, conf_algos: dict, label: str, graine: int, poids: str | None = None) -> dict:
    """{nom: (estimateur, grille)} pour la tâche (regression | classification)."""
    commun = {"labelCol": label, "featuresCol": "features", "seed": graine, "subsamplingRate": 0.8, "maxBins": 32,
              "cacheNodeIds": True}
    if poids:
        commun["weightCol"] = poids
    sortie = {}
    for nom, c in conf_algos.items():
        if nom == "gbt":
            classe = GBTRegressor if tache == "regression" else GBTClassifier
            est = classe(maxIter=c["max_iter"], **commun)
        elif nom == "rf":
            classe = RandomForestRegressor if tache == "regression" else RandomForestClassifier
            est = classe(numTrees=c["num_trees"], featureSubsetStrategy="sqrt" if tache == "classification"
                         else "onethird", **commun)
        else:
            continue
        sortie[nom] = (est, c["grille"])
    return sortie


def choisir(algos: dict, pretraitement: list, train: DataFrame, evaluateur_cv, conf: dict, score_validation,
            plus_grand_meilleur: bool) -> tuple[str, object, object, dict]:
    """Règle chaque algorithme par validation croisée sur train, puis garde le meilleur score de VALIDATION.
    score_validation(modele) → float. Rend (nom, cv retenu, estimateur retenu, comparaison)."""
    comparaison, cvs = {}, {}
    for nom, (est, conf_grille) in algos.items():
        debut = time.time()
        cv = validation_croisee(Pipeline(stages=[*pretraitement, est]), est, conf_grille, evaluateur_cv,
                                conf).fit(train)
        cvs[nom] = cv
        comparaison[nom] = {"algorithme": type(est).__name__, "duree_cv_s": round(time.time() - debut, 1),
                            "score_cv": round(float(max(cv.avgMetrics) if evaluateur_cv.isLargerBetter()
                                                    else min(cv.avgMetrics)), 5),
                            "score_validation": round(float(score_validation(cv.bestModel)), 5)}
        log.info("%s : %s", nom, comparaison[nom])
    meilleur = (max if plus_grand_meilleur else min)(comparaison, key=lambda n: comparaison[n]["score_validation"])
    comparaison["retenu"] = meilleur
    return meilleur, cvs[meilleur], algos[meilleur][0], comparaison


def sans_facteurs(cv_modele, estimateur, pretraitement_sans: list, train: DataFrame) -> PipelineModel:
    """Ablation : le même algorithme, avec les paramètres retenus, sans certains facteurs (pas de nouvelle CV)."""
    ajuste = cv_modele.bestModel.stages[-1]
    est = estimateur.copy()
    for p, v in ajuste.extractParamMap().items():
        if est.hasParam(p.name):
            est.set(est.getParam(p.name), v)
    return Pipeline(stages=[*pretraitement_sans, est]).fit(train)


def bootstrap(pdf, blocs: str, ecart, tirages: int, graine: int) -> dict:
    """Intervalle de confiance à 95 % d'un écart (modèle − persistance) par bootstrap par blocs : on tire des blocs
    entiers (jours voisins, très corrélés) avec remise. ecart(sous_tableau) → float."""
    rng = np.random.default_rng(graine)
    groupes = list(pdf.groupby(blocs).indices.values())
    valeurs = []
    for _ in range(tirages):
        idx = np.concatenate([groupes[i] for i in rng.integers(0, len(groupes), len(groupes))])
        valeurs.append(ecart(pdf.iloc[idx]))
    v = np.array(valeurs, dtype=float)
    v = v[~np.isnan(v)]
    return {"ecart": round(float(ecart(pdf)), 4), "ic95": [round(float(np.percentile(v, 2.5)), 4),
                                                           round(float(np.percentile(v, 97.5)), 4)],
            "part_tirages_ecart_negatif": round(float((v < 0).mean()), 3), "blocs": len(groupes), "tirages": tirages}


def competence(modele: float, reference: float) -> float:
    """1 − erreur du modèle / erreur de la persistance : > 0 = mieux que la persistance."""
    return round(1 - modele / reference, 4) if reference else 0.0


def _rmse(y, p) -> float:
    return float(np.sqrt(np.mean((y - p) ** 2)))


def _f(y, a, beta: float = 1.0) -> float:
    vp, fp, fn = int((a & (y == 1)).sum()), int((a & (y == 0)).sum()), int((~a & (y == 1)).sum())
    return (1 + beta**2) * vp / ((1 + beta**2) * vp + beta**2 * fn + fp) if vp else 0.0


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


def face_au_champion(nom: str, alias: str, metrique: str, valeur: float, plus_petit_meilleur: bool) -> dict:
    """Compare le nouveau modèle au champion en place, sur la même métrique du même jeu de test.
    Rend {"champion": version | None, "valeur_champion": float | None, "meilleur": bool}. Pas de champion (ou
    champion sans cette métrique) : le nouveau modèle est considéré meilleur. À égalité, le champion reste."""
    from mlflow.exceptions import MlflowException
    client = MlflowClient()
    try:
        v = client.get_model_version_by_alias(nom, alias)
    except MlflowException:
        return {"champion": None, "valeur_champion": None, "meilleur": True}
    ancienne = client.get_run(v.run_id).data.metrics.get(metrique)
    if ancienne is None:
        return {"champion": str(v.version), "valeur_champion": None, "meilleur": True}
    meilleur = valeur < ancienne if plus_petit_meilleur else valeur > ancienne
    return {"champion": str(v.version), "valeur_champion": round(ancienne, 4), "meilleur": meilleur,
            "metrique": metrique}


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
          .withColumn("bloc", F.concat_ws("_", "station", F.date_format("date", "yyyy-MM")))
          .transform(cacher))
    return df, {"gold_features_m2": chemin, "gold_features_m2_version": version}


def _pretraitement(categoriels: list[str], colonnes: list[str]) -> list:
    return [*indexeurs(categoriels), VectorAssembler(inputCols=colonnes, outputCol="features")]


def entrainer_m2(spark: SparkSession, params: dict) -> dict:
    m2, conf_ml = params["m2"], params["mlflow"]
    conf = m2["entrainement"]
    boot = m2["bootstrap"]
    seuil_crue = m2["seuil_crue_m3s"]
    df, source = donnees_m2(spark, params)
    train, val, test = (df.where(f"jeu = '{j}'") for j in ("train", "validation", "test"))
    colonnes = m2["facteurs"]["utilises"]
    sans_meteo = [c for c in colonnes if c not in m2["facteurs"]["meteo"]]
    categoriels = m2["facteurs"]["categoriels"]
    pretraitement = _pretraitement(categoriels, colonnes)
    tailles = {j: df.where(f"jeu = '{j}'").count() for j in ("train", "validation", "test")}
    resultats = {}

    # --- régression du débit de J+1 ---
    def vers_debit(modele):
        return lambda d: (modele.transform(d)
                          .withColumn("pred_log", F.log1p("debit_j") + F.col("prediction"))
                          .withColumn("debit_pred", F.greatest(F.expm1("pred_log"), F.lit(0.0))))

    rmse_val = lambda m: metriques_regression(vers_debit(m)(val), "debit_j1", "debit_pred")["rmse"]
    debut = time.time()
    algo, cv, est, comparaison = choisir(
        candidats("regression", conf["regression"], "label", conf["graine"]), pretraitement, train,
        RegressionEvaluator(labelCol="label", metricName="rmse"), conf, rmse_val, plus_grand_meilleur=False)
    modele = cv.bestModel
    duree = round(time.time() - debut, 1)
    predire = lambda d: (vers_debit(modele)(d)
                         .withColumn("residu_log", F.col("label") - F.col("prediction"))
                         # régime de la fourchette : oued à sec si le débit du jour ET le débit prévu sont < 1 m³/s
                         .withColumn("regime", F.when(F.greatest("debit_j", "debit_pred") >= 1, "ecoulement")
                                     .otherwise("sec")))
    p_val, p_test = predire(val).transform(cacher), predire(test).transform(cacher)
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
    t, tp = metriques["test"], metriques["test_persistance"]
    t["couverture_fourchette_80"] = round(couverture, 3)
    t["competence_rmse"], t["competence_mae"] = competence(t["rmse"], tp["rmse"]), competence(t["mae"], tp["mae"])
    # régime d'écoulement seulement (oued en eau) : là où la prévision a un enjeu
    ecoul = p_test.where("debit_j >= 1 OR debit_j1 >= 1")
    metriques["test_ecoulement"] = metriques_regression(ecoul, "debit_j1", "debit_pred")
    metriques["test_ecoulement_persistance"] = metriques_regression(ecoul, "debit_j1", "debit_j")
    # ablation : sans les facteurs météo
    abl = vers_debit(sans_facteurs(cv, est, _pretraitement(categoriels, sans_meteo), train))(test)
    metriques["test_sans_meteo"] = metriques_regression(abl, "debit_j1", "debit_pred")
    # bootstrap par blocs station × mois
    pdf = p_test.select("bloc", "debit_j1", "debit_pred", "debit_j").toPandas()
    ic = {"rmse": bootstrap(pdf, "bloc", lambda d: _rmse(d.debit_j1, d.debit_pred) - _rmse(d.debit_j1, d.debit_j),
                            boot["tirages"], conf["graine"]),
          "mae": bootstrap(pdf, "bloc", lambda d: float(np.mean(np.abs(d.debit_j1 - d.debit_pred))
                                                        - np.mean(np.abs(d.debit_j1 - d.debit_j))),
                           boot["tirages"], conf["graine"])}
    retenus, scores = meilleurs_params(cv, est)
    porte = t["rmse"] < tp["rmse"] and t["mae"] < tp["mae"]
    face = face_au_champion(conf_ml["modeles"]["debit"], conf_ml["alias"], "test_rmse", t["rmse"], True)
    promu = porte and face["meilleur"]
    tags_fourchette = {f"residu_{reg}_{q}": round(v, 5) for reg, (q10, q90) in fourchette.items()
                       for q, v in (("q10", q10), ("q90", q90))}
    nom_algo = NOMS_ALGOS[algo]["regression"]
    with mlflow.start_run(run_name="m2_debit", tags={"etape": "7", "modele": "M2", "cible": "debit_j1"}):
        journaliser({**source, **retenus, "algorithme": nom_algo,
                     "cible": "log1p(debit_j1) - log1p(debit_j)", "grille": conf["regression"][algo]["grille"],
                     "plis_cv": conf["plis_cv"], "facteurs": colonnes, "duree_cv_s": duree,
                     **{f"lignes_{j}": n for j, n in tailles.items()}, **tags_fourchette,
                     "porte_qualite": "rmse et mae du test (m3/s) < persistance"},
                    {**metriques, "bootstrap_rmse": ic["rmse"], "bootstrap_mae": ic["mae"]},
                    {"grille_cv": scores, "importances": importances(modele, colonnes),
                     "comparaison_algorithmes": comparaison, "bootstrap": ic})
        version = enregistrer(modele, conf_ml["modeles"]["debit"], promu, conf_ml["alias"],
                              {**tags_fourchette, "algorithme": nom_algo,
                               "porte_qualite": "passee" if porte else "refusee"})
    resultats["m2_debit"] = {"version": version, "promu": promu, "porte_qualite": porte, "face_au_champion": face,
                             "algorithme": nom_algo, "duree_cv_s": duree,
                             "params": retenus, "metriques": metriques, "bootstrap_ecart_persistance": ic,
                             "comparaison_algorithmes": comparaison, "fourchette_residu_log": fourchette,
                             "importances": dict(list(importances(modele, colonnes).items())[:10]),
                             "lignes": tailles}
    reg_test = vers_debit(modele)(test).select("station", "date", "debit_pred")

    # --- classification crue de J+1 (classes déséquilibrées : poids) ---
    c = conf["classification"]
    beta = c["beta_seuil"]
    n_pos, n = train.where("crue_j1 = 1").count(), train.count()
    poids_pos, poids_neg = n / (2 * n_pos), n / (2 * (n - n_pos))
    ponderer = lambda d: d.withColumn("poids", F.when(F.col("crue_j1") == 1, poids_pos).otherwise(poids_neg))
    probas = lambda m: lambda d: m.transform(d).withColumn("proba", vector_to_array("probability")[1])
    aucpr = BinaryClassificationEvaluator(labelCol="crue_j1", rawPredictionCol="proba", metricName="areaUnderPR")
    debut = time.time()
    algos = candidats("classification", {k: v for k, v in c.items() if k in ("rf", "gbt")}, "crue_j1",
                      conf["graine"], poids="poids")
    algo, cv, est, comparaison = choisir(
        algos, pretraitement, ponderer(train),
        BinaryClassificationEvaluator(labelCol="crue_j1", metricName="areaUnderPR"), conf,
        lambda m: aucpr.evaluate(probas(m)(val)), plus_grand_meilleur=True)
    modele = cv.bestModel
    duree = round(time.time() - debut, 1)
    predire = lambda d: (probas(modele)(d)
                         .withColumn("persistance", (F.col("debit_j") >= seuil_crue).cast("double")))
    p_val, p_test = predire(val).transform(cacher), predire(test).transform(cacher)
    seuil = seuil_fbeta(p_val, "proba", "crue_j1", beta)
    p_test = p_test.join(reg_test, ["station", "date"]) \
        .withColumn("via_debit", (F.col("debit_pred") >= seuil_crue).cast("double")).transform(cacher)
    metriques = {
        "validation": metriques_classification(p_val, "proba", "crue_j1", seuil),
        "test": metriques_classification(p_test, "proba", "crue_j1", seuil),
        "test_persistance": metriques_classification(p_test, "persistance", "crue_j1", 0.5),
        "test_via_debit": metriques_classification(p_test, "via_debit", "crue_j1", 0.5),
        "test_seuil_f1": metriques_classification(p_test, "proba", "crue_j1",
                                                  seuil_fbeta(p_val, "proba", "crue_j1", 1)),
    }
    debuts = p_test.where(f"crue_j1 = 1 AND debit_j < {seuil_crue}")
    n_debuts = debuts.count()
    rappel_debuts = lambda cond: round(debuts.where(cond).count() / n_debuts, 4) if n_debuts else 0.0
    metriques["test"]["debuts_crue"] = n_debuts
    metriques["test"]["rappel_debuts_crue"] = rappel_debuts(f"proba >= {seuil}")
    metriques["test_persistance"]["rappel_debuts_crue"] = 0.0
    metriques["test_via_debit"]["rappel_debuts_crue"] = rappel_debuts("via_debit = 1")
    taux = p_test.agg(F.avg("crue_j1")).first()[0]
    metriques["test"]["taux_crue"] = round(taux, 5)
    metriques["test"]["auc_pr_sur_hasard"] = round(metriques["test"]["auc_pr"] / taux, 1) if taux else None
    abl = probas(sans_facteurs(cv, est, _pretraitement(categoriels, sans_meteo), ponderer(train)))(test)
    metriques["test_sans_meteo"] = {"auc_pr": round(aucpr.evaluate(abl), 4)}
    pdf = p_test.select("bloc", "crue_j1", "proba", "persistance").toPandas()
    y = pdf.crue_j1.to_numpy().astype(int)
    ic = {"f2": bootstrap(pdf, "bloc", lambda d: _f(d.crue_j1.to_numpy().astype(int), d.proba.to_numpy() >= seuil, 2)
                          - _f(d.crue_j1.to_numpy().astype(int), d.persistance.to_numpy() >= 0.5, 2),
                          boot["tirages"], conf["graine"]),
          "crues_test": int(y.sum())}
    retenus, scores = meilleurs_params(cv, est)
    porte = (metriques["test"]["rappel"] >= metriques["test_persistance"]["rappel"]
             and metriques["test"]["auc_pr"] >= 2 * taux)
    face = face_au_champion(conf_ml["modeles"]["crue"], conf_ml["alias"], "test_auc_pr",
                            metriques["test"]["auc_pr"], False)
    promu = porte and face["meilleur"]
    nom_algo = NOMS_ALGOS[algo]["classification"]
    with mlflow.start_run(run_name="m2_crue", tags={"etape": "7", "modele": "M2", "cible": "crue_j1"}):
        journaliser({**source, **retenus, "algorithme": nom_algo, "cible": "crue_j1",
                     "grille": c[algo]["grille"], "plis_cv": conf["plis_cv"], "facteurs": colonnes,
                     "duree_cv_s": duree, "poids_crue": round(poids_pos, 3), "poids_sans_crue": round(poids_neg, 3),
                     "seuil_decision": seuil, "critere_seuil": f"F{beta} sur la validation",
                     **{f"lignes_{j}": n for j, n in tailles.items()},
                     "porte_qualite": "rappel_test >= persistance et auc_pr >= 2 x taux de crue"},
                    {**metriques, "bootstrap_f2": ic["f2"]},
                    {"grille_cv": scores, "importances": importances(modele, colonnes),
                     "comparaison_algorithmes": comparaison, "bootstrap": ic})
        version = enregistrer(modele, conf_ml["modeles"]["crue"], promu, conf_ml["alias"],
                              {"seuil_decision": seuil, "algorithme": nom_algo,
                               "porte_qualite": "passee" if porte else "refusee"})
    resultats["m2_crue"] = {"version": version, "promu": promu, "porte_qualite": porte, "face_au_champion": face,
                            "algorithme": nom_algo, "duree_cv_s": duree,
                            "params": retenus, "metriques": metriques, "seuil_decision": seuil,
                            "critere_seuil": f"F{beta}", "bootstrap_ecart_persistance": ic,
                            "comparaison_algorithmes": comparaison,
                            "importances": dict(list(importances(modele, colonnes).items())[:10]),
                            "crues_train": n_pos}
    return resultats


# --- M4 ------------------------------------------------------------------------------------------------------------
def entrainer_m4(spark: SparkSession, params: dict) -> dict:
    m4, conf_ml = params["m4"], params["mlflow"]
    conf = m4["entrainement"]
    df, version_gold, chemin = lire_gold(spark, params, "features_m4")
    colonnes = m4["facteurs"]["utilises"]
    categoriels = m4["facteurs"]["categoriels"]
    sans_meteo = [c for c in colonnes if c not in m4["facteurs"]["meteo"]]
    bruts = [x for x in colonnes if not x.endswith("_idx")]
    df = (df.dropna(subset=[*bruts, "reserve_j7"]).withColumn("pli", (F.col("annee") % conf["plis_cv"]).cast("int"))
          .withColumn("bloc", F.concat_ws("_", "barrage", F.weekofyear("date").cast("string"))))
    annee_val = m4["annee_validation"]
    train = df.where(f"source = 'simule' AND annee < {annee_val}").transform(cacher)
    val = df.where(f"source = 'simule' AND annee >= {annee_val}").transform(cacher)
    sr = m4["split_reel"]
    entre = lambda bornes: (f"source = 'reel' AND date BETWEEN DATE '{bornes[0]}' AND DATE '{bornes[1]}' "
                            f"AND date_add(date, {m4['horizon_j']}) <= DATE '{bornes[1]}'")
    calage = df.where(entre(sr["calage"])).transform(cacher)
    reel = df.where(entre(sr["evaluation"])).transform(cacher)
    tailles = {"train_simule": train.count(), "validation_simulee": val.count(), "calage_reel": calage.count(),
               "evaluation_reelle": reel.count()}

    def predire_avec(modele, a: float = 1.0):
        def f(d: DataFrame) -> DataFrame:
            return (modele.transform(d)
                    .withColumn("prediction", F.col("prediction") * F.lit(a))
                    .withColumn("reserve_pred", F.least(F.greatest(F.col("reserve_j") + F.col("prediction")
                                                                   * F.col("capacite_mm3"), F.lit(0.0)),
                                                        F.col("capacite_mm3")))
                    .withColumn("delta_pred", F.col("reserve_pred") - F.col("reserve_j"))
                    .withColumn("residu_rel", F.col("delta_7j_rel") - F.col("prediction")))
        return f

    mae_calage = lambda m: metriques_regression(predire_avec(m)(calage), "reserve_j7", "reserve_pred")["mae"]
    debut = time.time()
    algo, cv, est, comparaison = choisir(
        candidats("regression", conf["regression"], "delta_7j_rel", conf["graine"]),
        _pretraitement(categoriels, colonnes), train,
        RegressionEvaluator(labelCol="delta_7j_rel", metricName="rmse"), conf, mae_calage,
        plus_grand_meilleur=False)
    modele = cv.bestModel
    duree = round(time.time() - debut, 1)

    # amortissement a : réserve J + a × variation prévue, choisi sur le réel d'août (jamais sur l'évaluation)
    pc = modele.transform(calage).select("reserve_j", "reserve_j7", "capacite_mm3", "prediction").toPandas()
    mae_a = {a: float(np.mean(np.abs(pc.reserve_j7 - np.clip(pc.reserve_j + a * pc.prediction * pc.capacite_mm3,
                                                             0, pc.capacite_mm3))))
             for a in conf["amortissement"]}
    a = min(mae_a, key=lambda x: (round(mae_a[x], 6), -x))
    predire = predire_avec(modele, a)

    p_val, p_reel = predire_avec(modele)(val).transform(cacher), predire(reel).transform(cacher)
    q10, q90 = predire(calage).approxQuantile("residu_rel", [0.1, 0.9], 0.001)     # fourchette calée sur août réel
    couverture = p_reel.where(F.col("residu_rel").between(q10, q90)).count() / max(p_reel.count(), 1)
    metriques = {
        "validation_simulee": metriques_regression(p_val, "reserve_j7", "reserve_pred"),
        "reel": metriques_regression(p_reel, "reserve_j7", "reserve_pred"),
        "reel_sans_amortissement": metriques_regression(predire_avec(modele)(reel), "reserve_j7", "reserve_pred"),
        "reel_variation": metriques_regression(p_reel, "delta_7j", "delta_pred"),
        "reel_persistance": metriques_regression(p_reel, "reserve_j7", "reserve_j"),
        "reel_tendance": metriques_regression(p_reel.withColumn("t", F.col("reserve_j") + F.col("variation_7j")),
                                              "reserve_j7", "t"),
        "reel_sans_meteo": metriques_regression(
            predire_avec(sans_facteurs(cv, est, _pretraitement(categoriels, sans_meteo), train), a)(reel),
            "reserve_j7", "reserve_pred"),
    }
    r, rp = metriques["reel"], metriques["reel_persistance"]
    r["couverture_fourchette_80"] = round(couverture, 3)
    r["competence_mae"], r["competence_rmse"] = competence(r["mae"], rp["mae"]), competence(r["rmse"], rp["rmse"])
    par_barrage = {row.barrage: {"mae": round(row.mae, 3), "mae_persistance": round(row.mae_p, 3), "n": row.n}
                   for row in p_reel.groupBy("barrage").agg(
                       F.avg(F.abs(F.col("reserve_j7") - F.col("reserve_pred"))).alias("mae"),
                       F.avg(F.abs(F.col("reserve_j7") - F.col("reserve_j"))).alias("mae_p"),
                       F.count("*").alias("n")).collect()}
    pdf = p_reel.select("bloc", "reserve_j7", "reserve_pred", "reserve_j").toPandas()
    ic = {"mae": bootstrap(pdf, "bloc", lambda d: float(np.mean(np.abs(d.reserve_j7 - d.reserve_pred))
                                                        - np.mean(np.abs(d.reserve_j7 - d.reserve_j))),
                           m4["bootstrap"]["tirages"], conf["graine"])}
    retenus, scores = meilleurs_params(cv, est)
    porte = r["mae"] < rp["mae"]
    face = face_au_champion(conf_ml["modeles"]["barrages"], conf_ml["alias"], "reel_mae", r["mae"], True)
    promu = porte and face["meilleur"]
    nom_algo = NOMS_ALGOS[algo]["regression"]
    amort = {"amortissement": a, "mae_calage_par_amortissement": {str(k): round(v, 4) for k, v in mae_a.items()}}
    with mlflow.start_run(run_name="m4_barrages", tags={"etape": "7", "modele": "M4", "cible": "reserve_j7"}):
        journaliser({"gold_features_m4": chemin, "gold_features_m4_version": version_gold, **retenus,
                     "algorithme": nom_algo, "cible": "delta_7j_rel (variation / capacité)",
                     "entrainement": "simule", "evaluation": "reel", "grille": conf["regression"][algo]["grille"],
                     "plis_cv": conf["plis_cv"], "facteurs": colonnes, "duree_cv_s": duree, **tailles,
                     "amortissement": a, "residu_rel_q10": q10, "residu_rel_q90": q90,
                     "fourchette": "calée sur le réel d'août", "porte_qualite": "mae_reel < persistance"},
                    {**metriques, "bootstrap_mae": ic["mae"]},
                    {"grille_cv": scores, "importances": importances(modele, colonnes), "par_barrage": par_barrage,
                     "comparaison_algorithmes": comparaison, "bootstrap": ic, "amortissement": amort})
        version = enregistrer(modele, conf_ml["modeles"]["barrages"], promu, conf_ml["alias"],
                              {"residu_rel_q10": q10, "residu_rel_q90": q90, "amortissement": a,
                               "algorithme": nom_algo, "porte_qualite": "passee" if porte else "refusee"})
    return {"m4_barrages": {"version": version, "promu": promu, "porte_qualite": porte, "face_au_champion": face,
                            "algorithme": nom_algo, "duree_cv_s": duree,
                            "params": retenus, "metriques": metriques, "par_barrage": par_barrage,
                            "bootstrap_ecart_persistance": ic, "comparaison_algorithmes": comparaison, **amort,
                            "importances": dict(list(importances(modele, colonnes).items())[:10]),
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
