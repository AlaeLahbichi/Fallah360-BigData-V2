"""Facteurs de M2 (pluie → débit) : ce qu'on sait le soir du jour J pour prévoir le débit de J+1.

Une ligne = une station hydrométrique × un jour J. Cibles : debit_j1 (m³/s, débit moyen de J+1) et
crue (« oui » si debit_j1 ≥ seuil_crue_m3s, sinon « non »).
Règle anti-triche : tous les facteurs n'utilisent que les jours ≤ J (rien de J+1).

Facteurs :
  mois_saison                     mois depuis septembre (0 = septembre … 11 = août)
  debit_j, debit_j_1, debit_j_2   débit du jour, de la veille, de l'avant-veille
  montee_j                        debit_j − debit_j_1 (l'oued monte-t-il ?)
  debit_max_7j, debit_moy_30j     plus fort débit des 7 derniers jours, débit moyen des 30 derniers jours
  pluie_<pluviomètre>_j/_3j/_7j   pluie au sol (Youssef Ben Tachfine, Agadir) du jour, sur 3 et 7 jours
  pluie_nasa_j/_3j/_7j/_30j       pluie satellite NASA POWER au point de la station
  cumul_nasa_saison               pluie NASA depuis le 1er septembre (sols plus ou moins mouillés)
  bilan_30j                       pluie NASA − évapotranspiration FAO-56 sur 30 jours
  t2m_j                           température du jour (°C)

Sorties : data/processed/m2_features.parquet
          orange/donnees/m2_complet.tab (colonne « jeu » : Orange fait le découpage)
Usage   : python -m src.features.m2
"""
from __future__ import annotations

import argparse
import logging
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from src.features.cible import ecrire_tab, jeu_de
from src.features.m1 import lire_nasa

log = logging.getLogger("features_m2")


def somme_glissante(s: pd.Series, n: int) -> pd.Series:
    """Somme des n derniers jours (J inclus), seulement si au moins 80 % des jours sont connus."""
    return s.rolling(n, min_periods=max(1, int(np.ceil(0.8 * n)))).sum()


def calendrier(df: pd.DataFrame, debut: str, fin) -> pd.DataFrame:
    """Une ligne par jour, sans trou : les décalages (veille, 7 jours…) tombent toujours sur la bonne date."""
    return df.set_index("date").reindex(pd.date_range(debut, fin, freq="D")).rename_axis("date")


def facteurs_station(station: str, debit: pd.DataFrame, pluie: pd.DataFrame, nasa: pd.DataFrame,
                     conf: dict) -> pd.DataFrame:
    fin = debit.date.max()
    d = calendrier(debit[debit.station == station][["date", "debit_m3s"]], conf["debut"], fin).debit_m3s
    f = pd.DataFrame(index=d.index)
    f["debit_j"] = d
    f["debit_j_1"] = d.shift(1)
    f["debit_j_2"] = d.shift(2)
    f["montee_j"] = f.debit_j - f.debit_j_1
    f["debit_max_7j"] = d.rolling(7, min_periods=6).max()
    f["debit_moy_30j"] = d.rolling(30, min_periods=24).mean()
    for p in conf["pluviometres"]:
        s = calendrier(pluie[pluie.station == p][["date", "pluie_mm"]], conf["debut"], fin).pluie_mm
        f[f"pluie_{p}_j"] = s
        f[f"pluie_{p}_3j"] = somme_glissante(s, 3)
        f[f"pluie_{p}_7j"] = somme_glissante(s, 7)
    n = calendrier(nasa[nasa.station == station].drop(columns="station"), conf["debut"], fin)
    f["pluie_nasa_j"] = n.PRECTOTCORR
    for k in [3, 7, 30]:
        f[f"pluie_nasa_{k}j"] = somme_glissante(n.PRECTOTCORR, k)
    f["bilan_30j"] = f.pluie_nasa_30j - somme_glissante(n.et0_mm, 30)
    f["t2m_j"] = n.T2M
    f = f.reset_index()
    f["saison"] = f.date.dt.year - (f.date.dt.month < 9)
    f["cumul_nasa_saison"] = f.groupby("saison").pluie_nasa_j.cumsum()
    f["mois_saison"] = (f.date.dt.month - 9) % 12
    f["debit_j1"] = d.shift(-1).to_numpy()                       # la cible : débit du lendemain
    return f.assign(station=station)


def construire(debit: pd.DataFrame, pluie: pd.DataFrame, nasa: pd.DataFrame, conf: dict) -> pd.DataFrame:
    f = pd.concat([facteurs_station(s, debit, pluie, nasa, conf) for s in conf["stations"]], ignore_index=True)
    f = f[f.debit_j.notna() & f.debit_j1.notna()]
    f["crue"] = np.where(f.debit_j1 >= conf["seuil_crue_m3s"], "oui", "non")
    f["jeu"] = f.saison.map(lambda s: jeu_de(int(s), conf["split"]))
    f = f[f.jeu != "hors_periode"]
    colonnes = ["station", "date", "saison", "jeu", *[c for c in conf["facteurs"]["utilises"] if c != "station"],
                "debit_j1", "crue"]
    return f[colonnes].sort_values(["station", "date"]).reset_index(drop=True)


def colonnes_orange(conf: dict) -> list[tuple[str, str, str]]:
    cols = [("station", " ".join(conf["stations"]), "") if c == "station" else (c, "c", "")
            for c in conf["facteurs"]["utilises"]]
    return cols + [("crue", "non oui", "class"), ("debit_j1", "c", "meta"), ("date", "s", "meta"),
                   ("saison", "c", "meta"), ("jeu", "train validation test", "meta")]


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--params", default="params.yaml")
    params = yaml.safe_load(Path(ap.parse_args().params).read_text())
    conf = params["m2"]
    interim = Path(params["parse"]["dossier_sortie"])
    f = construire(pd.read_parquet(interim / "debit.parquet"), pd.read_parquet(interim / "pluie.parquet"),
                   lire_nasa(params), conf)

    out = Path("data/processed")
    out.mkdir(parents=True, exist_ok=True)
    f.to_parquet(out / "m2_features.parquet", index=False)
    dossier = Path("orange/donnees")
    dossier.mkdir(parents=True, exist_ok=True)
    ecrire_tab(f.assign(date=f.date.dt.strftime("%Y-%m-%d")), dossier / "m2_complet.tab", colonnes_orange(conf))

    log.info("%d lignes ; jours de crue (J+1 ≥ %s m³/s) par jeu et station :\n%s", len(f), conf["seuil_crue_m3s"],
             f.groupby(["jeu", "station"]).crue.agg(lignes="size", crues=lambda c: (c == "oui").sum()).to_string())
    manq = f[conf["facteurs"]["utilises"]].isna().mean()
    log.info("part de valeurs manquantes :\n%s", manq[manq > 0].round(3).to_string())


if __name__ == "__main__":
    main()
