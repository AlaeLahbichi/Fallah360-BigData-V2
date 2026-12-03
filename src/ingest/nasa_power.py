"""Ingestion de la météo journalière NASA POWER pour chaque station (API publique, sans clé).

Sortie : data/raw/nasa_power/<station>.csv  (date + un paramètre par colonne, -999 → vide)
Usage  : python -m src.ingest.nasa_power [--params params.yaml] [--section nasa_power_tensift]
         (--section : un autre bloc de params.yaml de même forme, ex. les barrages du Tensift pour M4)
"""
from __future__ import annotations

import argparse
import logging
from pathlib import Path

import pandas as pd
import yaml

from src.ingest.datagov import session_http

log = logging.getLogger("ingest.nasa_power")
VALEUR_MANQUANTE = -999


def telecharger_station(s, api: str, lat: float, lon: float, debut: str, fin: str, parametres: list[str]) -> pd.DataFrame:
    r = s.get(api, timeout=180, params={
        "community": "AG", "parameters": ",".join(parametres), "latitude": lat, "longitude": lon,
        "start": debut, "end": fin, "format": "JSON", "time-standard": "UTC",
    })
    r.raise_for_status()
    donnees = r.json()["properties"]["parameter"]
    df = pd.DataFrame(donnees)
    df.index = pd.to_datetime(df.index, format="%Y%m%d")
    df = df.mask(df <= VALEUR_MANQUANTE).rename_axis("date").reset_index()
    return df[["date", *parametres]]


def ingerer(params: dict, section: str = "nasa_power") -> None:
    conf = params[section]
    dossier = Path(conf["dossier"])
    dossier.mkdir(parents=True, exist_ok=True)
    s = session_http()
    for station, c in conf["stations"].items():
        df = telecharger_station(s, params["sources"]["nasa_power_api"], c["lat"], c["lon"],
                                 conf["debut"], conf["fin"], conf["parametres"])
        df.to_csv(dossier / f"{station}.csv", index=False, float_format="%.3f")
        log.info("%s : %d jours (%s → %s), %d valeurs manquantes", station, len(df),
                 df.date.min().date(), df.date.max().date(), int(df.isna().sum().sum()))


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--params", default="params.yaml")
    ap.add_argument("--section", default="nasa_power")
    args = ap.parse_args()
    ingerer(yaml.safe_load(Path(args.params).read_text()), args.section)


if __name__ == "__main__":
    main()
