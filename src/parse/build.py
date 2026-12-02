"""Transforme toutes les grilles brutes en tables longues (une ligne par station et par jour).

Sorties :
  data/interim/pluie.parquet   station, date, pluie_mm, qualite, saison, fichier
  data/interim/debit.parquet   station, date, debit_m3s, qualite, saison, fichier
  data/interim/controle_totaux.csv  écart entre nos totaux mensuels et ceux écrits dans les fichiers

Usage : python -m src.parse.build [--params params.yaml]
"""
from __future__ import annotations

import argparse
import logging
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from src.parse.grilles import GrilleIllisible, est_synthese, lire_grille

log = logging.getLogger("parse")


def construire(params: dict) -> dict[str, int]:
    racine = Path(params["datagov"]["dossier"])
    sortie = Path(params["parse"]["dossier_sortie"])
    sortie.mkdir(parents=True, exist_ok=True)
    controles, stats = [], {}

    for variable, conf in params["parse"]["series"].items():
        morceaux = []
        for station, jeu in conf["stations"].items():
            for f in sorted((racine / jeu).glob("*.xlsx")):
                if est_synthese(f):
                    continue
                try:
                    g = lire_grille(f)
                except GrilleIllisible as e:
                    log.warning("ignoré %s : %s", f.name, e)
                    continue
                df = g.jours.assign(station=station, saison=g.saison, fichier=f.name)
                morceaux.append(df)
                # Contrôle : somme (pluie) ou moyenne (débit) mensuelle vs valeur écrite dans le fichier
                agg = "sum" if conf["agregat_mensuel"] == "somme" else "mean"
                calc = df.groupby(df.date.dt.month).valeur.agg(agg)
                for mois, ref in g.totaux.items():
                    if mois in calc.index and np.isfinite(calc[mois]):
                        controles.append({"variable": variable, "station": station, "saison": g.saison, "mois": mois,
                                          "calcule": round(float(calc[mois]), 3), "fichier": float(ref),
                                          "ecart": round(abs(float(calc[mois]) - float(ref)), 3)})
        tout = pd.concat(morceaux, ignore_index=True).rename(columns={"valeur": conf["colonne"]})
        avant = len(tout)
        # Doublons (même station, même date dans deux fichiers) : on garde la mesure, sinon la première
        tout["_rang"] = tout.qualite.map({"mesure": 0, "trace": 1, "manquante": 2})
        tout = (tout.sort_values(["station", "date", "_rang"]).drop_duplicates(["station", "date"])
                .drop(columns="_rang").reset_index(drop=True))
        if avant != len(tout):
            log.warning("%s : %d doublons supprimés", variable, avant - len(tout))
        tout = tout[["station", "date", conf["colonne"], "qualite", "saison", "fichier"]]
        tout.to_parquet(sortie / f"{variable}.parquet", index=False)
        stats[variable] = len(tout)
        log.info("%s : %d lignes, %s", variable, len(tout),
                 tout.groupby("station").date.agg(["min", "max"]).astype(str).to_dict("index"))

    pd.DataFrame(controles).to_csv(sortie / "controle_totaux.csv", index=False)
    return stats


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--params", default="params.yaml")
    params = yaml.safe_load(Path(ap.parse_args().params).read_text())
    construire(params)


if __name__ == "__main__":
    main()
