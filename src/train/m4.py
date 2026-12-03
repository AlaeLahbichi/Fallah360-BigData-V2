"""Entraînement de M4 : prévoir la réserve de chaque barrage dans 7 jours (Mm³).

Chaque exécution de params.yaml (m4.executions) devient une exécution MLflow dans l'expérience « m4_barrages »
avec : paramètres, empreinte DVC des données, scores en validation et en test (MAE en Mm³, RMSE, R² de la
variation, MAE des grands et des petits barrages), graphes (réserve observée et prévue jour par jour, erreur
par barrage), prédictions, et le modèle sous une forme unique (ModeleM4, voir modele_m4.py).

Règles :
- les modèles apprennent sur le réservoir SIMULÉ (1981-2024) et sur août 2026 réel ; validation = septembre
  2026 réel, test = octobre 2026 réel (voir src/features/m4.py) ;
- validation croisée interne des AutoML par années (une année entière dans le même pli) ;
- la cible est la variation sur 7 jours ; la réserve prévue = réserve du jour + variation, bornée à [0, capacité] ;
- fourchette : quantiles des erreurs de validation (conformal « split »), la même règle pour toutes les exécutions ;
- choix sur la VALIDATION seulement ; le test ne sert qu'à rendre compte.

Usage :
  python -m src.train.m4 --toutes                    # les 16 exécutions
  python -m src.train.m4 --outil flaml
  python -m src.train.m4 --execution ebm-0_interactions
  python -m src.train.m4 --toutes --budget-max 20    # mode développement : budgets plafonnés à 20 s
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
from sklearn.metrics import mean_squared_error, r2_score

from src.train.modele_m3 import Fourchette, preparer_m3, prevoir
from src.train.modele_m4 import ModeleM4, ReserveInchangee, Tendance, reserve_prevue
from src.train.train import plis

log = logging.getLogger("m4")
EXPERIENCE = "m4_barrages"
FEATURES = Path("data/processed/m4_features.parquet")
ORANGE = Path("reports/orange")
MODELE_ORANGE = Path("orange/orange_M4/m4_orange_modele.pkcls")
PORT_H2O = 54323          # serveur H2O propre à l'entraînement (le 54321 reste à H2O Flow)
JEUX = ["validation", "test"]
CIBLE = "variation_future_7j"
CATEGORIELS = ("barrage", "groupe")


# ---------------------------------------------------------------- données

def charger() -> dict[str, pd.DataFrame]:
    f = pd.read_parquet(FEATURES)
    return {jeu: f[f.jeu == jeu].reset_index(drop=True) for jeu in ["train", *JEUX]}


def categories_de(conf: dict) -> dict[str, list[str]]:
    """Listes FIXES des catégories (d'après params.yaml) : les mêmes codes à l'entraînement et en service."""
    return {"barrage": sorted(conf["noms"].values()), "groupe": ["grand", "petit"]}


def facteurs_de(conf: dict, r: dict) -> list[str]:
    return [f for f in conf["facteurs"]["utilises"] if not (r.get("sans_nasa") and f in conf["facteurs"]["nasa"])]


def empreinte_donnees() -> str:
    lock = yaml.safe_load(Path("dvc.lock").read_text())
    for o in lock["stages"].get("features_m4", {}).get("outs", []):
        if o["path"] == str(FEATURES):
            return o["md5"]
    return "inconnue"


# ---------------------------------------------------------------- entraînement par outil

def entrainer_flaml(X, y, groupes, r, graine, dossier):
    from flaml import AutoML

    m = AutoML(mlflow_logging=False)
    m.fit(preparer_m3(X, r["categories"]), y, task="regression", metric="mae", time_budget=int(r["budget_s"]),
          seed=graine, eval_method="cv", n_splits=r["plis_cv"], split_type="group", groups=groupes,
          estimator_list=r.get("estimateurs", "auto"), log_file_name=str(dossier / "flaml.log"), verbose=0)
    return m, {"meilleur_algorithme": m.best_estimator, "meilleure_config": m.best_config,
               "mae_cv": round(m.best_loss, 4)}


_H2O_DEMARRE = False


def demarrer_h2o(port: int = PORT_H2O) -> None:
    import h2o

    global _H2O_DEMARRE
    if not _H2O_DEMARRE:
        h2o.init(nthreads=-1, max_mem_size="4G", port=port, verbose=False)
        h2o.no_progress()
        _H2O_DEMARRE = True


def cadre_h2o(X, y=None, groupes=None, nom: str | None = None):
    """Tableau H2O : barrage et groupe en catégories, le reste en nombres, pli = numéro de pli par année."""
    import h2o

    df = X.astype({c: str for c in CATEGORIELS if c in X})
    types = {c: ("enum" if c in CATEGORIELS else "real") for c in X.columns}
    if y is not None:
        df[CIBLE], types[CIBLE] = np.asarray(y, dtype=float), "real"
    if groupes is not None:
        df["pli"], types["pli"] = groupes, "int"
    return h2o.H2OFrame(df, column_types=types, destination_frame=nom)


def automl_h2o(r: dict, graine: int, projet: str | None = None):
    """Réglage H2O AutoML de M4, commun à l'entraînement et à H2O Flow (h2o_flow.py --modele m4)."""
    from h2o.automl import H2OAutoML

    return H2OAutoML(max_runtime_secs=int(r["budget_s"]), max_models=r.get("max_modeles"), seed=graine,
                     sort_metric="MAE", keep_cross_validation_predictions=False,
                     exclude_algos=["StackedEnsemble"] if r.get("sans_empiles") else None, verbosity=None,
                     project_name=projet)


def entrainer_h2o(X, y, groupes, r, graine, dossier):
    import h2o

    demarrer_h2o()
    aml = automl_h2o(r, graine)
    aml.train(x=list(X.columns), y=CIBLE, training_frame=cadre_h2o(X, y, groupes), fold_column="pli")
    lb = aml.leaderboard.as_data_frame(use_multi_thread=False)
    lb.to_csv(dossier / "h2o_classement.csv", index=False)
    chemin = h2o.save_model(aml.leader, path=str(dossier / "h2o_binaire"), force=True)
    return aml.leader, {"meilleur_algorithme": aml.leader.algo, "modele_h2o": aml.leader.model_id,
                        "n_modeles": len(lb), "mae_cv": round(float(lb.iloc[0]["mae"]), 4),
                        "chemin_binaire": chemin}


def entrainer_ebm(X, y, groupes, r, graine, dossier):
    from interpret.glassbox import ExplainableBoostingRegressor

    m = ExplainableBoostingRegressor(interactions=r["interactions"], random_state=graine, n_jobs=-1)
    m.fit(preparer_m3(X, r["categories"]), y)
    imp = pd.DataFrame({"terme": m.term_names_, "importance": m.term_importances()}).sort_values(
        "importance", ascending=False)
    imp.to_csv(dossier / "ebm_importances.csv", index=False)
    return m, {"meilleur_algorithme": "ebm", "termes_principaux": ", ".join(imp.terme.head(5))}


def entrainer_reference(X, y, groupes, r, graine, dossier):
    m = ReserveInchangee() if r["regle"] == "inchangee" else Tendance()
    return m.fit(X, y), {"meilleur_algorithme": r["regle"]}


ENTRAINEURS = {"flaml": entrainer_flaml, "h2o": entrainer_h2o, "ebm": entrainer_ebm, "reference": entrainer_reference}


# ---------------------------------------------------------------- évaluation

def scores(jeu: str, g: pd.DataFrame) -> dict[str, float]:
    """MAE sur la réserve à J+7 (Mm³), identique à la MAE de la variation sauf aux bornes 0 / capacité."""
    y, p = g.reserve_j7.to_numpy(dtype=float), g.reserve_prevue.to_numpy(dtype=float)
    dv, dp = g[CIBLE].to_numpy(dtype=float), (g.reserve_prevue - g.reserve_j).to_numpy(dtype=float)
    err = np.abs(p - y)
    m = {f"mae_{jeu}": float(err.mean()), f"rmse_{jeu}": float(np.sqrt(mean_squared_error(y, p))),
         f"r2_variation_{jeu}": r2_score(dv, dp), f"biais_{jeu}": float(np.mean(p - y)),
         f"mae_pct_capacite_{jeu}": float(np.mean(100 * err / g.capacite_mm3)),
         f"mae_reserve_inchangee_{jeu}": float(np.mean(np.abs(dv))),
         f"couverture_intervalle_{jeu}": float(np.mean((y >= g.reserve_bas - 1e-9) & (y <= g.reserve_haut + 1e-9))),
         f"largeur_intervalle_{jeu}": float(np.mean(g.reserve_haut - g.reserve_bas))}
    for t, gt in g.groupby("groupe"):  # groupes Fairlearn de la phase 9 : grands / petits barrages
        m[f"mae_{jeu}_{t}"] = float(np.mean(np.abs(gt.reserve_prevue - gt.reserve_j7)))
    return m


def figure_series(pred: pd.DataFrame, titre: str):
    """Réserve observée à J+7 et prévue, jour par jour, pour chaque barrage (septembre et octobre réels)."""
    barrages = sorted(pred.barrage.unique())
    fig, axes = plt.subplots(len(barrages), 1, figsize=(10, 2.2 * len(barrages)), sharex=True)
    for ax, b in zip(np.atleast_1d(axes), barrages):
        g = pred[pred.barrage == b].sort_values("date")
        cible = g.date + pd.Timedelta(days=7)
        ax.fill_between(cible, g.reserve_bas, g.reserve_haut, alpha=0.2, label="fourchette 80 %")
        ax.plot(cible, g.reserve_j7, color="black", lw=1.5, label="observée")
        ax.plot(cible, g.reserve_prevue, lw=1.2, ls="--", label="prévue 7 jours avant")
        ax.set_ylabel("Mm³")
        ax.set_title(f"{b} (capacité {g.capacite_mm3.iat[0]:.1f} Mm³)", fontsize=9)
    np.atleast_1d(axes)[0].legend(fontsize=7, loc="upper right")
    fig.suptitle(titre)
    fig.tight_layout()
    return fig


def figure_barrages(pred: pd.DataFrame, titre: str):
    """MAE par barrage (validation et test), à côté de la MAE de « réserve inchangée »."""
    e = pred.assign(err=(pred.reserve_j7 - pred.reserve_prevue).abs(), ref=pred[CIBLE].abs())
    t = e.groupby(["barrage", "jeu"])[["err", "ref"]].mean().unstack("jeu")
    fig, ax = plt.subplots(figsize=(10, 4.5))
    x = np.arange(len(t))
    for i, jeu in enumerate(JEUX):
        ax.bar(x + (i - 0.5) * 0.4, t[("err", jeu)], width=0.38, label=f"modèle · {jeu}")
        ax.scatter(x + (i - 0.5) * 0.4, t[("ref", jeu)], marker="_", s=200, color="black",
                   label="réserve inchangée" if i == 0 else None)
    ax.set_xticks(x, t.index, rotation=20, ha="right")
    ax.set(ylabel="MAE (Mm³)", title=titre)
    ax.legend(fontsize=8)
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


def exemple(d: pd.DataFrame, facteurs: list[str]) -> pd.DataFrame:
    """Exemple d'entrée du modèle MLflow : 3 lignes réelles, nombres en décimaux."""
    colonnes = list(dict.fromkeys([*facteurs, "reserve_j", "capacite_mm3"]))
    return d[colonnes].dropna().head(3).astype({c: float for c in colonnes if c not in CATEGORIELS})


# ---------------------------------------------------------------- une exécution

def lancer(nom: str, reglage: dict, conf: dict, donnees: dict, budget_max: float | None) -> str:
    import joblib
    import mlflow

    ent = conf["entrainement"]
    r = {**reglage, "plis_cv": ent["plis_cv"], "categories": categories_de(conf)}
    if budget_max and "budget_s" in r:
        r["budget_s"] = min(r["budget_s"], budget_max)
    facteurs = facteurs_de(conf, r)
    outil = r["outil"]
    tr = donnees["train"]

    mlflow.set_experiment(EXPERIENCE)
    with mlflow.start_run(run_name=nom) as run, tempfile.TemporaryDirectory() as tmp:
        dossier = Path(tmp)
        mlflow.set_tags({"outil": outil, "cycle": str(ent["cycle"]), "etape": "entrainement", "modele": "m4",
                         "execution": nom, "donnees_dvc": empreinte_donnees(),
                         "mode": "developpement" if budget_max else "complet"})
        mlflow.log_params({**{k: (",".join(v) if isinstance(v, list) else v) for k, v in r.items()
                              if k != "categories"},
                           "graine": ent["graine"], "facteurs": ",".join(facteurs), "n_facteurs": len(facteurs),
                           "n_train": len(tr), "n_train_reel": int((tr.source == "reel").sum()),
                           "n_validation": len(donnees["validation"]), "n_test": len(donnees["test"]),
                           "n_barrages": tr.barrage.nunique(), "horizon_j": conf["horizon_j"],
                           "fourchette": f"conformal split (niveau {conf['intervalle']['niveau']})"})

        cles = ["barrage", "date", "jeu", "groupe", "capacite_mm3", "reserve_j", "reserve_j7", CIBLE]
        if outil == "orange":
            o = pd.read_csv(ORANGE / "m4_orange_predictions.csv", parse_dates=["date"])
            vt = pd.concat([donnees[j] for j in JEUX], ignore_index=True)
            pred = vt[cles].merge(o[["barrage", "date", "prevu"]], on=["barrage", "date"], how="inner")
            resume = json.loads((ORANGE / "m4_orange.json").read_text())
            infos = {"meilleur_algorithme": resume["meilleur"], "version_orange": resume["version_orange"]}
            for f in [*ORANGE.glob("m4_orange*"), MODELE_ORANGE]:
                if f.exists():
                    mlflow.log_artifact(str(f), "orange")
            modele = None
        else:
            t0 = time.time()
            modele, infos = ENTRAINEURS[outil](tr[facteurs], tr[CIBLE], plis(tr.annee, ent["plis_cv"]),
                                               r, ent["graine"], dossier)
            mlflow.log_metric("duree_entrainement_s", round(time.time() - t0, 1))
            pred = pd.concat([donnees[j][cles].assign(prevu=prevoir(outil, modele, donnees[j][facteurs],
                                                                    r["categories"]))
                              for j in JEUX], ignore_index=True)
        pred["reserve_prevue"] = reserve_prevue(pred.reserve_j, pred.prevu, pred.capacite_mm3)
        variation = pred.reserve_prevue - pred.reserve_j
        va = pred.jeu == "validation"
        fourchette = Fourchette(conf["intervalle"]["niveau"], np.inf).fit(pred.loc[va, CIBLE], variation[va])
        bas, haut = fourchette.predict(variation)
        pred["reserve_bas"] = reserve_prevue(pred.reserve_j, bas, pred.capacite_mm3)
        pred["reserve_haut"] = reserve_prevue(pred.reserve_j, haut, pred.capacite_mm3)

        metriques = {"fourchette_bas": fourchette.bas_, "fourchette_haut": fourchette.haut_}
        for jeu in JEUX:
            metriques.update(scores(jeu, pred[pred.jeu == jeu]))
        mlflow.log_metrics({k: round(float(v), 4) for k, v in metriques.items()})
        mlflow.log_params({k: v for k, v in infos.items() if k not in ("chemin_binaire", "meilleure_config")})
        if "meilleure_config" in infos:
            mlflow.log_dict(infos["meilleure_config"], "meilleure_config.json")

        pred.round(4).to_csv(dossier / "predictions.csv", index=False)
        mlflow.log_artifact(str(dossier / "predictions.csv"))
        mlflow.log_figure(figure_series(pred, nom), "reserve_observee_contre_prevue.png")
        mlflow.log_figure(figure_barrages(pred, nom), "erreur_par_barrage.png")
        plt.close("all")
        for fichier in dossier.glob("*"):
            if fichier.is_file() and fichier.suffix in {".csv", ".log"} and fichier.name != "predictions.csv":
                mlflow.log_artifact(str(fichier), "details")

        if modele is not None:
            chemin = infos["chemin_binaire"] if outil == "h2o" else str(dossier / "modele.joblib")
            if outil != "h2o":
                joblib.dump(modele, chemin)
            mlflow.pyfunc.log_model(name="modele", python_model=ModeleM4(outil, facteurs, r["categories"], fourchette),
                                    artifacts={"modele": chemin}, code_paths=["src"],
                                    input_example=exemple(donnees["validation"], facteurs),
                                    pip_requirements=versions_paquets(outil))
        mlflow.set_tag("modele_journalise", "oui" if modele is not None else "non")

        log.info("%-24s MAE val %.3f / test %.3f Mm³ | grands test %.3f, petits test %.3f | "
                 "(réserve inchangée : val %.3f / test %.3f)", nom, metriques["mae_validation"],
                 metriques["mae_test"], metriques.get("mae_test_grand", np.nan),
                 metriques.get("mae_test_petit", np.nan), metriques["mae_reserve_inchangee_validation"],
                 metriques["mae_reserve_inchangee_test"])
        return run.info.run_id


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

    conf = yaml.safe_load(Path(args.params).read_text())["m4"]
    execs = conf["executions"]
    if args.execution:
        execs = {args.execution: execs[args.execution]}
    elif args.outil:
        execs = {k: v for k, v in execs.items() if v["outil"] == args.outil}
    if not (ORANGE / "m4_orange.json").exists():
        sautees = [k for k, v in execs.items() if v["outil"] == "orange"]
        if sautees:
            log.warning("Résultats Orange absents (make orange-m4) : %s sautée", ", ".join(sautees))
        execs = {k: v for k, v in execs.items() if v["outil"] != "orange"}

    donnees = charger()
    log.info("lignes : train %d (dont %d réelles), validation %d, test %d", len(donnees["train"]),
             int((donnees["train"].source == "reel").sum()), len(donnees["validation"]), len(donnees["test"]))
    try:
        for nom, reglage in execs.items():
            lancer(nom, reglage, conf, donnees, args.budget_max)
    finally:
        if _H2O_DEMARRE:
            import h2o

            h2o.cluster().shutdown()
            log.info("serveur H2O d'entraînement arrêté")


if __name__ == "__main__":
    main()
