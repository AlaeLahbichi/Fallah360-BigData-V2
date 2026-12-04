"""Phase 8 · Automatisation : inscrit tous les flows dans Prefect, avec leurs horaires, et les exécute.

    make flows      (Prefect dans Kubernetes : http://localhost:4200 ; le processus reste ouvert)

Horaires (fuseau Africa/Casablanca)        Déploiement                    Ce qui se passe
  chaque jour 06:00                        ingest_flow/quotidien          data.gov.ma → DVC → (si nouveau) prévisions
  chaque dimanche 05:00                    ingest_flow/hebdomadaire       + NASA POWER (stations et barrages)
  dès qu'un fichier arrive (≤ 20 s)        ingest_flow/depot              data/depot/<jeu>/ → DVC → prévisions
  chaque jour 06:30                        simulate_flow/quotidien        Monte-Carlo (Jobs Kubernetes)
  chaque jour 07:00                        predict_flow/quotidien         prévisions + alertes Node-RED
  chaque jour 07:30                        monitor_flow/quotidien         PSI → (si dérive) train_flow
  déclenché par monitor_flow               train_flow/cycle-complet       réentraînement → porte de qualité
  à la demande (bouton « Run »)            train_flow/promotion-seule     porte de qualité sans entraînement
  déclenché par train_flow / à la demande  deploy_flow/nouvelle-image     image de l'API → rolling update
Les flows tournent sur ce Mac (données DVC, environnement Python, H2O) ; Prefect (serveur et interface) et
l'API tournent dans Kubernetes. Un flow en échec envoie l'événement « echec_flow » à Node-RED.
"""
from __future__ import annotations

import logging
import threading
import time

from prefect import serve
from prefect.schedules import Cron

from src.flows.deployer import nouvelle_image
from src.flows.ingest_flow import DEPOT, fichiers_deposes, ingest_flow
from src.flows.monitor_flow import monitor_flow
from src.flows.predict_flow import predict_flow
from src.flows.simulate_flow import simulate_flow
from src.flows.train_flow import train_flow

FUSEAU = "Africa/Casablanca"
SCRUTATION_S = 20
TAGS = ["fellah360", "phase8"]
log = logging.getLogger("servir")


def deploiements() -> list:
    def cron(expr: str) -> list:
        return [Cron(expr, timezone=FUSEAU)]

    return [
        ingest_flow.to_deployment("quotidien", schedules=cron("0 6 * * *"), tags=TAGS,
                                  description="data.gov.ma (ressources modifiées) → dvc add → dvc repro → "
                                              "prévisions si quelque chose a changé."),
        ingest_flow.to_deployment("hebdomadaire", schedules=cron("0 5 * * 0"), tags=TAGS,
                                  parameters={"complet": True},
                                  description="Comme « quotidien », plus NASA POWER (stations et barrages)."),
        ingest_flow.to_deployment("depot", tags=TAGS, parameters={"telecharger_sources": False},
                                  description="Lancé par la surveillance de data/depot/ : un fichier posé à la "
                                              "main → DVC → prévisions → alertes."),
        simulate_flow.to_deployment("quotidien", schedules=cron("30 6 * * *"), tags=TAGS,
                                    description="Monte-Carlo de la fin de la saison 2026-2027 (M0), en Jobs "
                                                "Kubernetes indexés, limites mémoire et CPU."),
        predict_flow.to_deployment("quotidien", schedules=cron("0 7 * * *"), tags=TAGS,
                                   description="Prévisions du jour (API) ; alertes nouvelles → Node-RED."),
        monitor_flow.to_deployment("quotidien", schedules=cron("30 7 * * *"), tags=TAGS,
                                   description="PSI par variable ; > 0,2 → train_flow/cycle-complet pour ce modèle."),
        train_flow.to_deployment("cycle-complet", tags=TAGS,
                                 description="Réentraînement (déclenché par monitor_flow) → registre → porte de "
                                             "qualité → déploiement s'il y a un nouveau @champion."),
        train_flow.to_deployment("promotion-seule", tags=TAGS, parameters={"entrainer_modeles": False},
                                 description="Porte de qualité sur les exécutions déjà dans MLflow."),
        nouvelle_image.to_deployment("nouvelle-image", tags=TAGS,
                                     description="Nouvelle image de l'API (champions actuels) → rolling update."),
    ]


def surveiller_depot(arret: threading.Event) -> None:
    """Toutes les 20 s : un fichier nouveau et stable (taille inchangée) dans data/depot/ → ingest_flow/depot."""
    from prefect.deployments import run_deployment

    vus: dict[str, tuple[int, float]] = {}
    declenches: set[str] = set()
    while not arret.wait(SCRUTATION_S):
        try:
            actuels = {str(p): (p.stat().st_size, p.stat().st_mtime) for p in fichiers_deposes(DEPOT)}
            declenches &= set(actuels)                       # fichiers traités (déplacés) : on les oublie
            stables = [p for p, e in actuels.items() if vus.get(p) == e and p not in declenches]
            vus = actuels
            if stables:
                run = run_deployment("ingest_flow/depot", timeout=0, tags=["depot"])
                declenches |= set(stables)
                log.info("dépôt : %d fichier(s) → %s", len(stables), run.name)
        except Exception as e:  # noqa: BLE001  (la surveillance ne doit jamais s'arrêter)
            log.warning("surveillance du dépôt : %s", e)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    DEPOT.mkdir(parents=True, exist_ok=True)
    arret = threading.Event()
    threading.Thread(target=surveiller_depot, args=(arret,), daemon=True, name="depot").start()
    log.info("surveillance de %s toutes les %d s", DEPOT, SCRUTATION_S)
    try:
        serve(*deploiements())
    finally:
        arret.set()
        time.sleep(0.1)


if __name__ == "__main__":
    main()
