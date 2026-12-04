"""Phase 5 · Promotion : le choix du @champion devient automatique et passe par la porte de qualité.

Pour un modèle (M1 à M4) et le cycle en cours (params.yaml) :
1. le meilleur modèle de chaque outil (FLAML, H2O, EBM, référence) devient une version du registre MLflow
   (option B : 4 versions par cycle, étiquettes outil, cycle, donnees_dvc, porte_qualite) ;
2. @challenger = la meilleure de ces versions (mêmes règles de sélection, sur la validation, que les scripts
   registre*.py) ;
3. porte de qualité, sur chaque version du cycle :
   a) meilleure que le @champion actuel (sur la validation) ;
   b) équité (Fairlearn) : écart entre les 2 groupes du cahier des charges sous le seuil, sur le jeu d'audit ;
   c) calibration : la fourchette 10 %–90 % contient la valeur observée dans environ 80 % des cas (M1 sans
      fourchette : la probabilité moyenne de « sèche » est proche de la fréquence observée) ;
4. décision : si le @challenger passe les 3 contrôles, @champion bascule sur lui ; sinon il garde l'étiquette
   « échec : raison » et une alerte est émise (journal + reports/metrics/promotion_<modele>.json
   et Node-RED : événement « promotion_refusee », e-mail et notification de l’équipe).
Aucun entraînement n'est lancé : tout se lit dans MLflow (métriques et artefact predictions.csv des exécutions).
Les alias @champion et @challenger ne changent QUE par ce script.

Usage : python -m src.train.promote --modele m4
        python -m src.train.promote --tous
        python -m src.train.promote --modele m4 --candidat 4   (présenter la version 4 comme challenger : démonstration)
"""
from __future__ import annotations

import argparse
import importlib
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from src.train.registre import executions

log = logging.getLogger("promote")
OUTILS_INSCRITS = ["reference", "flaml", "h2o", "ebm"]


@dataclass(frozen=True)
class Regles:
    """Ce qui change d'un modèle à l'autre (le reste du circuit est commun)."""
    registre: str                    # nom du modèle dans le registre = nom de l'expérience MLflow
    module: str                      # script de registre qui porte la règle de sélection (cle_selection)
    regle_reference: str            # la référence simple inscrite (param « regle »)
    metrique: str                    # métrique principale (validation), pour les étiquettes et le journal
    groupe: str                      # colonne des 2 groupes Fairlearn dans predictions.csv
    cible: str
    prevu: str
    positif: str | None = None       # classification : classe dont on compare le rappel entre groupes
    echelle: str | None = None       # régression : colonne qui ramène l'erreur à une échelle commune
    proba: str | None = None         # calibration par probabilité (M1)
    observe: str | None = None       # calibration par fourchette (M2 à M4) : valeur observée, bornes
    bas: str | None = None
    haut: str | None = None


REGLES = {
    "m1": Regles("m1_saison", "src.train.registre", "cumul_normale", "rappel_seche_validation",
                 groupe="station", cible="classe", prevu="prevu", positif="seche", proba="p_seche"),
    "m2": Regles("m2_debit", "src.train.registre_m2", "persistance", "pr_auc_crue_validation",
                 groupe="station", cible="crue", prevu="prevu", positif="oui",
                 observe="debit_j1", bas="debit_q10", haut="debit_q90"),
    "m3": Regles("m3_rendement", "src.train.registre_m3", "moyenne", "mae_validation",
                 groupe="type_culture", cible="ecart_rendement_pct", prevu="prevu",
                 observe="ecart_rendement_pct", bas="ecart_bas", haut="ecart_haut"),
    "m4": Regles("m4_barrages", "src.train.registre_m4", "inchangee", "mae_validation",
                 groupe="groupe", cible="reserve_j7", prevu="reserve_prevue", echelle="capacite_mm3",
                 observe="reserve_j7", bas="reserve_bas", haut="reserve_haut"),
}


# ---------------------------------------------------------------------------------------------- contrôles
def _rappel(positif: str):
    def rappel(y, p):
        y, p = np.asarray(y) == positif, np.asarray(p) == positif
        return float(p[y].mean()) if y.any() else float("nan")
    return rappel


def equite(pred: pd.DataFrame, r: Regles, conf: dict) -> dict:
    """Écart entre les 2 groupes (Fairlearn MetricFrame) sur le jeu d'audit.
    Classification : écart de rappel (0 à 1) ; un groupe avec trop peu de cas positifs n'est pas mesurable.
    Régression : écart de MAE rapporté à la MAE globale (sans unité)."""
    from fairlearn.metrics import MetricFrame
    from sklearn.metrics import mean_absolute_error

    x = pred[pred.jeu == conf["jeu_audit"]]
    if r.positif is not None:
        mf = MetricFrame(metrics=_rappel(r.positif), y_true=x[r.cible], y_pred=x[r.prevu],
                         sensitive_features=x[r.groupe])
        effectifs = (x[r.cible] == r.positif).groupby(x[r.groupe]).sum()
        par_groupe = mf.by_group[effectifs >= conf["effectif_min_groupe"]].dropna()
        if len(par_groupe) < 2:
            return {"mesurable": False, "ok": True, "ecart": None, "par_groupe": mf.by_group.round(3).to_dict(),
                    "effectifs": {k: int(v) for k, v in effectifs.items()}}
        ecart = float(par_groupe.max() - par_groupe.min())
    else:
        y, p = x[r.cible], x[r.prevu]
        if r.echelle:
            y, p = y / x[r.echelle], p / x[r.echelle]
        mf = MetricFrame(metrics=mean_absolute_error, y_true=y, y_pred=p, sensitive_features=x[r.groupe])
        ecart = float(mf.difference() / mf.overall)
        effectifs = x[r.groupe].value_counts()
    return {"mesurable": True, "ok": ecart <= conf["seuil_equite"], "ecart": round(ecart, 3),
            "par_groupe": mf.by_group.round(4).to_dict(), "effectifs": {k: int(v) for k, v in effectifs.items()}}


def calibration(pred: pd.DataFrame, r: Regles, conf: dict) -> dict:
    x = pred[pred.jeu == conf["jeu_audit"]]
    if r.proba:
        moyenne, frequence = float(x[r.proba].mean()), float((x[r.cible] == r.positif).mean())
        return {"type": "probabilite", "proba_moyenne": round(moyenne, 3), "frequence_observee": round(frequence, 3),
                "ok": abs(moyenne - frequence) <= conf["tolerance_probabilite"]}
    obs = x[r.observe]
    couverture = float(((obs >= x[r.bas]) & (obs <= x[r.haut])).mean())
    return {"type": "fourchette", "couverture": round(couverture, 3),
            "ok": abs(couverture - conf["couverture_cible"]) <= conf["tolerance_couverture"]}


def meilleur_que(chall: dict, champ: dict | None, cle_selection) -> bool:
    """Meilleur que le champion selon la règle de sélection du modèle ; à égalité, le champion reste."""
    if champ is None:
        return True
    if chall["run_id"] == champ["run_id"]:
        return False
    ordre = cle_selection(pd.DataFrame([champ, chall]))      # tri stable : à égalité le champion reste devant
    return ordre.iloc[0]["run_id"] == chall["run_id"]


def raisons_echec(controles: dict, conf: dict, est_champion: bool = False) -> list[str]:
    raisons = []
    if not controles["meilleur"] and not est_champion:     # le champion ne se compare pas à lui-même
        raisons.append("pas meilleur que @champion")
    e = controles["equite"]
    if e["mesurable"] and not e["ok"]:
        raisons.append(f"écart entre groupes {e['ecart']:.2f} > {conf['seuil_equite']}")
    c = controles["calibration"]
    if not c["ok"]:
        raisons.append(f"couverture {c['couverture']:.2f} hors {conf['couverture_cible']} ± "
                       f"{conf['tolerance_couverture']}" if c["type"] == "fourchette" else
                       f"probabilité moyenne {c['proba_moyenne']:.2f} contre {c['frequence_observee']:.2f} observé")
    return raisons


# ---------------------------------------------------------------------------------------------- registre
def run_en_ligne(client, run_id: str) -> dict:
    run = client.get_run(run_id)
    return {"run_id": run_id, "execution": run.info.run_name, **run.data.metrics,
            **{f"tag_{k}": v for k, v in run.data.tags.items()}, **{f"param_{k}": v for k, v in run.data.params.items()}}


def inscrire(client, r: Regles, ligne: dict, cycle: int) -> str:
    """Version du registre pour cette exécution (créée une seule fois)."""
    import mlflow

    try:
        client.get_registered_model(r.registre)
    except Exception:  # noqa: BLE001
        client.create_registered_model(r.registre, description=f"Fellah360 · {r.registre} (une version par outil "
                                                               "et par cycle, promue par src/train/promote.py)")
    for v in client.search_model_versions(f"name = '{r.registre}'"):
        if v.run_id == ligne["run_id"]:
            return v.version
    mv = mlflow.register_model(f"runs:/{ligne['run_id']}/modele", r.registre)
    for k, val in {"outil": ligne["tag_outil"], "execution": ligne["execution"], "cycle": str(cycle),
                   "donnees_dvc": ligne.get("tag_donnees_dvc", ""), r.metrique: f"{ligne[r.metrique]:.3f}"}.items():
        client.set_model_version_tag(r.registre, mv.version, k, val)
    return mv.version


def predictions(run_id: str) -> pd.DataFrame:
    import mlflow

    return pd.read_csv(mlflow.artifacts.download_artifacts(run_id=run_id, artifact_path="predictions.csv"))


def alerter(message: str, details: dict) -> None:
    """Journal + Node-RED (événement « promotion_refusee » → e-mail et notification de l'équipe MLOps).
    Même envoi que les flows (NODERED_URL, par défaut http://localhost:1880/evenement) : sans NODERED_URL dans
    .env, le refus n'était pas signalé (recette de la phase 10)."""
    from src.flows.commun import envoyer

    log.warning("ALERTE promotion : %s", message)
    envoyer("promotion_refusee", "alerte", "Promotion refusée", message, "promote", **details)


def promouvoir(modele: str, candidat: str | None = None) -> dict:
    from mlflow import MlflowClient

    params = yaml.safe_load(Path("params.yaml").read_text())
    conf, r = params["promotion"], REGLES[modele]
    cycle = params[modele]["entrainement"]["cycle"]
    cle_selection = importlib.import_module(r.module).cle_selection
    client = MlflowClient()

    # 1. le meilleur de chaque outil devient une version (option B)
    df = executions(client, r.registre, cycle)
    if df.empty:
        raise SystemExit(f"Aucune exécution complète de {modele} au cycle {cycle} : lancer d'abord l'entraînement")
    inscrits = df[df.tag_outil.isin(OUTILS_INSCRITS) & (df.get("tag_modele_journalise") == "oui")]
    inscrits = inscrits[(inscrits.tag_outil != "reference") | (inscrits.param_regle == r.regle_reference)]
    meilleurs = cle_selection(inscrits).groupby("tag_outil", sort=False).head(1)
    versions = {}
    for _, ligne in meilleurs.iterrows():
        versions[inscrire(client, r, ligne.to_dict(), cycle)] = ligne.to_dict()

    # 2. @challenger = la meilleure version du cycle (ou la version imposée par --candidat)
    if candidat is not None:
        mv = client.get_model_version(r.registre, str(candidat))
        versions.setdefault(mv.version, run_en_ligne(client, mv.run_id))
        challenger = mv.version
    else:
        challenger = next(iter(versions))           # meilleurs est déjà trié par la règle de sélection
    try:
        champ_mv = client.get_model_version_by_alias(r.registre, "champion")
        champion, champ_ligne = champ_mv.version, run_en_ligne(client, champ_mv.run_id)
    except Exception:  # noqa: BLE001
        champion, champ_ligne = None, None

    # 3. porte de qualité sur chaque version du cycle
    maintenant = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    audits = {}
    for version, ligne in versions.items():
        pred = predictions(ligne["run_id"])
        controles = {"meilleur": meilleur_que(ligne, champ_ligne, cle_selection),
                     "equite": equite(pred, r, conf), "calibration": calibration(pred, r, conf)}
        raisons = raisons_echec(controles, conf, est_champion=version == champion)
        statut = "ok" if not raisons else "échec : " + " ; ".join(raisons)
        e, c = controles["equite"], controles["calibration"]
        etiquettes = {"porte_qualite": statut, "porte_date": maintenant, "cycle": str(cycle),
                      "outil": ligne["tag_outil"], "donnees_dvc": ligne.get("tag_donnees_dvc", ""),
                      "porte_equite_ecart": "non mesurable" if e["ecart"] is None else f"{e['ecart']:.3f}",
                      "porte_calibration": (f"couverture {c['couverture']:.2f}" if c["type"] == "fourchette" else
                                            f"p moyenne {c['proba_moyenne']:.2f} / observé {c['frequence_observee']:.2f}")}
        for k, val in etiquettes.items():
            client.set_model_version_tag(r.registre, version, k, val)
        audits[version] = {"execution": ligne["execution"], "outil": ligne["tag_outil"], "statut": statut,
                           r.metrique: round(float(ligne[r.metrique]), 4), **controles}
        log.info("%s v%-3s %-24s %s", r.registre, version, ligne["execution"], statut)

    # 4. décision
    client.set_registered_model_alias(r.registre, "challenger", challenger)
    statut = audits[challenger]["statut"]
    if challenger == champion:
        decision = f"@challenger v{challenger} est déjà @champion : rien à promouvoir"
        if statut != "ok":
            alerter(f"{r.registre} : le @champion v{champion} ne passe pas la porte ({statut})", audits[challenger])
    elif statut == "ok":
        client.set_registered_model_alias(r.registre, "champion", challenger)
        client.set_model_version_tag(r.registre, challenger, "promu_le", maintenant)
        decision = f"@champion bascule de v{champion} à v{challenger}"
    else:
        decision = f"v{challenger} refusée, @champion reste v{champion}"
        alerter(f"{r.registre} : challenger v{challenger} refusé ({statut})", audits[challenger])
    log.info("%s : %s", r.registre, decision)

    resume = {"modele": r.registre, "cycle": cycle, "date": maintenant, "regles": conf,
              "champion_avant": champion, "challenger": challenger, "decision": decision,
              "champion_apres": client.get_model_version_by_alias(r.registre, "champion").version,
              "versions": audits}
    out = Path("reports/metrics")
    out.mkdir(parents=True, exist_ok=True)
    (out / f"promotion_{modele}.json").write_text(json.dumps(resume, indent=2, ensure_ascii=False, default=str))
    return resume


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("mlflow").setLevel(logging.WARNING)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--modele", choices=list(REGLES))
    ap.add_argument("--tous", action="store_true", help="M1 à M4")
    ap.add_argument("--candidat", help="numéro de version à présenter comme challenger (démonstration)")
    args = ap.parse_args()
    if not (args.modele or args.tous) or (args.tous and args.candidat):
        ap.error("--modele (avec ou sans --candidat) ou --tous")
    for m in (list(REGLES) if args.tous else [args.modele]):
        promouvoir(m, args.candidat)


if __name__ == "__main__":
    main()
