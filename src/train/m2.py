"""Entraînement de M2 (pluie → débit) : prévoir le débit de J+1 et « crue oui/non » (débit ≥ 10 m³/s).

Chaque exécution de params.yaml (m2.executions) devient une exécution MLflow dans l'expérience « m2_debit » avec :
paramètres, empreinte DVC des données, scores en validation et en test (PR-AUC « crue », rappel, précision,
par station), courbes précision-rappel, matrices de confusion, hydrogrammes, prédictions, et le modèle sous une
forme unique (ModeleM2, voir modele_m2.py) : probabilité de crue (l'outil de l'exécution) + débit en quantiles.

Règles :
- même découpage dans le temps que M1 (saisons ≤ 2015 / 2016-2019 / 2020-2023), même graine partout ;
- validation croisée interne des AutoML regroupée par saison (jamais deux jours d'une saison de part et d'autre) ;
- crues rares : poids des classes équilibrés, seuil de décision choisi sur la VALIDATION (meilleur F1 « crue ») ;
- débit de J+1 en quantiles : LightGBM quantile + MAPIE (calibré sur la validation), le même pour toutes les
  exécutions : ce qui change d'une exécution à l'autre, c'est le détecteur de crue.

Usage :
  python -m src.train.m2 --toutes                    # les 16 exécutions
  python -m src.train.m2 --outil flaml
  python -m src.train.m2 --execution ebm-0_interactions
  python -m src.train.m2 --toutes --budget-max 20    # mode développement : budgets plafonnés à 20 s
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
from sklearn.metrics import (
    ConfusionMatrixDisplay,
    average_precision_score,
    brier_score_loss,
    precision_recall_curve,
    precision_score,
    recall_score,
    roc_auc_score,
)

from src.train.modele import preparer
from src.train.modele_m2 import Climatologie, ModeleM2, Persistance, QuantilesDebit, proba_crue
from src.train.train import plis

log = logging.getLogger("m2")
EXPERIENCE = "m2_debit"
FEATURES = Path("data/processed/m2_features.parquet")
ORANGE = Path("reports/orange")
MODELE_ORANGE = Path("orange/orange_M2/m2_orange_modele.pkcls")
PORT_H2O = 54323          # serveur H2O propre à l'entraînement (le 54321 reste à H2O Flow)
JEUX = ["validation", "test"]


# ---------------------------------------------------------------- données

def charger() -> dict[str, pd.DataFrame]:
    f = pd.read_parquet(FEATURES)
    return {jeu: f[f.jeu == jeu].reset_index(drop=True) for jeu in ["train", *JEUX]}


def facteurs_de(conf: dict, r: dict) -> list[str]:
    return [f for f in conf["facteurs"]["utilises"] if not (r.get("sans_nasa") and f in conf["facteurs"]["nasa"])]


def empreinte_donnees() -> str:
    lock = yaml.safe_load(Path("dvc.lock").read_text())
    for o in lock["stages"].get("features_m2", {}).get("outs", []):
        if o["path"] == str(FEATURES):
            return o["md5"]
    return "inconnue"


def poids(y: pd.Series, actif: bool) -> np.ndarray:
    """Poids équilibrés : les jours de crue (rares) pèsent autant, au total, que les autres."""
    y = np.asarray(y)
    if not actif:
        return np.ones(len(y))
    n, n_oui = len(y), max((y == "oui").sum(), 1)
    return np.where(y == "oui", n / (2 * n_oui), n / (2 * (n - n_oui)))


# ---------------------------------------------------------------- entraînement par outil

def entrainer_flaml(X, y, groupes, r, graine, dossier):
    from flaml import AutoML

    m = AutoML(mlflow_logging=False)
    m.fit(preparer(X), y, task="classification", metric="ap", time_budget=int(r["budget_s"]), seed=graine,
          eval_method="cv", n_splits=r["plis_cv"], split_type="group", groups=groupes,
          sample_weight=poids(y, r["poids_classes"]), estimator_list=r.get("estimateurs", "auto"),
          log_file_name=str(dossier / "flaml.log"), verbose=0)
    return m, {"meilleur_algorithme": m.best_estimator, "meilleure_config": m.best_config,
               "pr_auc_cv": round(1 - m.best_loss, 4)}


_H2O_DEMARRE = False


def demarrer_h2o(port: int = PORT_H2O) -> None:
    import h2o

    global _H2O_DEMARRE
    if not _H2O_DEMARRE:
        h2o.init(nthreads=-1, max_mem_size="4G", port=port, verbose=False)
        h2o.no_progress()
        _H2O_DEMARRE = True


def cadre_h2o(X, y=None, groupes=None, nom: str | None = None):
    """Tableau H2O : station et crue en catégories, pli = numéro de pli par saison."""
    import h2o

    df = X.assign(station=X.station.astype(str))
    types = {c: ("enum" if c == "station" else "real") for c in X.columns}
    if y is not None:
        df["crue"], types["crue"] = np.asarray(y), "enum"
    if groupes is not None:
        df["pli"], types["pli"] = groupes, "int"
    return h2o.H2OFrame(df, column_types=types, destination_frame=nom)


def automl_h2o(r: dict, graine: int, projet: str | None = None):
    """Réglage H2O AutoML de M2, commun à l'entraînement et à H2O Flow (h2o_flow.py --modele m2)."""
    from h2o.automl import H2OAutoML

    return H2OAutoML(max_runtime_secs=int(r["budget_s"]), max_models=r.get("max_modeles"), seed=graine,
                     sort_metric="AUCPR", balance_classes=bool(r.get("poids_classes", True)),
                     keep_cross_validation_predictions=True,
                     exclude_algos=["StackedEnsemble"] if r.get("sans_empiles") else None, verbosity=None,
                     project_name=projet)


def entrainer_h2o(X, y, groupes, r, graine, dossier):
    import h2o

    demarrer_h2o()
    aml = automl_h2o(r, graine)
    aml.train(x=list(X.columns), y="crue", training_frame=cadre_h2o(X, y, groupes), fold_column="pli")
    lb = aml.leaderboard.as_data_frame(use_multi_thread=False)
    lb.to_csv(dossier / "h2o_classement.csv", index=False)
    chemin = h2o.save_model(aml.leader, path=str(dossier / "h2o_binaire"), force=True)
    return aml.leader, {"meilleur_algorithme": aml.leader.algo, "modele_h2o": aml.leader.model_id,
                        "n_modeles": len(lb), "pr_auc_cv": round(float(lb.iloc[0]["aucpr"]), 4),
                        "chemin_binaire": chemin}


def entrainer_ebm(X, y, groupes, r, graine, dossier):
    from interpret.glassbox import ExplainableBoostingClassifier

    m = ExplainableBoostingClassifier(interactions=r["interactions"], random_state=graine, n_jobs=-1)
    m.fit(preparer(X), y, sample_weight=poids(y, r["poids_classes"]))
    imp = pd.DataFrame({"terme": m.term_names_, "importance": m.term_importances()}).sort_values(
        "importance", ascending=False)
    imp.to_csv(dossier / "ebm_importances.csv", index=False)
    return m, {"meilleur_algorithme": "ebm", "termes_principaux": ", ".join(imp.terme.head(5))}


def entrainer_reference(X, y, groupes, r, graine, dossier):
    m = Persistance(r["seuil_crue_m3s"]) if r["regle"] == "persistance" else Climatologie()
    return m.fit(X, y), {"meilleur_algorithme": r["regle"]}


ENTRAINEURS = {"flaml": entrainer_flaml, "h2o": entrainer_h2o, "ebm": entrainer_ebm, "reference": entrainer_reference}


# ---------------------------------------------------------------- évaluation

def seuil_optimal(vrai: np.ndarray, p: np.ndarray) -> float:
    """Seuil de décision qui maximise le F1 « crue » (choisi sur la validation, jamais sur le test)."""
    prec, rapp, seuils = precision_recall_curve(vrai, p)
    f1 = np.where(prec + rapp > 0, 2 * prec * rapp / np.maximum(prec + rapp, 1e-12), 0)[:-1]
    return float(seuils[np.argmax(f1)]) if len(seuils) else 0.5


def scores(jeu: str, g: pd.DataFrame, seuil: float) -> dict[str, float]:
    vrai, p = (g.crue == "oui").to_numpy(), g.p_crue.to_numpy()
    prevu = p >= seuil
    m = {f"n_crues_{jeu}": int(vrai.sum()), f"brier_{jeu}": brier_score_loss(vrai, p)}
    if vrai.any():
        m[f"pr_auc_crue_{jeu}"] = average_precision_score(vrai, p)
        m[f"roc_auc_{jeu}"] = roc_auc_score(vrai, p)
        m[f"rappel_crue_{jeu}"] = recall_score(vrai, prevu, zero_division=0)
    m[f"precision_crue_{jeu}"] = precision_score(vrai, prevu, zero_division=0)
    r, pr = m.get(f"rappel_crue_{jeu}", 0), m[f"precision_crue_{jeu}"]
    m[f"f1_crue_{jeu}"] = 0 if r + pr == 0 else 2 * r * pr / (r + pr)
    m[f"fausses_alertes_{jeu}"] = int((prevu & ~vrai).sum())
    for st, gs in g.groupby("station"):  # par station (groupes Fairlearn de la phase 5)
        v = (gs.crue == "oui").to_numpy()
        m[f"n_crues_{jeu}_{st}"] = int(v.sum())
        if v.any():
            m[f"pr_auc_crue_{jeu}_{st}"] = average_precision_score(v, gs.p_crue)
            m[f"rappel_crue_{jeu}_{st}"] = recall_score(v, gs.p_crue >= seuil, zero_division=0)
    y, q = g.debit_j1.to_numpy(), g[["debit_q10", "debit_q50", "debit_q90"]].to_numpy()
    dedans = (y >= q[:, 0] - 1e-9) & (y <= q[:, 2] + 1e-9)
    m[f"couverture_q10_q90_{jeu}"] = dedans.mean()
    if vrai.any():
        m[f"couverture_q10_q90_crues_{jeu}"] = dedans[vrai].mean()
    m[f"largeur_intervalle_{jeu}"] = (q[:, 2] - q[:, 0]).mean()
    m[f"mae_debit_q50_{jeu}"] = np.abs(y - q[:, 1]).mean()
    return m


def figure_pr(pred: pd.DataFrame, titre: str):
    fig, axes = plt.subplots(1, 2, figsize=(10, 4))
    for ax, jeu in zip(axes, JEUX):
        g = pred[pred.jeu == jeu]
        v = (g.crue == "oui").to_numpy()
        if v.any():
            prec, rapp, _ = precision_recall_curve(v, g.p_crue)
            ax.step(rapp, prec, where="post", lw=2)
            ax.axhline(v.mean(), ls="--", lw=1, color="grey")
            ax.set_title(f"{jeu} : PR-AUC {average_precision_score(v, g.p_crue):.2f} ({v.sum()} jours de crue)")
        ax.set(xlabel="rappel « crue »", ylabel="précision « crue »", xlim=(0, 1), ylim=(0, 1.02))
    fig.suptitle(titre)
    fig.tight_layout()
    return fig


def figure_confusion(pred: pd.DataFrame, seuil: float, titre: str):
    fig, axes = plt.subplots(1, 2, figsize=(9, 4))
    for ax, jeu in zip(axes, JEUX):
        g = pred[pred.jeu == jeu]
        ConfusionMatrixDisplay.from_predictions(g.crue, np.where(g.p_crue >= seuil, "oui", "non"),
                                                labels=["non", "oui"], ax=ax, colorbar=False)
        ax.set_title(f"{jeu} ({len(g)} jours)")
    fig.suptitle(f"{titre} — seuil de décision {seuil:.2f}")
    fig.tight_layout()
    return fig


def figure_hydrogramme(pred: pd.DataFrame, seuil_crue: float, seuil: float, titre: str):
    """Débit observé de J+1 et intervalle [q10, q90] autour de la plus forte crue de chaque jeu (Aït Melloul)."""
    fig, axes = plt.subplots(2, 1, figsize=(10, 6.5))
    for ax, jeu in zip(axes, JEUX):
        g = pred[(pred.jeu == jeu) & (pred.station == "ait_melloul")].sort_values("date")
        if g.empty:
            continue
        pic = g.date.iloc[int(np.argmax(g.debit_j1.to_numpy()))]
        g = g[(g.date >= pic - pd.Timedelta(days=30)) & (g.date <= pic + pd.Timedelta(days=30))]
        jour = g.date + pd.Timedelta(days=1)
        ax.fill_between(jour, g.debit_q10, g.debit_q90, alpha=0.3, label="intervalle q10–q90")
        ax.plot(jour, g.debit_q50, lw=1, label="q50 prévu")
        ax.plot(jour, g.debit_j1, color="black", lw=1.5, label="débit observé")
        alerte = g[g.p_crue >= seuil]
        ax.scatter(alerte.date + pd.Timedelta(days=1), alerte.debit_j1, color="red", s=20, zorder=3,
                   label="alerte crue")
        ax.axhline(seuil_crue, ls="--", lw=1, color="grey")
        ax.set_yscale("symlog", linthresh=1)
        ax.set(ylabel="m³/s", title=f"Aït Melloul, {jeu} : autour du pic du {pic.date() + pd.Timedelta(days=1)}")
        ax.legend(fontsize=8, loc="upper left")
    fig.suptitle(titre)
    fig.tight_layout()
    return fig


def versions_paquets(outil: str) -> list[str]:
    from importlib.metadata import version

    base = ["mlflow", "pandas", "numpy", "scikit-learn", "joblib", "lightgbm", "mapie"]
    extra = {"flaml": ["flaml", "xgboost"], "h2o": ["h2o"], "ebm": ["interpret-core"]}.get(outil, [])
    out = []
    for p in base + extra:
        try:
            out.append(f"{p}=={version(p)}")
        except Exception:  # noqa: BLE001
            out.append(p)
    return out


def exemple(tr: pd.DataFrame, tous: list[str]) -> pd.DataFrame:
    """Exemple d'entrée du modèle MLflow : 3 jours complets, nombres en décimaux (le schéma accepte les trous)."""
    return tr[tous].dropna().head(3).astype({c: float for c in tous if c != "station"})


# ---------------------------------------------------------------- quantiles (communs à toutes les exécutions)

_QUANTILES: QuantilesDebit | None = None


def quantiles(conf: dict, donnees: dict) -> QuantilesDebit:
    global _QUANTILES
    if _QUANTILES is None:
        fac = conf["facteurs"]["utilises"]
        tr, va = donnees["train"], donnees["validation"]
        _QUANTILES = QuantilesDebit(conf["quantiles"]["niveau"], conf["entrainement"]["graine"]).fit(
            tr[fac], tr.debit_j1, va[fac], va.debit_j1)
    return _QUANTILES


# ---------------------------------------------------------------- une exécution

def lancer(nom: str, reglage: dict, conf: dict, donnees: dict, budget_max: float | None) -> str:
    import joblib
    import mlflow

    ent = conf["entrainement"]
    r = {**reglage, "plis_cv": ent["plis_cv"], "poids_classes": ent["poids_classes"],
         "seuil_crue_m3s": conf["seuil_crue_m3s"]}
    if budget_max and "budget_s" in r:
        r["budget_s"] = min(r["budget_s"], budget_max)
    facteurs = facteurs_de(conf, r)
    tous = conf["facteurs"]["utilises"]
    outil = r["outil"]
    tr = donnees["train"]
    q = quantiles(conf, donnees)

    mlflow.set_experiment(EXPERIENCE)
    with mlflow.start_run(run_name=nom) as run, tempfile.TemporaryDirectory() as tmp:
        dossier = Path(tmp)
        mlflow.set_tags({"outil": outil, "cycle": str(ent["cycle"]), "etape": "entrainement", "modele": "m2",
                         "execution": nom, "donnees_dvc": empreinte_donnees(),
                         "mode": "developpement" if budget_max else "complet"})
        mlflow.log_params({**{k: (",".join(v) if isinstance(v, list) else v) for k, v in r.items()},
                           "graine": ent["graine"], "facteurs": ",".join(facteurs), "n_facteurs": len(facteurs),
                           "n_train": len(tr), "n_crues_train": int((tr.crue == "oui").sum()),
                           "n_validation": len(donnees["validation"]), "n_test": len(donnees["test"]),
                           "quantiles": f"LightGBM quantile + MAPIE (niveau {conf['quantiles']['niveau']})"})

        cles = ["date", "jeu", "crue", "debit_j1", *tous]  # station et debit_j sont déjà des facteurs
        if outil == "orange":
            o = pd.read_csv(ORANGE / "m2_orange_predictions.csv", parse_dates=["date"])
            vt = pd.concat([donnees[j] for j in JEUX], ignore_index=True)
            pred = vt[cles].merge(o[["station", "date", "p_crue"]], on=["station", "date"], how="inner")
            resume = json.loads((ORANGE / "m2_orange.json").read_text())
            infos = {"meilleur_algorithme": resume["meilleur"], "version_orange": resume["version_orange"]}
            for f in [*ORANGE.glob("m2_orange*"), MODELE_ORANGE]:
                if f.exists():
                    mlflow.log_artifact(str(f), "orange")
            modele = None
        else:
            t0 = time.time()
            modele, infos = ENTRAINEURS[outil](tr[facteurs], tr.crue, plis(tr.saison, ent["plis_cv"]),
                                               r, ent["graine"], dossier)
            mlflow.log_metric("duree_entrainement_s", round(time.time() - t0, 1))
            pred = pd.concat([donnees[j][cles].assign(p_crue=proba_crue(outil, modele, donnees[j][facteurs]))
                              for j in JEUX], ignore_index=True)
        pred = pd.concat([pred.reset_index(drop=True), q.predict(pred[tous]).reset_index(drop=True)], axis=1)

        va = pred[pred.jeu == "validation"]
        seuil = seuil_optimal((va.crue == "oui").to_numpy(), va.p_crue.to_numpy())
        pred["prevu"] = np.where(pred.p_crue >= seuil, "oui", "non")
        metriques = {"seuil_decision": seuil}
        for jeu in JEUX:
            metriques.update(scores(jeu, pred[pred.jeu == jeu], seuil))
        mlflow.log_metrics({k: round(float(v), 4) for k, v in metriques.items()})
        mlflow.log_params({k: v for k, v in infos.items() if k not in ("chemin_binaire", "meilleure_config")})
        if "meilleure_config" in infos:
            mlflow.log_dict(infos["meilleure_config"], "meilleure_config.json")

        sortie = pred[["station", "date", "jeu", "crue", "prevu", "p_crue", "debit_j", "debit_j1", "debit_q10",
                       "debit_q50", "debit_q90"]].round(4)
        sortie.to_csv(dossier / "predictions.csv", index=False)
        mlflow.log_artifact(str(dossier / "predictions.csv"))
        mlflow.log_figure(figure_pr(pred, nom), "courbes_precision_rappel.png")
        mlflow.log_figure(figure_confusion(pred, seuil, nom), "matrices_confusion.png")
        mlflow.log_figure(figure_hydrogramme(pred, conf["seuil_crue_m3s"], seuil, nom), "hydrogrammes.png")
        plt.close("all")
        for fichier in dossier.glob("*"):
            if fichier.is_file() and fichier.suffix in {".csv", ".log"} and fichier.name != "predictions.csv":
                mlflow.log_artifact(str(fichier), "details")

        if modele is not None:
            chemin = infos["chemin_binaire"] if outil == "h2o" else str(dossier / "modele.joblib")
            if outil != "h2o":
                joblib.dump(modele, chemin)
            joblib.dump(q, dossier / "quantiles.joblib")
            mlflow.pyfunc.log_model(name="modele", python_model=ModeleM2(outil, facteurs, seuil, tous),
                                    artifacts={"modele": chemin, "quantiles": str(dossier / "quantiles.joblib")},
                                    code_paths=["src"], input_example=exemple(tr, tous),
                                    pip_requirements=versions_paquets(outil))
        mlflow.set_tag("modele_journalise", "oui" if modele is not None else "non")

        log.info("%-26s PR-AUC crue val %.3f / test %.3f | test rappel %.2f précision %.2f (seuil %.2f)", nom,
                 metriques.get("pr_auc_crue_validation", np.nan), metriques.get("pr_auc_crue_test", np.nan),
                 metriques.get("rappel_crue_test", np.nan), metriques["precision_crue_test"], seuil)
        return run.info.run_id


# ---------------------------------------------------------------- programme

def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    for bruyant in ("flaml", "h2o", "urllib3", "mlflow", "interpret"):
        logging.getLogger(bruyant).setLevel(logging.WARNING)
    for h in logging.getLogger().handlers:  # MAPIE écrit « predictions ill-sorted » sur le journal racine
        h.addFilter(lambda rec: rec.name != "root")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    choix = ap.add_mutually_exclusive_group(required=True)
    choix.add_argument("--toutes", action="store_true")
    choix.add_argument("--outil", choices=["reference", "orange", "flaml", "h2o", "ebm"])
    choix.add_argument("--execution")
    ap.add_argument("--budget-max", type=float, help="plafond des budgets en secondes (développement)")
    ap.add_argument("--params", default="params.yaml")
    args = ap.parse_args()

    conf = yaml.safe_load(Path(args.params).read_text())["m2"]
    execs = conf["executions"]
    if args.execution:
        execs = {args.execution: execs[args.execution]}
    elif args.outil:
        execs = {k: v for k, v in execs.items() if v["outil"] == args.outil}
    if not (ORANGE / "m2_orange.json").exists():
        sautees = [k for k, v in execs.items() if v["outil"] == "orange"]
        if sautees:
            log.warning("Résultats Orange absents (make orange-m2) : %s sautée", ", ".join(sautees))
        execs = {k: v for k, v in execs.items() if v["outil"] != "orange"}

    donnees = charger()
    log.info("lignes : train %d, validation %d, test %d ; jours de crue : %s", *(len(donnees[j]) for j in
             ["train", *JEUX]), {j: int((donnees[j].crue == "oui").sum()) for j in ["train", *JEUX]})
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
