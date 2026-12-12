"""Étape 13 : flows Prefect du lac et des modèles.

gold_flow            (chaque jour à 06:40) : silver → gold en Spark SQL (src/spark/gold.py).
reentrainement_flow  (chaque dimanche à 03:00) : gold, puis entraînement MLlib (src/spark/entrainement.py). Un
                     modèle n'est promu @champion que s'il passe sa porte de qualité ET bat le champion en place
                     (même test). Événements Node-RED : « promotion » (modèle promu), « promotion_refusee » (porte
                     non passée ou pas meilleur), « reentrainement » (bilan). L'API et le streaming prennent le
                     nouveau champion d'eux-mêmes (vérification de l'alias toutes les 5 minutes, src/spark/prevision.py).
maintenance_flow     (chaque dimanche à 02:00) : OPTIMIZE + VACUUM des tables Delta (src/spark/maintenance.py).
"""
from __future__ import annotations

import json

from prefect import flow, get_run_logger, task

from src.flows.commun import PY, RACINE, envoyer, lancer, sur_echec

METRIQUES = RACINE / "reports" / "mllib" / "metriques.json"
MAINTENANCE = RACINE / "reports" / "maintenance" / "delta.json"
ENV_ENTRAINEMENT = {"SPARK_DRIVER_MEMORY": "8g", "SPARK_PARTITIONS": "12", "MLFLOW_DISABLE_AGENT_HINT": "1"}
# métrique affichée dans l'événement, par modèle (la même que celle comparée au champion)
SCORE = {"m2_debit": ("test", "rmse", "RMSE (m³/s)"), "m2_crue": ("test", "auc_pr", "AUC-PR"),
         "m4_barrages": ("reel", "mae", "MAE réelle (Mm³)")}


@task(name="gold (Spark SQL)")
def construire_gold() -> None:
    lancer([PY, "-m", "src.spark.gold"], lignes=5)


@flow(name="gold_flow", log_prints=True, on_failure=[sur_echec])
def gold_flow() -> dict:
    construire_gold()
    return json.loads((RACINE / "reports" / "gold" / "resume.json").read_text()).get("tables", {})


@task(name="entraîner (MLlib + MLflow)", timeout_seconds=3600)
def entrainer(modeles: list[str]) -> dict:
    lancer([PY, "-m", "src.spark.entrainement", "--modeles", *modeles], lignes=15, env=ENV_ENTRAINEMENT)
    return json.loads(METRIQUES.read_text())


def evenements(resultats: dict, modeles: list[str]) -> list[dict]:
    """Un événement par modèle réentraîné : promotion ou promotion refusée (avec la raison)."""
    cles = [c for c in SCORE if c.split("_")[0] in modeles]
    sortie = []
    for cle in cles:
        r = resultats.get(cle)
        if not r:
            continue
        jeu, metrique, libelle = SCORE[cle]
        valeur = r["metriques"][jeu][metrique]
        face = r.get("face_au_champion", {})
        ancien = face.get("valeur_champion")
        comparaison = f"{libelle} {valeur}" + (f" contre {ancien} pour le champion v{face.get('champion')}"
                                               if ancien is not None else "")
        details = {"modele": cle, "version": r["version"], "algorithme": r.get("algorithme"), metrique: valeur,
                   "champion_precedent": face.get("champion"), "valeur_champion": ancien}
        if r["promu"]:
            sortie.append({"type": "promotion", "niveau": "info", "titre": f"{cle} v{r['version']} promu",
                           "message": f"Nouveau champion : {comparaison}.", **details})
        else:
            raison = ("porte de qualité non passée (pas meilleur que la persistance)"
                      if not r.get("porte_qualite", True) else "pas meilleur que le champion en place")
            sortie.append({"type": "promotion_refusee", "niveau": "attention",
                           "titre": f"{cle} v{r['version']} non promu",
                           "message": f"{raison} : {comparaison}. Le champion reste servi.", **details})
    return sortie


@flow(name="reentrainement_flow", log_prints=True, on_failure=[sur_echec])
def reentrainement_flow(modeles: list[str] | None = None, recalculer_gold: bool = True) -> dict:
    modeles = modeles or ["m2", "m4"]
    if recalculer_gold:
        construire_gold()
    resultats = entrainer(modeles)
    evs = evenements(resultats, modeles)
    promus = [e["modele"] for e in evs if e["type"] == "promotion"]
    for e in evs:
        d = dict(e)
        envoyer(d.pop("type"), d.pop("niveau"), d.pop("titre"), d.pop("message"), "reentrainement_flow", **d)
    envoyer("reentrainement", "info", "Réentraînement terminé",
            f"{len(evs)} modèle(s) réentraîné(s) en {resultats.get('duree_totale_s')} s ; "
            f"promu(s) : {', '.join(promus) or 'aucun'}.", "reentrainement_flow", modeles=", ".join(modeles))
    get_run_logger().info("événements : %s", evs)
    return {"evenements": evs, "promus": promus}


@flow(name="maintenance_flow", log_prints=True, on_failure=[sur_echec])
def maintenance_flow(retenir_heures: int = 168, vacuum: bool = True) -> dict:
    cmd = [PY, "-m", "src.spark.maintenance", "--retenir-heures", str(retenir_heures)]
    lancer(cmd + ([] if vacuum else ["--sans-vacuum"]), lignes=5)
    rapport = json.loads(MAINTENANCE.read_text())
    if rapport["conflits"]:
        envoyer("echec_flow", "attention", "Maintenance Delta incomplète",
                f"OPTIMIZE refusé (écriture concurrente) sur : {', '.join(rapport['conflits'])}. "
                "Nouvel essai dimanche prochain.", "maintenance_flow", conflits=rapport["conflits"])
    return {k: v for k, v in rapport.items() if k != "tables"}
