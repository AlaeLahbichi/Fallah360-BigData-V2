"""Étape 13 : flows Prefect du flux temps réel.

producteur_flow   (chaque jour à 06:20) : rejoue dans Kafka les derniers jours de silver (src/stream/producteur.py),
                  comme si les mesures du jour arrivaient.
surveillance_flow (toutes les 10 minutes) : le streaming suit-il Kafka ? On compare, sans Spark :
                  - les offsets de fin de chaque partition des topics debits / barrages (Kafka) ;
                  - les offsets déjà traités, lus dans le checkpoint de la requête bronze_kafka (MinIO) ;
                  retard = messages en attente ; âge = temps depuis le dernier micro-lot validé (commits/).
                  Statut : a_jour (rien en attente), en_retard (en attente, mais un micro-lot récent), arrete (en
                  attente et aucun micro-lot depuis seuil_minutes). Au passage à « arrete » : événement flux_arrete
                  (alerte) vers Node-RED, et avec rattraper=True, rattrapage par `streaming --une-fois` ; au retour
                  à « a_jour » : événement d'information « flux rétabli ». Le statut précédent est gardé dans
                  reports/surveillance_flux.json (une alerte par incident, pas une toutes les 10 minutes).

Variables : KAFKA_BOOTSTRAP (localhost:9094 ; cluster kind : localhost:19094), FLUX_CHECKPOINTS (préfixe des
checkpoints, ex. « k8s »), S3_ENDPOINT et identifiants MinIO (.env).
"""
from __future__ import annotations

import json
import os
from datetime import UTC, date, datetime, timedelta

import yaml
from prefect import flow, get_run_logger, task

from src.flows.commun import PY, RACINE, envoyer, lancer, sur_echec

ETAT = RACINE / "reports" / "surveillance_flux.json"
CONF = yaml.safe_load((RACINE / "params.yaml").read_text(encoding="utf-8"))["flux"]


# --- producteur ------------------------------------------------------------------------------------------------------
def periode(derniers_jours: int | None, debut: str | None, fin: str | None) -> tuple[str, str]:
    """Période à rejouer : explicite, sinon les derniers_jours jusqu'à la fin configurée (params.yaml)."""
    fin = fin or CONF["producteur"]["fin"]
    if debut:
        return debut, fin
    n = max(1, derniers_jours or 1)
    return (date.fromisoformat(fin) - timedelta(days=n - 1)).isoformat(), fin


@flow(name="producteur_flow", log_prints=True, on_failure=[sur_echec])
def producteur_flow(derniers_jours: int = 1, debut: str | None = None, fin: str | None = None,
                    vitesse: float = 0) -> dict:
    d, f = periode(derniers_jours, debut, fin)
    sortie = lancer([PY, "-m", "src.stream.producteur", "--debut", d, "--fin", f, "--vitesse", str(vitesse)])
    return {"debut": d, "fin": f, "journal": sortie.strip().splitlines()[-1:]}


# --- surveillance ----------------------------------------------------------------------------------------------------
def statut(retard: int, age_s: float | None, seuil_s: float) -> str:
    if retard <= 0:
        return "a_jour"
    if age_s is not None and age_s < seuil_s:
        return "en_retard"
    return "arrete"


def retard(fin_kafka: dict[str, dict[int, int]], traites: dict[str, dict[str, int]]) -> int:
    """Messages en attente : somme, par partition, de (offset de fin Kafka − offset déjà traité)."""
    return sum(max(0, fin - int(traites.get(topic, {}).get(str(part), 0)))
               for topic, parts in fin_kafka.items() for part, fin in parts.items())


def offsets_kafka(topics: list[str]) -> dict[str, dict[int, int]]:
    from confluent_kafka import Consumer, TopicPartition

    c = Consumer({"bootstrap.servers": os.getenv("KAFKA_BOOTSTRAP", "localhost:9094"),
                  "group.id": "surveillance-fellah360", "enable.auto.commit": False})
    try:
        meta = c.list_topics(timeout=10)
        sortie = {}
        for t in topics:
            parts = meta.topics[t].partitions if t in meta.topics else {}
            sortie[t] = {p: c.get_watermark_offsets(TopicPartition(t, p), timeout=10)[1] for p in parts}
        return sortie
    finally:
        c.close()


def checkpoint(requete: str = "bronze_kafka") -> tuple[dict, float | None]:
    """(offsets traités par le dernier micro-lot, âge en secondes du dernier micro-lot validé)."""
    import boto3

    from src.spark.session import charger_env

    charger_env()
    s3 = boto3.client("s3", endpoint_url=os.getenv("S3_ENDPOINT", "http://localhost:9000"),
                      aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID") or os.getenv("MINIO_ROOT_USER"),
                      aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY") or os.getenv("MINIO_ROOT_PASSWORD"))
    prefixe = os.getenv("FLUX_CHECKPOINTS", "").strip("/")
    base = f"{prefixe}/{requete}" if prefixe else requete

    def dernier(dossier: str) -> dict | None:
        objets = []
        for page in s3.get_paginator("list_objects_v2").paginate(Bucket="checkpoints", Prefix=f"{base}/{dossier}/"):
            objets += [o for o in page.get("Contents", []) if o["Key"].rsplit("/", 1)[1].isdigit()]
        return max(objets, key=lambda o: int(o["Key"].rsplit("/", 1)[1])) if objets else None

    offsets, commit = dernier("offsets"), dernier("commits")
    traites = {}
    if offsets:
        corps = s3.get_object(Bucket="checkpoints", Key=offsets["Key"])["Body"].read().decode()
        traites = json.loads(corps.strip().splitlines()[-1])
    age = (datetime.now(UTC) - commit["LastModified"]).total_seconds() if commit else None
    return traites, age


@task(name="mesurer le retard du streaming", retries=2, retry_delay_seconds=20)
def mesurer() -> dict:
    topics = list(CONF["producteur"]["topics"].values())
    traites, age = checkpoint()
    r = retard(offsets_kafka(topics), traites)
    return {"retard_messages": r, "age_dernier_lot_s": None if age is None else round(age)}


@flow(name="surveillance_flow", log_prints=True, on_failure=[sur_echec])
def surveillance_flow(seuil_minutes: int = 15, rattraper: bool = False) -> dict:
    log = get_run_logger()
    m = mesurer()
    m["statut"] = statut(m["retard_messages"], m["age_dernier_lot_s"], seuil_minutes * 60)
    avant = json.loads(ETAT.read_text()).get("statut") if ETAT.exists() else None
    log.info("flux : %s (avant : %s)", m, avant)
    if m["statut"] == "arrete" and avant != "arrete":
        envoyer("flux_arrete", "alerte", "Streaming arrêté",
                f"{m['retard_messages']} messages Kafka attendent depuis plus de {seuil_minutes} min "
                f"(dernier micro-lot il y a {m['age_dernier_lot_s']} s).", "surveillance_flow", **m)
    if m["statut"] == "arrete" and rattraper:
        lancer([PY, "-m", "src.spark.streaming", "--une-fois"], lignes=10)
        m.update(mesurer())
        m["statut"] = statut(m["retard_messages"], m["age_dernier_lot_s"], seuil_minutes * 60)
        m["rattrapage"] = True
    if m["statut"] == "a_jour" and avant == "arrete":
        envoyer("flux_arrete", "info", "Streaming rétabli", "Plus aucun message en attente dans Kafka.",
                "surveillance_flow", **m)
    ETAT.parent.mkdir(parents=True, exist_ok=True)
    ETAT.write_text(json.dumps({**m, "verifie_le": datetime.now(UTC).isoformat(timespec="seconds")}, indent=2))
    return m


if __name__ == "__main__":
    print(surveillance_flow())
