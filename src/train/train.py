"""Entraînement de M1 : un seul script pour toutes les exécutions (références, FLAML, H2O, EBM, Orange).

Chaque exécution de params.yaml (m1.executions) devient une exécution MLflow dans l'expérience « m1_saison » avec :
paramètres, empreinte DVC des données, scores en validation et en test (et par date de décision),
matrices de confusion, prédictions, et le modèle sous une forme unique (ModeleM1, voir modele.py).

Mêmes données, même découpage dans le temps et même graine pour toutes les exécutions. La validation croisée
interne des AutoML regroupe les lignes par saison : deux dates d'une même saison ne sont jamais séparées.

Usage :
  python -m src.train.train --toutes                 # les 16 exécutions
  python -m src.train.train --outil flaml            # les exécutions d'un outil
  python -m src.train.train --execution ebm-0_interactions
  python -m src.train.train --toutes --budget-max 20 # mode développement : budgets plafonnés à 20 s
"""
from __future__ import annotations

import argparse
import json
import logging
import tempfile
import time
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import yaml
from sklearn.metrics import ConfusionMatrixDisplay, accuracy_score, log_loss

from src.evaluate.reference import scores
from src.train.modele import (
    CLASSES,
    ModeleM1,
    RegleCumulNormale,
    ToujoursNormale,
    classes_prevues,
    preparer,
    probabilites,
)

log = logging.getLogger("train")
EXPERIENCE = "m1_saison"
FEATURES = Path("data/processed/m1_features.parquet")
ORANGE = Path("reports/orange")
MODELE_ORANGE = Path("orange/orange_M1/m1_orange_modele.pkcls")


# ---------------------------------------------------------------- données

def charger(params: dict) -> dict[str, pd.DataFrame]:
    f = pd.read_parquet(FEATURES)
    f = f[f.classe != ""]
    return {jeu: f[f.jeu == jeu].reset_index(drop=True) for jeu in ["train", "validation", "test"]}


def empreinte_donnees() -> str:
    """md5 DVC du fichier de facteurs : relie l'exécution MLflow à la version exacte des données."""
    lock = yaml.safe_load(Path("dvc.lock").read_text())
    for o in lock["stages"]["features_m1"]["outs"]:
        if o["path"] == str(FEATURES):
            return o["md5"]
    return "inconnue"


def plis(saisons: pd.Series, n: int) -> np.ndarray:
    """Numéro de pli par saison : toutes les lignes d'une saison tombent dans le même pli."""
    uniques = np.sort(saisons.unique())
    rang = {s: i % n for i, s in enumerate(uniques)}
    return saisons.map(rang).to_numpy()


# ---------------------------------------------------------------- entraînement par outil

def entrainer_flaml(X, y, groupes, r, graine, dossier):
    from flaml import AutoML

    m = AutoML(mlflow_logging=False)  # on journalise nous-mêmes, une seule fois
    m.fit(preparer(X), y, task="classification", metric="macro_f1", time_budget=int(r["budget_s"]), seed=graine,
          eval_method="cv", n_splits=r["plis_cv"], split_type="group", groups=groupes,
          estimator_list=r.get("estimateurs", "auto"), log_file_name=str(dossier / "flaml.log"), verbose=0)
    infos = {"meilleur_algorithme": m.best_estimator, "meilleure_config": m.best_config,
             "f1_macro_cv": round(1 - m.best_loss, 4)}
    return m, infos


_H2O_DEMARRE = False


def cadre_h2o(X, y=None, groupes=None, nom: str | None = None):
    """Tableau H2O : station et classe en catégories, pli = numéro de pli par saison."""
    import h2o

    df = X.assign(station=X.station.astype(str))
    types = {"station": "enum"}
    if y is not None:
        df["classe"], types["classe"] = y.to_numpy(), "enum"
    if groupes is not None:
        df["pli"], types["pli"] = groupes, "int"
    return h2o.H2OFrame(df, column_types=types, destination_frame=nom)


def automl_h2o(r: dict, graine: int, projet: str | None = None):
    """Réglage H2O AutoML commun à l'entraînement (train.py) et à la visualisation (h2o_flow.py)."""
    from h2o.automl import H2OAutoML

    return H2OAutoML(max_runtime_secs=int(r["budget_s"]), max_models=r.get("max_modeles"), seed=graine,
                     sort_metric="mean_per_class_error", keep_cross_validation_predictions=True,
                     exclude_algos=["StackedEnsemble"] if r.get("sans_empiles") else None, verbosity=None,
                     project_name=projet)


def entrainer_h2o(X, y, groupes, r, graine, dossier):
    import h2o

    global _H2O_DEMARRE
    if not _H2O_DEMARRE:
        h2o.init(nthreads=-1, max_mem_size="4G", verbose=False)
        h2o.no_progress()
        _H2O_DEMARRE = True
    hf = cadre_h2o(X, y, groupes)
    aml = automl_h2o(r, graine)
    aml.train(x=list(X.columns), y="classe", training_frame=hf, fold_column="pli")
    lb = aml.leaderboard.as_data_frame(use_multi_thread=False)
    lb.to_csv(dossier / "h2o_classement.csv", index=False)
    chemin = h2o.save_model(aml.leader, path=str(dossier / "h2o_binaire"), force=True)
    try:  # depuis H2O 3.46.0.12, l'export MOJO est réservé à l'offre payante « H2O-3 Secure »
        aml.leader.download_mojo(path=str(dossier))
        mojo = "oui"
    except Exception as e:  # noqa: BLE001
        log.warning("export MOJO impossible (%s) : on garde le modèle binaire H2O", str(e)[:60])
        mojo = "non (réservé à H2O-3 Secure)"
    infos = {"mojo": mojo, "meilleur_algorithme": aml.leader.algo, "modele_h2o": aml.leader.model_id, "n_modeles": len(lb),
             "erreur_moyenne_par_classe_cv": round(float(lb.iloc[0]["mean_per_class_error"]), 4),
             "chemin_binaire": chemin}
    return aml.leader, infos


def entrainer_ebm(X, y, groupes, r, graine, dossier):
    from interpret.glassbox import ExplainableBoostingClassifier

    m = ExplainableBoostingClassifier(interactions=r["interactions"], random_state=graine, n_jobs=-1)
    m.fit(preparer(X), y)
    imp = pd.DataFrame({"terme": m.term_names_, "importance": m.term_importances()}).sort_values(
        "importance", ascending=False)
    imp.to_csv(dossier / "ebm_importances.csv", index=False)
    return m, {"meilleur_algorithme": "ebm", "termes_principaux": ", ".join(imp.terme.head(5))}


def entrainer_reference(X, y, groupes, r, graine, dossier):
    m = RegleCumulNormale() if r["regle"] == "cumul_normale" else ToujoursNormale()
    return m.fit(X, y), {"meilleur_algorithme": r["regle"]}


ENTRAINEURS = {"flaml": entrainer_flaml, "h2o": entrainer_h2o, "ebm": entrainer_ebm, "reference": entrainer_reference}


# ---------------------------------------------------------------- évaluation

def evaluer(nom_jeu: str, df: pd.DataFrame, p: np.ndarray) -> tuple[dict[str, float], pd.DataFrame]:
    prevu = classes_prevues(p)
    m = {f"{k}_{nom_jeu}": v for k, v in scores(df.classe, prevu).items() if k != "n"}
    m[f"exactitude_{nom_jeu}"] = accuracy_score(df.classe, prevu)
    m[f"log_loss_{nom_jeu}"] = log_loss(df.classe, np.clip(p, 1e-6, 1), labels=CLASSES)
    for d, g in df.assign(prevu=prevu).groupby("date_decision"):
        m[f"rappel_seche_{nom_jeu}_{d}"] = scores(g.classe, g.prevu)["rappel_seche"]
    pred = df[["station", "saison", "date_decision", "jeu", "classe"]].assign(prevu=prevu)
    for i, c in enumerate(CLASSES):
        pred[f"p_{c}"] = p[:, i].round(4)
    return m, pred


def figure_confusion(pred: pd.DataFrame, titre: str):
    fig, axes = plt.subplots(1, 2, figsize=(9, 4))
    for ax, jeu in zip(axes, ["validation", "test"]):
        g = pred[pred.jeu == jeu]
        ConfusionMatrixDisplay.from_predictions(g.classe, g.prevu, labels=CLASSES, ax=ax, colorbar=False)
        ax.set_title(f"{jeu} ({len(g)} lignes)")
    fig.suptitle(titre)
    fig.tight_layout()
    return fig


def versions_paquets(outil: str) -> list[str]:
    from importlib.metadata import version

    base = ["mlflow", "pandas", "numpy", "scikit-learn", "joblib"]
    extra = {"flaml": ["flaml", "lightgbm", "xgboost"], "h2o": ["h2o"], "ebm": ["interpret-core"]}.get(outil, [])
    out = []
    for p in base + extra:
        try:
            out.append(f"{p}=={version(p)}")
        except Exception:  # noqa: BLE001
            out.append(p)
    return out


# ---------------------------------------------------------------- une exécution

def lancer(nom: str, reglage: dict, params: dict, donnees: dict, budget_max: float | None) -> str:
    import mlflow

    conf = params["m1"]
    ent = conf["entrainement"]
    r = {**reglage, "plis_cv": ent["plis_cv"]}
    if budget_max and "budget_s" in r:
        r["budget_s"] = min(r["budget_s"], budget_max)
    facteurs = [f for f in conf["facteurs"]["utilises"] if not (r.get("sans_nasa") and f in conf["facteurs"]["nasa"])]
    outil = r["outil"]
    tr = donnees["train"]

    mlflow.set_experiment(EXPERIENCE)
    with mlflow.start_run(run_name=nom) as run, tempfile.TemporaryDirectory() as tmp:
        dossier = Path(tmp)
        mlflow.set_tags({"outil": outil, "cycle": str(ent["cycle"]), "etape": "entrainement", "modele": "m1",
                         "execution": nom, "donnees_dvc": empreinte_donnees(),
                         "mode": "developpement" if budget_max else "complet"})
        mlflow.log_params({**{k: (",".join(v) if isinstance(v, list) else v) for k, v in r.items()},
                           "graine": ent["graine"], "facteurs": ",".join(facteurs), "n_facteurs": len(facteurs),
                           "n_train": len(tr), "n_validation": len(donnees["validation"]),
                           "n_test": len(donnees["test"])})

        if outil == "orange":
            pred, infos = resultats_orange()
            modele = None
        else:
            t0 = time.time()
            modele, infos = ENTRAINEURS[outil](tr[facteurs], tr.classe, plis(tr.saison, ent["plis_cv"]),
                                               r, ent["graine"], dossier)
            mlflow.log_metric("duree_entrainement_s", round(time.time() - t0, 1))
            morceaux = []
            for jeu in ["validation", "test"]:
                df = donnees[jeu]
                _, p_jeu = evaluer(jeu, df, probabilites(outil, modele, df[facteurs]))
                morceaux.append(p_jeu)
            pred = pd.concat(morceaux, ignore_index=True)

        metriques = {}
        for jeu in ["validation", "test"]:
            g = pred[pred.jeu == jeu]
            p = g[[f"p_{c}" for c in CLASSES]].to_numpy()
            m, _ = evaluer(jeu, g.reset_index(drop=True), p)
            metriques.update(m)
        mlflow.log_metrics({k: round(float(v), 4) for k, v in metriques.items()})
        mlflow.log_params({k: v for k, v in infos.items() if k != "chemin_binaire" and k != "meilleure_config"})
        if "meilleure_config" in infos:
            mlflow.log_dict(infos["meilleure_config"], "meilleure_config.json")

        pred.to_csv(dossier / "predictions.csv", index=False)
        mlflow.log_artifact(str(dossier / "predictions.csv"))
        mlflow.log_figure(figure_confusion(pred, nom), "matrices_confusion.png")
        plt.close("all")
        for fichier in dossier.glob("*"):
            if fichier.is_file() and fichier.suffix in {".csv", ".zip", ".log"} and fichier.name != "predictions.csv":
                mlflow.log_artifact(str(fichier), "details")

        if modele is not None:
            journaliser_modele(outil, modele, infos, facteurs, tr, dossier)
            mlflow.set_tag("modele_journalise", "oui")
        else:
            mlflow.set_tag("modele_journalise", "non")

        log.info("%-28s rappel sèche val %.2f / test %.2f | précision test %.2f | f1 test %.2f", nom,
                 metriques["rappel_seche_validation"], metriques["rappel_seche_test"],
                 metriques["precision_seche_test"], metriques["f1_macro_test"])
        return run.info.run_id


def journaliser_modele(outil, modele, infos, facteurs, tr, dossier):
    import joblib
    import mlflow

    if outil == "h2o":
        chemin = infos["chemin_binaire"]
    else:
        chemin = str(dossier / "modele.joblib")
        joblib.dump(modele, chemin)
    exemple = tr[facteurs].head(3)
    mlflow.pyfunc.log_model(name="modele", python_model=ModeleM1(outil, facteurs), artifacts={"modele": chemin},
                            code_paths=["src"], input_example=exemple, pip_requirements=versions_paquets(outil))


def resultats_orange() -> tuple[pd.DataFrame, dict]:
    """Résultats produits dans Orange par orange/executer_m1.py (lancé avec le Python d'Orange)."""
    resume = json.loads((ORANGE / "m1_orange.json").read_text())
    pred = pd.read_csv(ORANGE / "m1_orange_predictions.csv")
    import mlflow

    for f in [*ORANGE.glob("m1_orange*"), MODELE_ORANGE]:
        if f.exists():
            mlflow.log_artifact(str(f), "orange")
    return pred, {"meilleur_algorithme": resume["meilleur"], "version_orange": resume["version_orange"]}


# ---------------------------------------------------------------- programme

def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    for bruyant in ("flaml", "h2o", "urllib3", "mlflow", "interpret"):
        logging.getLogger(bruyant).setLevel(logging.WARNING)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    choix = ap.add_mutually_exclusive_group(required=True)
    choix.add_argument("--toutes", action="store_true")
    choix.add_argument("--outil", choices=["reference", "orange", "flaml", "h2o", "ebm"])
    choix.add_argument("--execution")
    ap.add_argument("--budget-max", type=float, help="plafond des budgets en secondes (développement)")
    ap.add_argument("--params", default="params.yaml")
    args = ap.parse_args()

    params = yaml.safe_load(Path(args.params).read_text())
    execs = params["m1"]["executions"]
    if args.execution:
        execs = {args.execution: execs[args.execution]}
    elif args.outil:
        execs = {k: v for k, v in execs.items() if v["outil"] == args.outil}
    if not (ORANGE / "m1_orange.json").exists():
        sautees = [k for k, v in execs.items() if v["outil"] == "orange"]
        if sautees:
            log.warning("Résultats Orange absents (make orange-m1) : %s sautée", ", ".join(sautees))
        execs = {k: v for k, v in execs.items() if v["outil"] != "orange"}

    donnees = charger(params)
    log.info("lignes : train %d, validation %d, test %d", *(len(donnees[j]) for j in ["train", "validation", "test"]))
    try:
        for nom, reglage in execs.items():
            lancer(nom, reglage, params, donnees, args.budget_max)
    finally:
        if _H2O_DEMARRE:
            import h2o

            h2o.cluster().shutdown()
            log.info("serveur H2O arrêté")


if __name__ == "__main__":
    main()
