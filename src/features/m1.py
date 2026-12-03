"""Facteurs de M1 : ce qu'on sait, à chaque date de décision, sur la saison en cours.

Une ligne = une station × une saison × une date de décision (1er novembre … 1er mars).
Règle anti-triche : seuls les jours AVANT la date de décision sont utilisés, et les « normales »
(moyennes de comparaison) sont calculées sur les seules saisons d'entraînement.

Facteurs (tous dans la fenêtre 1er septembre → veille de la date de décision) :
  mois_saison         mois écoulés depuis septembre (2 au 1er novembre … 6 au 1er mars)
  cumul_mm            pluie cumulée de la station
  ratio_normale       cumul ÷ cumul moyen des saisons d'entraînement à la même date
  pluie_recente_mm    pluie des 30 derniers jours
  nb_jours_pluie      jours avec au moins 1 mm ; ecart_jours_pluie = écart à la normale
  max_jour_mm         plus forte pluie journalière
  jours_depuis_pluie  jours depuis la dernière pluie (≥ 1 mm)
  cumul_nasa_mm       pluie satellite NASA POWER ; ratio_nasa_normale = idem rapporté à sa normale
  et0_mm              évapotranspiration FAO-56 cumulée ; bilan_mm = cumul_mm − et0_mm
  t2m_moy, rh2m_moy   température et humidité moyennes

Sorties : data/processed/m1_features.parquet
          orange/donnees/m1_complet.tab (toutes les lignes étiquetées, colonne « jeu » : Orange fait le découpage)
Usage   : python -m src.features.m1
"""
from __future__ import annotations

import argparse
import logging
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from src.features.cible import ecrire_tab
from src.features.et0 import et0_fao56

log = logging.getLogger("features_m1")

CLES = ["station", "saison"]


def mois_saison(mmjj: str) -> int:
    return (int(mmjj.split("-")[0]) - 9) % 12


def limite_decision(saison: pd.Series, mmjj: str) -> pd.Series:
    mois, jour = map(int, mmjj.split("-"))
    return pd.to_datetime({"year": saison + (mois < 9), "month": mois, "day": jour})


def lire_nasa(params: dict) -> pd.DataFrame:
    conf = params["nasa_power"]
    alt = params["m1"]["facteurs"]["altitude_m"]
    morceaux = []
    for station, c in conf["stations"].items():
        chemin = Path(conf["dossier"]) / f"{station}.csv"
        if not chemin.exists():
            log.warning("NASA POWER absent pour %s : facteurs NASA vides", station)
            continue
        m = pd.read_csv(chemin, parse_dates=["date"]).set_index("date")
        m["et0_mm"] = et0_fao56(m, c["lat"], alt.get(station, 0))
        morceaux.append(m.reset_index().assign(station=station))
    if not morceaux:
        return pd.DataFrame(columns=["station", "date", "PRECTOTCORR", "et0_mm", "T2M", "RH2M"])
    return pd.concat(morceaux)[["station", "date", "PRECTOTCORR", "et0_mm", "T2M", "RH2M"]]


def somme_si_complet(x: pd.Series, part_min: float = 0.9) -> float:
    return x.sum() if len(x) and x.notna().mean() >= part_min else np.nan


def facteurs_a_date(jours: pd.DataFrame, mmjj: str, conf: dict) -> pd.DataFrame:
    """Facteurs bruts (sans normales) pour une date de décision. `jours` = pluie + NASA, une ligne par jour."""
    seuil = conf["seuil_jour_pluie_mm"]
    lim = limite_decision(jours.saison, mmjj)
    j = jours[jours.date < lim].assign(limite=lim[jours.date < lim])
    j = j.assign(pluvieux=j.pluie_mm >= seuil,
                 recent=j.date >= j.limite - pd.Timedelta(days=conf["fenetre_recente_j"]))
    g = j.groupby(CLES)
    f = pd.DataFrame({
        "cumul_mm": g.pluie_mm.sum(min_count=1),
        "part_manquante": g.pluie_mm.apply(lambda x: x.isna().mean()),
        "pluie_recente_mm": j[j.recent].groupby(CLES).pluie_mm.sum(min_count=1),
        "nb_jours_pluie": g.pluvieux.sum(),
        "max_jour_mm": g.pluie_mm.max(),
        "cumul_nasa_mm": g.PRECTOTCORR.agg(somme_si_complet),
        "et0_mm": g.et0_mm.agg(somme_si_complet),
        "t2m_moy": g.T2M.mean(),
        "rh2m_moy": g.RH2M.mean(),
    })
    derniere = j[j.pluvieux].groupby(CLES).date.max()
    debut = g.date.min()
    limite = g.limite.first()
    f["jours_depuis_pluie"] = (limite - derniere.reindex(f.index).fillna(debut)).dt.days
    f["bilan_mm"] = f.cumul_mm - f.et0_mm
    return f.reset_index().assign(date_decision=mmjj, mois_saison=mois_saison(mmjj))


def construire(pluie: pd.DataFrame, nasa: pd.DataFrame, saisons: pd.DataFrame, conf: dict) -> pd.DataFrame:
    jours = pluie[["station", "saison", "date", "pluie_mm"]].merge(nasa, on=["station", "date"], how="left")
    f = pd.concat([facteurs_a_date(jours, d, conf["facteurs"]) for d in conf["dates_decision"]], ignore_index=True)
    f = f.merge(saisons[["station", "saison", "jeu", "complete", "classe"]], on=CLES, how="left")

    # Normales : moyennes des saisons d'entraînement complètes, par station et date de décision (pas de fuite).
    ref = f[(f.jeu == "train") & f.complete.fillna(False).astype(bool)]
    normales = ref.groupby(["station", "date_decision"]).agg(
        normale_cumul=("cumul_mm", "mean"), normale_jours=("nb_jours_pluie", "mean"),
        normale_nasa=("cumul_nasa_mm", "mean"))
    f = f.merge(normales.reset_index(), on=["station", "date_decision"], how="left")
    f["ratio_normale"] = f.cumul_mm / f.normale_cumul
    f["ecart_jours_pluie"] = f.nb_jours_pluie - f.normale_jours
    f["ratio_nasa_normale"] = f.cumul_nasa_mm / f.normale_nasa
    f["classe"] = f.classe.fillna("")
    return f.drop(columns=["normale_cumul", "normale_jours", "normale_nasa"]).sort_values(
        ["station", "saison", "mois_saison"]).reset_index(drop=True)


def colonnes_orange(facteurs: list[str]) -> list[tuple[str, str, str]]:
    cols = [("station", "agadir ait_melloul talaint ybt", "") if c == "station" else (c, "c", "") for c in facteurs]
    return cols + [("classe", "seche normale humide", "class"), ("saison", "c", "meta"),
                   ("date_decision", "11-01 12-01 01-01 02-01 03-01", "meta"),
                   ("jeu", "train validation test", "meta")]


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--params", default="params.yaml")
    params = yaml.safe_load(Path(ap.parse_args().params).read_text())
    conf = params["m1"]
    pluie = pd.read_parquet(Path(params["parse"]["dossier_sortie"]) / "pluie.parquet")
    saisons = pd.read_csv("data/processed/saisons.csv", keep_default_na=False, na_values=[""])
    saisons["classe"] = saisons.classe.fillna("")

    f = construire(pluie, lire_nasa(params), saisons, conf)
    out = Path("data/processed")
    out.mkdir(parents=True, exist_ok=True)
    f.to_parquet(out / "m1_features.parquet", index=False)

    etiq = f[f.classe != ""]
    cols = colonnes_orange(conf["facteurs"]["utilises"])
    dossier = Path("orange/donnees")
    dossier.mkdir(parents=True, exist_ok=True)
    ecrire_tab(etiq.round(3), dossier / "m1_complet.tab", cols)

    log.info("%d lignes (%d étiquetées) ; par jeu :\n%s", len(f), len(etiq),
             etiq.groupby(["jeu", "classe"]).size().unstack(fill_value=0))
    log.info("valeurs manquantes des facteurs (lignes étiquetées) :\n%s",
             etiq[conf["facteurs"]["utilises"]].isna().sum()[lambda s: s > 0].to_string())


if __name__ == "__main__":
    main()
