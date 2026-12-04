"""Phase 5 · train_flow (Prefect) : données → entraînement → registre → promotion, pour M1 à M4.

Étapes (une tâche Prefect chacune, visibles dans l'interface http://localhost:4200) :
1. donnees     : dvc repro (ne recalcule que ce qui a changé : cache DVC) ;
2. entrainer   : les 16 exécutions du modèle (FLAML, H2O, EBM, références), suivies dans MLflow ;
                 M1 : aussi M0 ; Orange (workflow visuel) reste lancé à la main (make orange-mX) ;
3. comparer    : script de registre (comparaison des 16 exécutions, une version par outil) ;
4. promouvoir  : porte de qualité et alias @champion / @challenger (src/train/promote.py).
Les modèles passent l'un après l'autre (H2O AutoML demande beaucoup de mémoire).

Paramètres : modeles (m1 à m4), entrainer (False : on ne fait que comparer et promouvoir ce qui est déjà dans
MLflow), budget_max (plafond des budgets AutoML en secondes, pour un essai rapide).

Inscrire le flux dans l'interface Prefect SANS le lancer (il ne part que sur un clic « Run » ou un appel) :
    make prefect-serveur          (interface http://localhost:4200)
    make train-flow-servir        (inscrit les déploiements « cycle-complet » et « promotion-seule »)
Phase 8 : ces deux déploiements sont aussi servis par src/flows/servir.py (make flows), avec les flows
quotidiens ; « cycle-complet » est déclenché automatiquement par monitor_flow quand les données dérivent
(PSI > 0,2). Après la promotion : événement Node-RED et, s'il y a un nouveau @champion, déploiement sans
coupure de l'API dans Kubernetes (src/flows/deployer.py).
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from prefect import flow, get_run_logger, task

from src.flows.commun import envoyer, sur_echec

RACINE = Path(__file__).resolve().parents[2]
PY = sys.executable
ENTRAINEMENT = {"m1": [["-m", "src.train.train", "--toutes"], ["-m", "src.train.m0"]],
                "m2": [["-m", "src.train.m2", "--toutes"]],
                "m3": [["-m", "src.train.m3", "--toutes"]],
                "m4": [["-m", "src.train.m4", "--toutes"]]}
REGISTRE = {"m1": "src.train.registre", "m2": "src.train.registre_m2", "m3": "src.train.registre_m3",
            "m4": "src.train.registre_m4"}


def _lancer(commande: list[str]) -> None:
    log = get_run_logger()
    log.info("→ %s", " ".join(commande))
    env = {**os.environ, "PATH": f"{Path(PY).parent}{os.pathsep}{os.environ.get('PATH', '')}"}
    res = subprocess.run(commande, check=False, cwd=RACINE, env=env, capture_output=True, text=True)
    for ligne in (res.stdout + res.stderr).splitlines()[-40:]:
        log.info(ligne)
    if res.returncode != 0:
        raise RuntimeError(f"échec ({res.returncode}) : {' '.join(commande)}")


@task(name="donnees (dvc repro)")
def donnees() -> None:
    _lancer([str(Path(PY).parent / "dvc"), "repro"])


@task(name="entrainer")
def entrainer(modele: str, budget_max: float | None = None) -> None:
    for args in ENTRAINEMENT[modele]:
        plafond = ["--budget-max", str(budget_max)] if budget_max and "--toutes" in args else []
        _lancer([PY, *args, *plafond])


@task(name="comparer (registre)")
def comparer(modele: str) -> None:
    _lancer([PY, "-m", REGISTRE[modele]])


@task(name="promouvoir (porte de qualité)")
def promouvoir(modele: str) -> dict:
    from src.train.promote import promouvoir as promouvoir_modele

    os.chdir(RACINE)
    resume = promouvoir_modele(modele)
    get_run_logger().info("%s : %s", resume["modele"], resume["decision"])
    return {"cle": modele, "modele": resume["modele"], "decision": resume["decision"],
            "champion_avant": resume["champion_avant"], "champion": resume["champion_apres"]}


@task(name="apres la promotion (Node-RED, référence de dérive, déploiement)")
def apres_promotion(decisions: list[dict]) -> dict:
    """Phase 8 : un nouveau @champion → événement « promotion », nouvelle référence de dérive, nouvelle image de
    l'API déployée sans coupure (Kubernetes). Les refus sont déjà signalés par promote.py (« promotion_refusee »)."""
    import yaml

    from src.flows import deployer
    from src.monitor.derive import SORTIE, enregistrer_reference

    nouveaux = [d for d in decisions if str(d["champion"]) != str(d["champion_avant"])]
    params = yaml.safe_load((RACINE / "params.yaml").read_text())
    for d in nouveaux:
        envoyer("promotion", "info", f"Nouveau champion pour {d['modele']}",
                f"{d['modele']} : {d['decision']} (porte de qualité passée).", "train_flow",
                modele=d["modele"], avant=d["champion_avant"], apres=d["champion"])
        enregistrer_reference(d["cle"], params, sortie=RACINE / SORTIE)
    return deployer.nouvelle_image(f"nouveau @champion : {', '.join(d['modele'] for d in nouveaux)}") \
        if nouveaux else {"deploye": False}


@flow(name="train_flow", log_prints=True, on_failure=[sur_echec])
def train_flow(modeles: list[str] = ["m1", "m2", "m3", "m4"],  # noqa: B006 (paramètre Prefect, jamais modifié)
               entrainer_modeles: bool = True, budget_max: float | None = None) -> list[dict]:
    donnees()
    decisions = []
    for m in modeles:
        if entrainer_modeles:
            entrainer(m, budget_max)
        comparer(m)
        decisions.append(promouvoir(m))
    apres_promotion(decisions)
    return decisions


if __name__ == "__main__":
    # Inscrit les déploiements dans le serveur Prefect et attend les demandes : rien n'est lancé tout seul
    # (pas de planification). Un clic « Run » dans l'interface lance le flux sur cette machine.
    from prefect import serve

    serve(
        train_flow.to_deployment(
            name="cycle-complet", tags=["fellah360", "phase5"],
            description="Nouveau cycle : dvc repro → 16 exécutions par modèle → registre → porte de qualité "
                        "(plusieurs heures pour M1 à M4)."),
        train_flow.to_deployment(
            name="promotion-seule", tags=["fellah360", "phase5"], parameters={"entrainer_modeles": False},
            description="Sans entraînement : dvc repro (cache) → registre → porte de qualité sur les "
                        "exécutions déjà dans MLflow."),
    )
