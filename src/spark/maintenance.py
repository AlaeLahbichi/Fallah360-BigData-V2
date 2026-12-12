"""Étape 13 : maintenance hebdomadaire des tables Delta (bronze/kafka, silver, gold).

  OPTIMIZE  regroupe les petits fichiers (le streaming en écrit un par micro-lot et par partition) ;
  VACUUM    supprime les fichiers qui ne servent plus à aucune version gardée (RETAIN 168 HOURS par défaut : on
            peut encore relire les 7 derniers jours de versions, « time travel »).

Une table en cours d'écriture par le streaming peut refuser OPTIMIZE (conflit Delta) : on réessaie, puis on passe
à la suivante ; le rapport le signale. Rien n'est effacé dans la base historique : VACUUM ne touche qu'aux fichiers
déjà retirés des versions récentes.

Attention : MLflow note la version Delta des tables gold lues à l'entraînement ; au-delà de 7 jours, cette version
n'est plus relisible (les fichiers ont été « vacuumés »). Les métriques et le modèle restent dans MLflow.

Usage : python -m src.spark.maintenance [--retenir-heures 168] [--sans-vacuum]
"""
from __future__ import annotations

import argparse
import json
import logging
import time

import yaml
from delta.tables import DeltaTable
from pyspark.sql import SparkSession

from src.spark.session import RACINE, chemin, session

log = logging.getLogger("maintenance")
RAPPORT = RACINE / "reports" / "maintenance" / "delta.json"
SILVER = ["lieux", "meteo", "debits", "barrages", "debits_flux", "barrages_flux", "agregats_debits_7j",
          "agregats_barrages_7j"]


def tables(params: dict) -> list[tuple[str, str]]:
    """(nom lisible, chemin) de chaque table Delta du lac."""
    sortie = [("bronze/kafka", chemin("bronze", "kafka"))]
    sortie += [(f"silver/{t}", chemin("silver", t)) for t in SILVER]
    sortie += [(f"gold/{t}", chemin("gold", t)) for t in params["gold"]["tables"].values()]
    return sortie


def _fichiers(spark: SparkSession, c: str) -> int:
    return int(spark.sql(f"DESCRIBE DETAIL delta.`{c}`").first()["numFiles"])


def entretenir(spark: SparkSession, nom: str, c: str, retenir_h: int, vacuum: bool, essais: int = 3) -> dict:
    if not DeltaTable.isDeltaTable(spark, c):
        return {"table": nom, "statut": "absente"}
    debut, avant = time.time(), _fichiers(spark, c)
    t = DeltaTable.forPath(spark, c)
    for essai in range(1, essais + 1):
        try:
            t.optimize().executeCompaction()
            break
        except Exception as e:  # noqa: BLE001 — conflit avec une écriture du streaming : on réessaie
            if essai == essais:
                return {"table": nom, "statut": "conflit", "erreur": str(e)[:200], "fichiers_avant": avant}
            log.warning("%s : OPTIMIZE en conflit (essai %d), nouvel essai dans 10 s", nom, essai)
            time.sleep(10)
    apres_optimize = _fichiers(spark, c)
    if vacuum:
        t.vacuum(retenir_h)
    return {"table": nom, "statut": "ok", "fichiers_avant": avant, "fichiers_apres": apres_optimize,
            "duree_s": round(time.time() - debut, 1)}


def maintenir(params: dict, retenir_h: int = 168, vacuum: bool = True) -> dict:
    spark = session("fellah360-maintenance")
    debut = time.time()
    resultats = []
    for nom, c in tables(params):
        r = entretenir(spark, nom, c, retenir_h, vacuum)
        log.info("%s", r)
        resultats.append(r)
    rapport = {"retenir_heures": retenir_h, "vacuum": vacuum, "duree_s": round(time.time() - debut, 1),
               "tables": resultats, "conflits": [r["table"] for r in resultats if r["statut"] == "conflit"]}
    RAPPORT.parent.mkdir(parents=True, exist_ok=True)
    RAPPORT.write_text(json.dumps(rapport, ensure_ascii=False, indent=2))
    return rapport


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--params", default="params.yaml")
    ap.add_argument("--retenir-heures", type=int, default=168)
    ap.add_argument("--sans-vacuum", action="store_true")
    a = ap.parse_args()
    r = maintenir(yaml.safe_load((RACINE / a.params).read_text()), a.retenir_heures, not a.sans_vacuum)
    print(json.dumps({k: v for k, v in r.items() if k != "tables"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
