"""Phase 8 · monitor_flow (Prefect, chaque jour à 07:30) : dérive des données → réentraînement automatique.

Pour chaque modèle (M1 à M4) : PSI par variable entre la référence et les lignes arrivées depuis
(src/monitor/derive.py).
  - stable (< 0,1)          : rien ;
  - à surveiller (0,1–0,2)  : événement « derive » (attention) ;
  - dérive (> 0,2)          : événement « derive » (alerte), puis train_flow est DÉCLENCHÉ (déploiement
                              « cycle-complet », ce modèle seulement) — une seule fois par version des données
                              (même coupure, même nombre de lignes nouvelles), pour ne pas réentraîner en boucle.
Le réentraînement passe ensuite par la porte de qualité : le nouveau modèle ne devient @champion que s'il est
meilleur ; train_flow prévient Node-RED (promotion / promotion_refusee) et déploie s'il y a un nouveau champion.

Démonstration (dérive simulée, PSI > 0,2) : make derive-demo MODELE=m2
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import yaml
from prefect import flow, get_run_logger, task

from src.flows.commun import RACINE, envoyer, sur_echec
from src.monitor.derive import SORTIE, surveiller

DEPLOIEMENT_ENTRAINEMENT = "train_flow/cycle-complet"


@task(name="psi")
def mesurer(modele: str, simuler: bool) -> dict:
    params = yaml.safe_load((RACINE / "params.yaml").read_text())
    return surveiller(modele, params, sortie=RACINE / SORTIE, simuler=simuler)


@task(name="declencher le réentraînement")
def declencher(modele: str, res: dict, simuler: bool) -> str | None:
    """Lance train_flow pour ce modèle (sans attendre la fin), une fois par version des données."""
    from prefect.deployments import run_deployment

    log = get_run_logger()
    etat_f = RACINE / SORTIE / "declenchements.json"
    etat = json.loads(etat_f.read_text()) if etat_f.exists() else {}
    version = {"coupure": res["reference_jusqu_au"], "lignes": res["lignes_nouvelles"], "simulation": simuler}
    prec = etat.get(modele, {})
    if not simuler and {k: prec.get(k) for k in version} == version:
        log.info("%s : réentraînement déjà déclenché pour ces données (%s)", modele, prec.get("le"))
        return None
    run = run_deployment(DEPLOIEMENT_ENTRAINEMENT, parameters={"modeles": [modele]}, timeout=0,
                         tags=["derive", modele] + (["simulation"] if simuler else []))
    etat[modele] = {**version, "le": datetime.now().isoformat(timespec="seconds"), "execution": run.name}
    etat_f.write_text(json.dumps(etat, indent=2, ensure_ascii=False))
    envoyer("reentrainement", "attention", f"Réentraînement de {modele.upper()} lancé",
            f"Dérive des données (PSI max {res['psi_max']:.2f}) : train_flow déclenché pour {modele.upper()} "
            f"(exécution {run.name}). Le nouveau modèle passera la porte de qualité avant d'être mis en service.",
            "monitor_flow", modele=modele, execution=run.name, simulation=simuler)
    return run.name


@flow(name="monitor_flow", log_prints=True, on_failure=[sur_echec])
def monitor_flow(modeles: list[str] = ["m1", "m2", "m3", "m4"],  # noqa: B006 (paramètre Prefect, jamais modifié)
                 simuler_derive: list[str] = [],  # noqa: B006
                 reentrainer: bool | None = None) -> dict:
    conf = yaml.safe_load((RACINE / "params.yaml").read_text())["surveillance"]
    auto = conf["reentrainement_auto"] if reentrainer is None else reentrainer
    bilan = {}
    for m in modeles:
        simuler = m in simuler_derive
        res = mesurer(m, simuler)
        bilan[m] = {"statut": res["statut"], "psi_max": res["psi_max"], "lignes_nouvelles": res["lignes_nouvelles"]}
        if res["statut"] in ("derive", "a_surveiller"):
            niveau = "alerte" if res["statut"] == "derive" else "attention"
            envoyer("derive", niveau,
                    f"Dérive des données de {m.upper()}" + (" (simulation)" if simuler else ""),
                    f"{res['message']}. Seuils : {conf['seuil_surveiller']} à surveiller, "
                    f"{conf['seuil_reentrainer']} réentraînement.", "monitor_flow",
                    modele=m, psi_max=res["psi_max"], variables=res["variables_en_derive"][:10], simulation=simuler)
        if res["statut"] == "derive":
            bilan[m]["reentrainement"] = declencher(m, res, simuler) if auto else "désactivé (reentrainement_auto)"
    get_run_logger().info("bilan : %s", bilan)
    Path(RACINE / SORTIE / "bilan.json").write_text(json.dumps(bilan, indent=2, ensure_ascii=False, default=str))
    return bilan


if __name__ == "__main__":
    monitor_flow(reentrainer=False)
