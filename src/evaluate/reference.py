"""Scores de référence de M1 : le minimum que l'AutoML devra battre.

Deux règles simples, évaluées à chaque date de décision (1er novembre, 1er décembre, …) :
- « cumul_normale » : on compare le cumul de pluie depuis le 1er septembre aux cumuls à la même date
  des saisons d'entraînement ; son tercile donne la classe prévue (on suppose que la suite de la saison
  ressemblera au début).
- « toujours_normale » : prévoit toujours « normale » (la climatologie).

Résultats : reports/metrics/m1_reference.json (suivi par DVC) + deux exécutions dans MLflow (expérience m1_saison).
Usage     : python -m src.evaluate.reference [--sans-mlflow]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from sklearn.metrics import f1_score, precision_score, recall_score

from src.features.cible import classer

log = logging.getLogger("reference")


def cumul_a_date(pluie: pd.DataFrame, mmjj: str) -> pd.Series:
    """Cumul depuis le 1er septembre jusqu'à la veille de la date de décision, par station et saison."""
    mois, jour = map(int, mmjj.split("-"))
    p = pluie.copy()
    annee = p.saison + (mois < 9)
    limite = pd.to_datetime({"year": annee, "month": mois, "day": jour})
    return p[p.date < limite].groupby(["station", "saison"]).pluie_mm.sum()


def predire_cumul_normale(pluie: pd.DataFrame, saisons: pd.DataFrame, dates: list[str]) -> pd.DataFrame:
    lignes = []
    train = saisons[(saisons.jeu == "train") & saisons.complete]
    for d in dates:
        c = cumul_a_date(pluie, d).rename("cumul_date").reset_index()
        c = c.merge(saisons[["station", "saison", "jeu", "classe"]], on=["station", "saison"])
        ref = c.merge(train[["station", "saison"]], on=["station", "saison"])
        q = ref.groupby("station").cumul_date.quantile([1 / 3, 2 / 3]).unstack()
        for _, r in c[c.classe != ""].iterrows():
            t33, t67 = q.loc[r.station] if r.station in q.index else (np.nan, np.nan)
            lignes.append({**r.to_dict(), "date_decision": d, "prevu": classer(r.cumul_date, t33, t67)})
    return pd.DataFrame(lignes)


def scores(y_vrai, y_prevu) -> dict[str, float]:
    return {
        "rappel_seche": recall_score(y_vrai, y_prevu, labels=["seche"], average="macro", zero_division=0),
        "precision_seche": precision_score(y_vrai, y_prevu, labels=["seche"], average="macro", zero_division=0),
        "f1_macro": f1_score(y_vrai, y_prevu, labels=["seche", "normale", "humide"], average="macro", zero_division=0),
        "n": float(len(y_vrai)),
    }


def empreinte_donnees() -> str:
    return hashlib.md5(Path("data/raw/datagov.dvc").read_bytes()).hexdigest()[:12]


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--params", default="params.yaml")
    ap.add_argument("--sans-mlflow", action="store_true", help="ne rien envoyer à MLflow (tests, CI)")
    args = ap.parse_args()
    params = yaml.safe_load(Path(args.params).read_text())
    conf = params["m1"]
    pluie = pd.read_parquet(Path(params["parse"]["dossier_sortie"]) / "pluie.parquet")
    saisons = pd.read_csv("data/processed/saisons.csv", keep_default_na=False, na_values=[""])
    saisons["classe"] = saisons.classe.fillna("")

    pred = predire_cumul_normale(pluie, saisons, conf["dates_decision"])
    pred["toujours_normale"] = "normale"
    resultats = {}
    for regle, col in [("cumul_normale", "prevu"), ("toujours_normale", "toujours_normale")]:
        for jeu in ["validation", "test"]:
            sel = pred[pred.jeu == jeu]
            resultats[f"{regle}/{jeu}"] = {k: round(v, 4) for k, v in scores(sel.classe, sel[col]).items()}
    par_date = (pred[pred.jeu == "test"].groupby("date_decision")
                .apply(lambda g: round(scores(g.classe, g.prevu)["rappel_seche"], 3), include_groups=False))

    out = Path("reports/metrics")
    out.mkdir(parents=True, exist_ok=True)
    (out / "m1_reference.json").write_text(json.dumps(
        {"resultats": resultats, "rappel_seche_test_par_date": par_date.to_dict()}, indent=2, ensure_ascii=False))
    pred.to_csv(out / "m1_reference_predictions.csv", index=False)
    log.info("résultats :\n%s", pd.DataFrame(resultats).T.to_string())
    log.info("rappel « sèche » (test) par date de décision : %s", par_date.to_dict())

    if not args.sans_mlflow:
        import mlflow
        mlflow.set_experiment("m1_saison")
        for regle in ["cumul_normale", "toujours_normale"]:
            with mlflow.start_run(run_name=f"reference-{regle}"):
                mlflow.log_params({"outil": "reference", "regle": regle, "cycle": 1, "donnees_dvc": empreinte_donnees(),
                                   "stations": ",".join(sorted(pred.station.unique())),
                                   "dates_decision": ",".join(conf["dates_decision"])})
                for jeu in ["validation", "test"]:
                    for k, v in resultats[f"{regle}/{jeu}"].items():
                        mlflow.log_metric(f"{k}_{jeu}", v)
                mlflow.log_artifact(str(out / "m1_reference.json"))
        log.info("deux exécutions enregistrées dans MLflow (expérience m1_saison)")


if __name__ == "__main__":
    main()
