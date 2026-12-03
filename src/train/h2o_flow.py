"""Voir les entraînements H2O de M1, M2 ou M3 dans l'interface web H2O Flow (http://localhost:54321).

H2O Flow n'affiche que ce qui est dans un serveur H2O en marche ; celui de l'entraînement est arrêté à la fin
de train.py. Ce script démarre un serveur, y charge les données, rejoue les exécutions H2O de params.yaml avec
exactement le même réglage (automl_h2o de train.py, même graine), chacune sous son nom (projet AutoML = nom de
l'exécution), calcule les scores du meilleur modèle en validation et en test, puis laisse le serveur ouvert
jusqu'à Ctrl+C. Rien n'est écrit dans MLflow : c'est de la visualisation.

M2 (--modele m2) : mêmes exécutions, préfixées « m2- » (projet m2-h2o-60, tableaux m2_train_m2-h2o-60…), classées
par PR-AUC « crue » (AUCPR) ; classement global : m2_classement_global_validation (aussi _cv et _test).
M3 (--modele m3) : préfixe « m3- », classées par MAE de l'écart de rendement ; m3_classement_global_validation…
M4 (--modele m4) : préfixe « m4- », classées par MAE de la variation de réserve (Mm³), plis par années

Dans Flow :
  Model → List All Models          tous les modèles entraînés (courbes, importances, matrices de confusion)
  cellule  getLeaderboard "h2o-60" le classement d'une exécution (remplacer par son nom)
  cellule  getFrameData "classement_global_validation"      le classement de TOUS les modèles de toutes les
           exécutions (aussi _cv et _test) ; mis à jour après chaque exécution
  Data  → List All Frames          données (m1_train_…, m1_validation_…, m1_test_…) et prédictions

Usage :
  python -m src.train.h2o_flow                               # les 5 exécutions H2O (≈ 30 min)
  python -m src.train.h2o_flow --execution h2o-10_modeles-300
  python -m src.train.h2o_flow --budget-max 60               # rejouer plus vite (budgets plafonnés)
  python -m src.train.h2o_flow --classement                  # (re)construit le classement global dans le serveur
  python -m src.train.h2o_flow --modele m2                   # M2 (crue de J+1) ; s'ajoute à M1 si le serveur tourne
  python -m src.train.h2o_flow --modele m3                   # M3 (écart de rendement) ; s'ajoute au serveur ouvert
  python -m src.train.h2o_flow --modele m4                   # M4 (réserve des barrages à J+7)
"""
from __future__ import annotations

import argparse
import logging
import time
from pathlib import Path

import yaml

from src.train import m2 as m2_train
from src.train import m3 as m3_train
from src.train import m4 as m4_train
from src.train.train import automl_h2o, cadre_h2o, charger, plis

log = logging.getLogger("h2o_flow")

# Ce qui change d'un modèle à l'autre : réglage AutoML, tableau H2O, cible, métrique de classement, préfixe des noms.
MODELES = {
    "m1": {"automl": automl_h2o, "cadre": cadre_h2o, "cible": "classe", "metrique": "mean_per_class_error",
           "prefixe": "", "charger": charger, "colonnes": ["logloss"],
           "score": ("erreur moyenne par classe", lambda perf: perf.mean_per_class_error())},
    "m2": {"automl": m2_train.automl_h2o, "cadre": m2_train.cadre_h2o, "cible": "crue", "metrique": "AUCPR",
           "prefixe": "m2-", "charger": lambda params: m2_train.charger(), "colonnes": ["logloss"],
           "score": ("PR-AUC crue", lambda perf: perf.aucpr())},
    "m3": {"automl": m3_train.automl_h2o, "cadre": m3_train.cadre_h2o, "cible": m3_train.CIBLE, "metrique": "MAE",
           "prefixe": "m3-", "charger": lambda params: m3_train.charger(), "colonnes": ["rmse"],
           "score": ("MAE (points de %)", lambda perf: perf.mae())},
    "m4": {"automl": m4_train.automl_h2o, "cadre": m4_train.cadre_h2o, "cible": m4_train.CIBLE, "metrique": "MAE",
           "prefixe": "m4-", "charger": lambda params: m4_train.charger(), "colonnes": ["rmse"],
           "score": ("MAE (Mm³)", lambda perf: perf.mae()), "colonne_plis": "annee"},
}


def classement_global(execs: list[str], top: int = 10, modele: str = "m1") -> None:
    """Classement de TOUS les modèles de toutes les exécutions H2O, construit dans le serveur H2O.

    h2o.make_leaderboard réunit les modèles des différents AutoML dans un seul classement. On en crée trois,
    enregistrés comme tableaux H2O (visibles dans Flow : Data → List All Frames) :
      classement_global_cv          scores de validation croisée par saison (données d'entraînement)
      classement_global_validation  scores sur la validation 2016-2019 (celle qui sert à choisir)
      classement_global_test        scores sur le test 2020-2023 (pour rendre compte seulement)
    Colonne « execution » = l'exécution qui a produit le modèle.
    """
    import warnings

    import h2o
    from h2o.automl import get_automl

    warnings.filterwarnings("ignore")
    cfg = MODELES[modele]
    debut = "" if modele == "m1" else f"{modele}_"
    amls, origine = [], {}
    for nom in execs:
        try:
            aml = get_automl(nom)
            ids = aml.leaderboard.as_data_frame(use_multi_thread=False).model_id
        except Exception:  # noqa: BLE001
            log.info("%s : pas encore prête, absente du classement global", nom)
            continue
        amls.append(aml)
        origine.update(dict.fromkeys(ids, nom))
    if not amls:
        log.warning("aucune exécution H2O prête dans le serveur")
        return
    for jeu in ["cv", "validation", "test"]:
        cadre = None if jeu == "cv" else h2o.get_frame(f"{modele}_{jeu}_{amls[0].project_name}")
        lb = h2o.make_leaderboard(amls, leaderboard_frame=cadre, sort_metric=cfg["metrique"].lower(),
                                  extra_columns="ALL" if cadre else ["algo", "training_time_ms"]
                                  ).as_data_frame(use_multi_thread=False)
        lb.insert(0, "rang", range(1, len(lb) + 1))
        lb.insert(2, "execution", lb.model_id.map(origine))
        h2o.H2OFrame(lb, destination_frame=f"{debut}classement_global_{jeu}")
        log.info("%sclassement_global_%s : %d modèles de %d exécutions — %d premiers :\n%s", debut, jeu, len(lb),
                 len(amls), top, lb.head(top)[["rang", "model_id", "execution", cfg["metrique"].lower(), *cfg["colonnes"]]]
                 .round(3).to_string(index=False))


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--execution", help="une seule exécution H2O de params.yaml")
    ap.add_argument("--budget-max", type=float, help="plafond des budgets en secondes")
    ap.add_argument("--port", type=int, default=54321)
    ap.add_argument("--classement", action="store_true",
                    help="seulement (re)construire le classement global dans le serveur déjà ouvert")
    ap.add_argument("--modele", choices=list(MODELES), default="m1")
    args = ap.parse_args()
    cfg = MODELES[args.modele]

    import h2o

    if args.classement:
        logging.getLogger().setLevel(logging.INFO)
        h2o.connect(url=f"http://localhost:{args.port}", verbose=False)
        conf = yaml.safe_load(Path("params.yaml").read_text())[args.modele]
        classement_global([cfg["prefixe"] + k for k, v in conf["executions"].items() if v["outil"] == "h2o"],
                          modele=args.modele)
        return

    params = yaml.safe_load(Path("params.yaml").read_text())
    conf = params[args.modele]
    ent = conf["entrainement"]
    execs = {k: v for k, v in conf["executions"].items() if v["outil"] == "h2o"}
    if args.execution:
        execs = {args.execution: execs[args.execution]}
    donnees = cfg["charger"](params)

    try:  # serveur déjà ouvert (par ex. M1) : on y ajoute ce modèle, et on le laisse ouvert en partant
        h2o.connect(url=f"http://localhost:{args.port}", verbose=False)
        a_nous = False
    except Exception:  # noqa: BLE001
        h2o.init(nthreads=-1, max_mem_size="4G", port=args.port, verbose=False)
        a_nous = True
    h2o.no_progress()
    log.info("H2O Flow : http://localhost:%d (les résultats apparaissent au fil de l'eau)", args.port)
    try:
        tr = donnees["train"]
        for cle, reglage in execs.items():
            nom = cfg["prefixe"] + cle
            r = {**reglage, "poids_classes": conf["entrainement"].get("poids_classes", False)}
            if args.budget_max:
                r["budget_s"] = min(r["budget_s"], args.budget_max)
            facteurs = [f for f in conf["facteurs"]["utilises"]
                        if not (r.get("sans_nasa") and f in conf["facteurs"]["nasa"])]
            groupes = plis(tr[cfg.get("colonne_plis", "saison")], ent["plis_cv"])
            hf = cfg["cadre"](tr[facteurs], tr[cfg["cible"]], groupes,
                              nom=f"{args.modele}_train_{nom}")
            log.info("%s : AutoML %d s …", nom, r["budget_s"])
            aml = cfg["automl"](r, ent["graine"], projet=nom)
            aml.train(x=facteurs, y=cfg["cible"], training_frame=hf, fold_column="pli")
            for jeu in ["validation", "test"]:
                d = donnees[jeu]
                cadre = cfg["cadre"](d[facteurs], d[cfg["cible"]], nom=f"{args.modele}_{jeu}_{nom}")
                perf = aml.leader.model_performance(cadre)  # scores visibles dans Flow (modèle → métriques)
                h2o.assign(aml.leader.predict(cadre), f"predictions_{jeu}_{nom}")
                libelle, score = cfg["score"]
                log.info("%s : %s en %s, %s %.3f", nom, aml.leader.model_id, jeu, libelle, score(perf))
            log.info("%s : %d modèles au classement", nom, len(aml.leaderboard))
            classement_global([cfg["prefixe"] + k for k in execs], modele=args.modele)
        log.info("Prêt : http://localhost:%d — Ctrl+C pour arrêter le serveur H2O.", args.port)
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
    finally:
        if a_nous:
            h2o.cluster().shutdown()
            log.info("serveur H2O arrêté")


if __name__ == "__main__":
    main()
