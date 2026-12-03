"""Facteurs de M3 (écart de rendement par culture) : la saison agricole d'une culture comparée à sa moyenne.

Source : production végétale nationale (data.gov.ma, 2010/11 → 2021/22), surface (ha) et production (t) par
produit. Les saisons 2020/21 et 2021/22 sont publiées en morceaux (par territoire, sans nom) : on les additionne.
Une ligne = un produit × une saison agricole (septembre → août). Seuls les produits présents chaque saison sont
gardés (100 sur 115).

Cible : ecart_rendement_pct = rendement ÷ rendement moyen du produit sur les saisons d'ENTRAÎNEMENT − 1, en points
de %, écrêté à ±ecretage_pct (quelques rendements aberrants dans la source, sans doute des erreurs d'unité).

Moment de la prévision : fin mai (avant la récolte et bien avant la statistique officielle). Les facteurs
n'utilisent que ce qui est connu à ce moment :
  filiere, type_culture              catégories (type : pluviale / irriguée, d'après la filière)
  ecart_surface_pct                  surface de la saison ÷ surface moyenne d'entraînement − 1 (surface semée)
  ecart_n_1                          écart de rendement (écrêté) de la saison précédente du même produit
  pluie_<pluviomètre>_saison         pluie au sol du Souss-Massa, septembre → mai
  pluie_nasa_automne/_hiver/_printemps   pluie NASA POWER (moyenne de 4 points) sept.–nov., déc.–févr., mars–mai
  et0_saison, bilan_saison           évapotranspiration FAO-56 sept.–mai, et pluie NASA − ET0
  t2m_printemps, t2m_max_printemps   température moyenne et maximale moyenne de mars à mai (°C)
  pluie_nationale_mm                 moyenne des précipitations nationales (MEF) ; connue de 2015/16 seulement

Sorties : data/processed/m3_features.parquet
          orange/donnees/m3_complet.tab (colonne « jeu » : Orange fait le découpage)
Usage   : python -m src.features.m3
"""
from __future__ import annotations

import argparse
import logging
import re
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from src.features.cible import ecrire_tab, jeu_de
from src.features.m1 import lire_nasa

log = logging.getLogger("features_m3")
SAISON_UTILE = [9, 10, 11, 12, 1, 2, 3, 4, 5]        # septembre → mai
PERIODES = {"automne": [9, 10, 11], "hiver": [12, 1, 2], "printemps": [3, 4, 5]}


def saison_de(dates: pd.Series) -> pd.Series:
    """Année de début de la saison agricole (septembre → août)."""
    return dates.dt.year - (dates.dt.month < 9)


def lire_production(dossier: str | Path) -> pd.DataFrame:
    """Surface, production et rendement par produit et par saison (morceaux d'une même saison additionnés)."""
    fichier = next(Path(dossier).glob("*.xlsx"))
    d = pd.read_excel(fichier)
    d.columns = [c.strip() for c in d.columns]
    d["indicateur"] = np.where(d.Indicateur.str.startswith("Superficie"), "surface_ha", "production_t")
    p = d.pivot_table(index=["Filière", "Produit", "Occurrence"], columns="indicateur", values="Valeur",
                      aggfunc="sum").reset_index()
    p.columns.name = None
    p = p.rename(columns={"Filière": "filiere", "Produit": "produit"})
    p["saison"] = p.Occurrence.str[:4].astype(int)
    p["rendement_t_ha"] = p.production_t / p.surface_ha
    return p.drop(columns="Occurrence")


def lire_pluie_nationale(dossiers: list[str]) -> pd.Series:
    """Moyenne des précipitations nationales (mm) par saison, d'après les indicateurs sectoriels du MEF.

    Chaque classeur a une ligne « Moyenne des précipitations nationales » et une ligne d'en-tête de saisons
    (« 2017/18 » ; les moyennes pluriannuelles « 2012-17 » sont ignorées). Lu du plus ancien au plus récent
    (et, dans un dossier, par nom de fichier) : la publication la plus récente l'emporte."""
    valeurs: dict[int, float] = {}
    for dossier in dossiers:
        fichiers = sorted(Path(dossier).glob("*FR*.xlsx")) or sorted(Path(dossier).glob("*.xlsx"))
        for fichier in sorted(fichiers, key=lambda f: ("2025" in f.name, f.name)):
            d = pd.read_excel(fichier, header=None)
            lignes = d[d.iloc[:, 0].astype(str).str.contains("précipitations nationales", case=False)]
            if lignes.empty:
                continue
            entete = next(d.iloc[i] for i in range(10) if d.iloc[i].astype(str).str.match(r"^\d{4}/\d{2}$").any())
            for col, lib in entete.items():
                m = re.match(r"^(\d{4})/\d{2}$", str(lib))
                v = pd.to_numeric(lignes.iloc[0][col], errors="coerce")
                if m and np.isfinite(v):
                    valeurs[int(m.group(1))] = float(v)
    return pd.Series(valeurs, name="pluie_nationale_mm", dtype=float).sort_index()


def nasa_avec_tmax(params: dict) -> pd.DataFrame:
    """NASA POWER de lire_nasa (pluie, ET0, température) plus la température maximale du jour (T2M_MAX)."""
    n = lire_nasa(params)
    tmax = [pd.read_csv(Path(params["nasa_power"]["dossier"]) / f"{s}.csv", parse_dates=["date"],
                        usecols=["date", "T2M_MAX"]).assign(station=s)
            for s in params["nasa_power"]["stations"] if (Path(params["nasa_power"]["dossier"]) / f"{s}.csv").exists()]
    return n.merge(pd.concat(tmax), on=["station", "date"], how="left") if tmax else n.assign(T2M_MAX=np.nan)


def cumul_si_complet(x: pd.Series, part_min: float = 0.9) -> float:
    return float(x.sum()) if x.notna().mean() >= part_min else np.nan


def climat_saisons(pluie: pd.DataFrame, nasa: pd.DataFrame, conf: dict) -> pd.DataFrame:
    """Un résumé climatique du Souss-Massa par saison (septembre → mai)."""
    sortie = []
    for p in conf["pluviometres"]:
        jours = pluie[pluie.station == p].set_index("date").pluie_mm.asfreq("D")
        jours = jours[jours.index.month.isin(SAISON_UTILE)]
        s = jours.groupby(saison_de(jours.index.to_series())).apply(cumul_si_complet)
        sortie.append(s.rename(f"pluie_{p}_saison"))
    n = nasa[nasa.station.isin(conf["points_nasa"])].groupby("date")[["PRECTOTCORR", "et0_mm", "T2M", "T2M_MAX"]] \
        .mean().reset_index()
    n["saison"], n["mois"] = saison_de(n.date), n.date.dt.month
    utile = n[n.mois.isin(SAISON_UTILE)].groupby("saison")
    for nom, mois in PERIODES.items():
        sortie.append(n[n.mois.isin(mois)].groupby("saison").PRECTOTCORR.sum().rename(f"pluie_nasa_{nom}"))
    sortie.append(utile.et0_mm.sum().rename("et0_saison"))
    sortie.append((utile.PRECTOTCORR.sum() - utile.et0_mm.sum()).rename("bilan_saison"))
    printemps = n[n.mois.isin(PERIODES["printemps"])].groupby("saison")
    sortie.append(printemps.T2M.mean().rename("t2m_printemps"))
    sortie.append(printemps.T2M_MAX.mean().rename("t2m_max_printemps"))
    climat = pd.concat(sortie, axis=1).rename_axis("saison")
    complete = utile.mois.nunique() == len(SAISON_UTILE)   # les 9 mois présents dans NASA POWER
    climat.loc[~climat.index.isin(complete[complete].index), conf_nasa_colonnes()] = np.nan
    return climat


def conf_nasa_colonnes() -> list[str]:
    return [*(f"pluie_nasa_{p}" for p in PERIODES), "et0_saison", "bilan_saison", "t2m_printemps",
            "t2m_max_printemps"]


def construire(prod: pd.DataFrame, climat: pd.DataFrame, pluie_nat: pd.Series, conf: dict) -> pd.DataFrame:
    p = prod[(prod.surface_ha > 0) & (prod.production_t > 0)]
    n = p.groupby("produit").saison.nunique()
    p = p[p.produit.isin(n[n >= conf["saisons_completes"]].index)].copy()
    p["jeu"] = p.saison.map(lambda s: jeu_de(int(s), conf["split"]))
    p = p[p.jeu != "hors_periode"].sort_values(["produit", "saison"])

    train = p[p.jeu == "train"].groupby("produit")
    rendement_moyen = train.production_t.sum() / train.surface_ha.sum()
    surface_moyenne = train.surface_ha.mean()
    e = conf["ecretage_pct"]
    p["ecart_rendement_pct"] = (100 * (p.rendement_t_ha / p.produit.map(rendement_moyen) - 1)).clip(-e, e)
    p["ecart_surface_pct"] = (100 * (p.surface_ha / p.produit.map(surface_moyenne) - 1)).clip(-e, 3 * e)
    p["ecart_n_1"] = p.groupby("produit").ecart_rendement_pct.shift(1)

    types = {f: t for t, fs in conf["type_filiere"].items() for f in fs}
    p["type_culture"] = p.filiere.map(types)
    inconnues = sorted(set(p.filiere[p.type_culture.isna()]))
    if inconnues:
        raise ValueError(f"filières sans type (params.yaml m3.type_filiere) : {inconnues}")
    p = p.merge(climat.reset_index(), on="saison", how="left")
    p["pluie_nationale_mm"] = p.saison.map(pluie_nat)
    colonnes = ["produit", "saison", "jeu", *conf["facteurs"]["utilises"], "rendement_t_ha", "ecart_rendement_pct"]
    return p[colonnes].sort_values(["saison", "produit"]).reset_index(drop=True)


def colonnes_orange(conf: dict, f: pd.DataFrame) -> list[tuple[str, str, str]]:
    cats = conf["facteurs"]["categoriels"]
    cols = [(c, " ".join(sorted(f[c].unique())), "") if c in cats else (c, "c", "")
            for c in conf["facteurs"]["utilises"]]
    return cols + [("ecart_rendement_pct", "c", "class"), ("produit", "s", "meta"), ("saison", "c", "meta"),
                   ("jeu", "train validation test", "meta")]


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--params", default="params.yaml")
    params = yaml.safe_load(Path(ap.parse_args().params).read_text())
    conf = params["m3"]
    interim = Path(params["parse"]["dossier_sortie"])
    climat = climat_saisons(pd.read_parquet(interim / "pluie.parquet"), nasa_avec_tmax(params), conf)
    pluie_nat = lire_pluie_nationale(conf["indicateurs_mef"])
    f = construire(lire_production(conf["production"]), climat, pluie_nat, conf)

    out = Path("data/processed")
    out.mkdir(parents=True, exist_ok=True)
    f.to_parquet(out / "m3_features.parquet", index=False)
    dossier = Path("orange/donnees")
    dossier.mkdir(parents=True, exist_ok=True)
    ecrire_tab(f, dossier / "m3_complet.tab", colonnes_orange(conf, f))

    log.info("%d lignes (%d produits × %d saisons) ; par jeu : %s", len(f), f.produit.nunique(), f.saison.nunique(),
             f.jeu.value_counts().to_dict())
    log.info("pluie nationale MEF : %s", pluie_nat.to_dict())
    log.info("écart de rendement médian par saison (points de %%) :\n%s",
             f.groupby(["saison", "type_culture"]).ecart_rendement_pct.median().unstack().round(1).to_string())
    manq = f[conf["facteurs"]["utilises"]].isna().mean()
    log.info("part de valeurs manquantes :\n%s", manq[manq > 0].round(3).to_string())


if __name__ == "__main__":
    main()
