"""Entraînement de M3 : prévoir l'écart de rendement d'une culture par rapport à sa moyenne (points de %).

Chaque exécution de params.yaml (m3.executions) devient une exécution MLflow dans l'expérience « m3_rendement »
avec : paramètres, empreinte DVC des données, scores en validation et en test (MAE en points de %, RMSE, R²,
MAE des cultures pluviales et irriguées), graphes (observé contre prévu, erreur par filière), prédictions, et le
modèle sous une forme unique (ModeleM3, voir modele_m3.py) : écart prévu + fourchette conforme.

Règles :
- 12 saisons seulement : entraînement 2010/11–2017/18, validation 2018/19–2019/20, test 2020/21–2021/22 ;
- validation croisée interne des AutoML « une saison laissée de côté » (8 plis) ;
- fourchette : quantiles des erreurs de validation (conformal « split »), la même règle pour toutes les
  exécutions ;
- choix sur la VALIDATION seulement ; le test ne sert qu'à rendre compte.

Usage :
  python -m src.train.m3 --toutes                    # les 16 exécutions
  python -m src.train.m3 --outil flaml
  python -m src.train.m3 --execution ebm-0_interactions
  python -m src.train.m3 --toutes --budget-max 20    # mode développement : budgets plafonnés à 20 s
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
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

from src.train.modele_m3 import Fourchette, ModeleM3, MoyenneHistorique, Persistance, preparer_m3, prevoir
from src.train.train import plis

log = logging.getLogger("m3")
EXPERIENCE = "m3_rendement"
FEATURES = Path("data/processed/m3_features.parquet")
ORANGE = Path("reports/orange")
MODELE_ORANGE = Path("orange/orange_M3/m3_orange_modele.pkcls")
PORT_H2O = 54323          # serveur H2O propre à l'entraînement (le 54321 reste à H2O Flow)
JEUX = ["validation", "test"]
CIBLE = "ecart_rendement_pct"


# ---------------------------------------------------------------- données

def charger() -> dict[str, pd.DataFrame]:
    f = pd.read_parquet(FEATURES)
    return {jeu: f[f.jeu == jeu].reset_index(drop=True) for jeu in ["train", *JEUX]}


def categories_de(conf: dict) -> dict[str, list[str]]:
    """Listes FIXES des catégories (d'après params.yaml) : les mêmes codes à l'entraînement et en service."""
    t = conf["type_filiere"]
    return {"filiere": sorted(f for fs in t.values() for f in fs), "type_culture": sorted(t)}


def facteurs_de(conf: dict, r: dict) -> list[str]:
    return [f for f in conf["facteurs"]["utilises"] if not (r.get("sans_nasa") and f in conf["facteurs"]["nasa"])]


def empreinte_donnees() -> str:
    lock = yaml.safe_load(Path("dvc.lock").read_text())
    for o in lock["stages"].get("features_m3", {}).get("outs", []):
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
               "mae_cv": round(m.best_loss, 3)}


_H2O_DEMARRE = False


def demarrer_h2o(port: int = PORT_H2O) -> None:
    import h2o

    global _H2O_DEMARRE
    if not _H2O_DEMARRE:
        h2o.init(nthreads=-1, max_mem_size="4G", port=port, verbose=False)
        h2o.no_progress()
        _H2O_DEMARRE = True


CATEGORIELS = ("filiere", "type_culture")


def cadre_h2o(X, y=None, groupes=None, nom: str | None = None):
    """Tableau H2O : filière et type en catégories, le reste en nombres, pli = numéro de pli par saison."""
    import h2o

    df = X.astype({c: str for c in CATEGORIELS if c in X})
    types = {c: ("enum" if c in CATEGORIELS else "real") for c in X.columns}
    if y is not None:
        df[CIBLE], types[CIBLE] = np.asarray(y, dtype=float), "real"
    if groupes is not None:
        df["pli"], types["pli"] = groupes, "int"
    return h2o.H2OFrame(df, column_types=types, destination_frame=nom)


def automl_h2o(r: dict, graine: int, projet: str | None = None):
    """Réglage H2O AutoML de M3, commun à l'entraînement et à H2O Flow (h2o_flow.py --modele m3)."""
    from h2o.automl import H2OAutoML

    return H2OAutoML(max_runtime_secs=int(r["budget_s"]), max_models=r.get("max_modeles"), seed=graine,
                     sort_metric="MAE", keep_cross_validation_predictions=True,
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
                        "n_modeles": len(lb), "mae_cv": round(float(lb.iloc[0]["mae"]), 3),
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
    m = MoyenneHistorique() if r["regle"] == "moyenne" else Persistance()
    return m.fit(X, y), {"meilleur_algorithme": r["regle"]}


ENTRAINEURS = {"flaml": entrainer_flaml, "h2o": entrainer_h2o, "ebm": entrainer_ebm, "reference": entrainer_reference}


# ---------------------------------------------------------------- évaluation

def scores(jeu: str, g: pd.DataFrame) -> dict[str, float]:
    y, p = g[CIBLE].to_numpy(dtype=float), g.prevu.to_numpy(dtype=float)
    m = {f"mae_{jeu}": mean_absolute_error(y, p), f"rmse_{jeu}": float(np.sqrt(mean_squared_error(y, p))),
         f"r2_{jeu}": r2_score(y, p), f"biais_{jeu}": float(np.mean(p - y)),
         f"mae_moyenne_historique_{jeu}": float(np.mean(np.abs(y))),
         f"couverture_intervalle_{jeu}": float(np.mean((y >= g.ecart_bas - 1e-9) & (y <= g.ecart_haut + 1e-9))),
         f"largeur_intervalle_{jeu}": float(np.mean(g.ecart_haut - g.ecart_bas))}
    for t, gt in g.groupby("type_culture"):  # groupes Fairlearn de la phase 9 : pluviales / irriguées
        m[f"mae_{jeu}_{t}"] = mean_absolute_error(gt[CIBLE], gt.prevu)
    return m


def figure_observe_prevu(pred: pd.DataFrame, titre: str):
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.5), sharex=True, sharey=True)
    for ax, jeu in zip(axes, JEUX):
        g = pred[pred.jeu == jeu]
        for t, gt in g.groupby("type_culture"):
            ax.scatter(gt[CIBLE], gt.prevu, s=14, alpha=0.7, label=t)
        ax.plot([-100, 100], [-100, 100], ls="--", lw=1, color="grey")
        ax.axhline(0, lw=0.5, color="grey")
        ax.axvline(0, lw=0.5, color="grey")
        ax.set(title=f"{jeu} : MAE {mean_absolute_error(g[CIBLE], g.prevu):.1f} pts", xlabel="écart observé (%)",
               ylabel="écart prévu (%)")
        ax.legend(fontsize=8)
    fig.suptitle(titre)
    fig.tight_layout()
    return fig


def figure_filieres(pred: pd.DataFrame, titre: str):
    """MAE par filière (validation et test), à côté de la MAE de la moyenne historique."""
    e = pred.assign(err=(pred[CIBLE] - pred.prevu).abs(), ref=pred[CIBLE].abs())
    t = e.groupby(["filiere", "jeu"])[["err", "ref"]].mean().unstack("jeu")
    fig, ax = plt.subplots(figsize=(10, 4.5))
    x = np.arange(len(t))
    for i, jeu in enumerate(JEUX):
        ax.bar(x + (i - 0.5) * 0.4, t[("err", jeu)], width=0.38, label=f"modèle · {jeu}")
        ax.scatter(x + (i - 0.5) * 0.4, t[("ref", jeu)], marker="_", s=200, color="black",
                   label="moyenne historique" if i == 0 else None)
    ax.set_xticks(x, t.index, rotation=35, ha="right")
    ax.set(ylabel="MAE (points de %)", title=titre)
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


def exemple(tr: pd.DataFrame, facteurs: list[str]) -> pd.DataFrame:
    """Exemple d'entrée du modèle MLflow : 3 lignes complètes, nombres en décimaux."""
    return tr[facteurs].dropna().head(3).astype({c: float for c in facteurs if c not in CATEGORIELS})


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
        mlflow.set_tags({"outil": outil, "cycle": str(ent["cycle"]), "etape": "entrainement", "modele": "m3",
                         "execution": nom, "donnees_dvc": empreinte_donnees(),
                         "mode": "developpement" if budget_max else "complet"})
        mlflow.log_params({**{k: (",".join(v) if isinstance(v, list) else v) for k, v in r.items()
                              if k != "categories"},
                           "graine": ent["graine"], "facteurs": ",".join(facteurs), "n_facteurs": len(facteurs),
                           "n_train": len(tr), "n_validation": len(donnees["validation"]),
                           "n_test": len(donnees["test"]), "n_produits": tr.produit.nunique(),
                           "fourchette": f"conformal split (niveau {conf['intervalle']['niveau']})"})

        cles = ["produit", "saison", "jeu", "filiere", "type_culture", CIBLE]
        if outil == "orange":
            o = pd.read_csv(ORANGE / "m3_orange_predictions.csv")
            vt = pd.concat([donnees[j] for j in JEUX], ignore_index=True)
            pred = vt[cles].merge(o[["produit", "saison", "prevu"]], on=["produit", "saison"], how="inner")
            resume = json.loads((ORANGE / "m3_orange.json").read_text())
            infos = {"meilleur_algorithme": resume["meilleur"], "version_orange": resume["version_orange"]}
            for f in [*ORANGE.glob("m3_orange*"), MODELE_ORANGE]:
                if f.exists():
                    mlflow.log_artifact(str(f), "orange")
            modele = None
        else:
            t0 = time.time()
            modele, infos = ENTRAINEURS[outil](tr[facteurs], tr[CIBLE], plis(tr.saison, ent["plis_cv"]),
                                               r, ent["graine"], dossier)
            mlflow.log_metric("duree_entrainement_s", round(time.time() - t0, 1))
            pred = pd.concat([donnees[j][cles].assign(prevu=prevoir(outil, modele, donnees[j][facteurs],
                                                                    r["categories"]))
                              for j in JEUX], ignore_index=True)
        e = conf["ecretage_pct"]
        pred["prevu"] = pred.prevu.clip(-e, e)
        va = pred[pred.jeu == "validation"]
        fourchette = Fourchette(conf["intervalle"]["niveau"], e).fit(va[CIBLE], va.prevu)
        pred["ecart_bas"], pred["ecart_haut"] = fourchette.predict(pred.prevu)

        metriques = {"fourchette_bas": fourchette.bas_, "fourchette_haut": fourchette.haut_}
        for jeu in JEUX:
            metriques.update(scores(jeu, pred[pred.jeu == jeu]))
        mlflow.log_metrics({k: round(float(v), 4) for k, v in metriques.items()})
        mlflow.log_params({k: v for k, v in infos.items() if k not in ("chemin_binaire", "meilleure_config")})
        if "meilleure_config" in infos:
            mlflow.log_dict(infos["meilleure_config"], "meilleure_config.json")

        pred.round(2).to_csv(dossier / "predictions.csv", index=False)
        mlflow.log_artifact(str(dossier / "predictions.csv"))
        mlflow.log_figure(figure_observe_prevu(pred, nom), "observe_contre_prevu.png")
        mlflow.log_figure(figure_filieres(pred, nom), "erreur_par_filiere.png")
        plt.close("all")
        for fichier in dossier.glob("*"):
            if fichier.is_file() and fichier.suffix in {".csv", ".log"} and fichier.name != "predictions.csv":
                mlflow.log_artifact(str(fichier), "details")

        if modele is not None:
            chemin = infos["chemin_binaire"] if outil == "h2o" else str(dossier / "modele.joblib")
            if outil != "h2o":
                joblib.dump(modele, chemin)
            mlflow.pyfunc.log_model(name="modele", python_model=ModeleM3(outil, facteurs, r["categories"], fourchette),
                                    artifacts={"modele": chemin}, code_paths=["src"],
                                    input_example=exemple(tr, facteurs), pip_requirements=versions_paquets(outil))
        mlflow.set_tag("modele_journalise", "oui" if modele is not None else "non")

        log.info("%-24s MAE val %5.2f / test %5.2f | pluviales test %5.2f, irriguées test %5.2f | "
                 "(moyenne historique : val %.2f / test %.2f)", nom, metriques["mae_validation"],
                 metriques["mae_test"], metriques.get("mae_test_pluviale", np.nan),
                 metriques.get("mae_test_irriguee", np.nan), metriques["mae_moyenne_historique_validation"],
                 metriques["mae_moyenne_historique_test"])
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

    conf = yaml.safe_load(Path(args.params).read_text())["m3"]
    execs = conf["executions"]
    if args.execution:
        execs = {args.execution: execs[args.execution]}
    elif args.outil:
        execs = {k: v for k, v in execs.items() if v["outil"] == args.outil}
    if not (ORANGE / "m3_orange.json").exists():
        sautees = [k for k, v in execs.items() if v["outil"] == "orange"]
        if sautees:
            log.warning("Résultats Orange absents (make orange-m3) : %s sautée", ", ".join(sautees))
        execs = {k: v for k, v in execs.items() if v["outil"] != "orange"}

    donnees = charger()
    log.info("lignes : train %d, validation %d, test %d", *(len(donnees[j]) for j in ["train", *JEUX]))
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
