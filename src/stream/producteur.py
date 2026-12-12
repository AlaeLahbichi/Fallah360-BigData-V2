"""Étape 4 : producteur Kafka. Rejoue les tables silver jour par jour, comme si les mesures arrivaient en direct.

  silver/debits    → topic « debits »    (un message par station hydrométrique et par jour)
  silver/barrages  → topic « barrages »  (un message par barrage et par jour)

Chaque message est un JSON ; sa clé est le lieu, donc tous les messages d'une station vont dans la même
partition et restent dans l'ordre. Le champ « id » (lieu|date) sert à Spark pour éliminer les doublons.

Usage :
  python -m src.stream.producteur                                  # réglages de params.yaml (flux.producteur)
  python -m src.stream.producteur --debut 2026-10-01 --fin 2026-10-31 --vitesse 5
  python -m src.stream.producteur --vitesse 0                      # le plus vite possible

Prérequis : make services (Kafka, MinIO) et make silver.
"""
from __future__ import annotations

import argparse
import json
import math
import time
from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd
import yaml

RACINE = Path(__file__).resolve().parents[2]
COLONNES = {
    "debits": ["lieu", "date", "debit_m3s", "crue", "qualite", "source"],
    "barrages": ["lieu", "date", "reserve_mm3", "taux_remplissage_pct", "source"],
}


def valeur_json(v):
    """Rend une valeur pandas / numpy sérialisable en JSON (NaN → null, date → AAAA-MM-JJ)."""
    if v is None:
        return None
    if isinstance(v, (datetime, pd.Timestamp)):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, date):
        return v.isoformat()
    if hasattr(v, "item"):                      # scalaires numpy
        v = v.item()
    if isinstance(v, float) and math.isnan(v):
        return None
    return v


def message(type_: str, ligne: dict, envoye_le: str) -> tuple[str, str]:
    """(clé, valeur JSON) d'un message Kafka pour une ligne silver."""
    corps = {c: valeur_json(ligne.get(c)) for c in COLONNES[type_]}
    corps = {"id": f"{corps['lieu']}|{corps['date']}", "type": type_, **corps, "envoye_le": envoye_le}
    return corps["lieu"], json.dumps(corps, ensure_ascii=False)


def par_jour(tables: dict[str, pd.DataFrame]):
    """Parcourt les jours dans l'ordre : (jour, [(type, ligne), ...]) avec toutes les mesures du jour."""
    lignes = [(t, r) for t, df in tables.items() for r in df.to_dict("records")]
    lignes.sort(key=lambda tr: (valeur_json(tr[1]["date"]), tr[0], tr[1]["lieu"]))
    courant, lot = None, []
    for t, r in lignes:
        jour = valeur_json(r["date"])
        if jour != courant and lot:
            yield courant, lot
            lot = []
        courant = jour
        lot.append((t, r))
    if lot:
        yield courant, lot


def lire_silver(debut: str, fin: str) -> dict[str, pd.DataFrame]:
    """Lit silver/debits et silver/barrages (Delta, MinIO) entre deux dates incluses."""
    from pyspark.sql import functions as F

    from src.spark.session import chemin, session

    spark = session("fellah360-producteur")
    tables = {}
    for t, colonnes in COLONNES.items():
        df = (spark.read.format("delta").load(chemin("silver", t))
              .where(F.col("date").between(F.lit(debut).cast("date"), F.lit(fin).cast("date")))
              .select(*colonnes))
        tables[t] = une_mesure_par_jour(df.toPandas())
    return tables


def une_mesure_par_jour(df: pd.DataFrame) -> pd.DataFrame:
    """Une seule mesure par lieu et par jour : la réelle quand silver a aussi la simulée (barrages, 2026)."""
    priorite = (df["source"] != "reel").astype(int)
    return (df.assign(_p=priorite).sort_values(["lieu", "date", "_p"])
            .drop_duplicates(["lieu", "date"]).drop(columns="_p").reset_index(drop=True))


def producteur_kafka():
    from confluent_kafka import Producer

    from src.spark.session import charger_env, kafka_bootstrap

    charger_env()
    return Producer({"bootstrap.servers": kafka_bootstrap(), "acks": "all", "enable.idempotence": True,
                     "linger.ms": 20})


def rejouer(tables: dict[str, pd.DataFrame], topics: dict[str, str], vitesse: float, producteur) -> dict:
    """Envoie les jours un par un ; attend 1/vitesse seconde entre deux jours (vitesse 0 : sans attente)."""
    erreurs: list[str] = []

    def accuse(err, _msg):
        if err is not None:
            erreurs.append(str(err))

    compte = {t: 0 for t in tables}
    nb_jours = 0
    pause = 1.0 / vitesse if vitesse > 0 else 0.0
    for jour, lot in par_jour(tables):
        depart = time.monotonic()
        envoye_le = datetime.now(UTC).isoformat(timespec="seconds")
        for t, ligne in lot:
            cle, valeur = message(t, ligne, envoye_le)
            producteur.produce(topics[t], key=cle.encode(), value=valeur.encode(), on_delivery=accuse)
            compte[t] += 1
        producteur.poll(0)
        nb_jours += 1
        if nb_jours % 30 == 0 or pause >= 1:
            print(f"  {jour} · {sum(compte.values())} messages envoyés")
        if pause:
            time.sleep(max(0.0, pause - (time.monotonic() - depart)))
    restants = producteur.flush(30)
    if erreurs or restants:
        raise RuntimeError(f"{len(erreurs)} message(s) refusé(s), {restants} non confirmé(s) : {erreurs[:3]}")
    return {"jours": nb_jours, **compte}


def main() -> None:
    conf = yaml.safe_load((RACINE / "params.yaml").read_text(encoding="utf-8"))["flux"]["producteur"]
    p = argparse.ArgumentParser(description="Rejoue silver jour par jour dans Kafka (topics debits, barrages).")
    p.add_argument("--debut", default=conf["debut"], help="premier jour (AAAA-MM-JJ)")
    p.add_argument("--fin", default=conf["fin"], help="dernier jour (AAAA-MM-JJ)")
    p.add_argument("--vitesse", type=float, default=conf["vitesse_jours_par_s"],
                   help="jours simulés par seconde (0 = le plus vite possible)")
    a = p.parse_args()

    tables = lire_silver(a.debut, a.fin)
    print(f"Rejeu {a.debut} → {a.fin} · {len(tables['debits'])} débits, {len(tables['barrages'])} réserves · "
          f"{a.vitesse:g} jour(s)/s")
    bilan = rejouer(tables, conf["topics"], a.vitesse, producteur_kafka())
    print(f"Terminé : {bilan['jours']} jours, {bilan['debits']} messages « debits », "
          f"{bilan['barrages']} messages « barrages ».")


if __name__ == "__main__":
    main()
