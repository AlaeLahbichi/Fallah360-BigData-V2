"""Étape 13 : le pipeline tourne seul. Sert les flows Prefect avec leurs plannings (heure du Maroc).

  ingest_flow          chaque jour 06:00     collecte data.gov.ma (+ NASA POWER le dimanche) → DVC → bronze → silver
  producteur_flow      chaque jour 06:20     rejoue le dernier jour dans Kafka
  gold_flow            chaque jour 06:40     silver → gold (Spark SQL)
  surveillance_flow    toutes les 10 min     le streaming suit-il Kafka ? (alerte flux_arrete)
  maintenance_flow     dimanche 02:00        OPTIMIZE + VACUUM des tables Delta
  reentrainement_flow  dimanche 03:00        gold → MLlib → promotion si meilleur que le champion

Les exécutions s'inscrivent dans le serveur Prefect (PREFECT_API_URL : http://127.0.0.1:4200/api, local avec
make prefect-serveur ou dans le cluster kind) ; ce processus les lance à l'heure dite. Tout échec devient un
événement « echec_flow » vers Node-RED (src/flows/commun.py).

Usage : make flows   (Ctrl+C pour arrêter ; les plannings restent visibles dans l'interface Prefect)
"""
from __future__ import annotations

from prefect import serve
from prefect.schedules import Cron

from src.flows.flux_flow import producteur_flow, surveillance_flow
from src.flows.ingest_flow import ingest_flow
from src.flows.modeles_flow import gold_flow, maintenance_flow, reentrainement_flow

FUSEAU = "Africa/Casablanca"


def deploiements() -> list:
    c = lambda expr: [Cron(expr, timezone=FUSEAU)]
    return [
        ingest_flow.to_deployment("quotidien", schedules=c("0 6 * * *"), tags=["collecte"]),
        ingest_flow.to_deployment("hebdomadaire-complet", schedules=c("0 5 * * 0"), parameters={"complet": True},
                                  tags=["collecte"]),
        producteur_flow.to_deployment("quotidien", schedules=c("20 6 * * *"), tags=["flux"]),
        gold_flow.to_deployment("quotidien", schedules=c("40 6 * * *"), tags=["lac"]),
        surveillance_flow.to_deployment("toutes-les-10-min", schedules=c("*/10 * * * *"), tags=["flux"]),
        maintenance_flow.to_deployment("hebdomadaire", schedules=c("0 2 * * 0"), tags=["lac"]),
        reentrainement_flow.to_deployment("hebdomadaire", schedules=c("0 3 * * 0"), tags=["modeles"]),
    ]


if __name__ == "__main__":
    serve(*deploiements())
