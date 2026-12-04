"""M3 pour la saison EN COURS : les facteurs d'une saison pas encore finie, reconstruits au moment de la demande.

Le modèle M3 apprend sur des saisons terminées (facteurs connus fin mai). Pour la saison en cours, l'API construit
la ligne de facteurs avec ce qu'on sait AUJOURD'HUI, puis la donne au même champion :
  - pluie NASA POWER déjà tombée (moyenne des 4 points du Souss-Massa, comme src/features/m3.py), période par
    période (automne sept.–nov., hiver déc.–févr., printemps mars–mai) ; les jours encore à venir sont complétés
    par le scénario ;
  - scénario pour le reste, tiré des saisons connues de la table M3 : « seche » = quantile 20 % pour la pluie
    (80 % pour la chaleur : ET0, températures), « normale » = médiane, « humide » = quantile 80 % (20 % chaleur) ;
  - pluie au sol (Agadir, Youssef Ben Tachfine) : scénario, décalé de l'écart entre la pluie NASA retenue et celle
    du scénario (une saison qui a déjà bien plu au satellite a aussi plu au sol) ;
  - ce que l'agriculteur sait : surface semée par rapport à d'habitude (ecart_surface_pct, 0 par défaut) et
    rendement de la saison passée (ecart_n_1, inconnu par défaut : le modèle l'a vu manquant à l'entraînement).

C'est une prévision ANTICIPÉE (scénario) : la fourchette du modèle a été calibrée fin mai ; plus tôt dans la saison,
l'incertitude réelle est plus large. Sans réseau (ou API_NASA_POWER=0), tout le climat vient du scénario.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import urllib.request

import numpy as np
import pandas as pd

log = logging.getLogger("api")

# = params.yaml nasa_power.stations (vérifié par tests/test_api.py) et sources.nasa_power_api
POINTS_NASA = {"ybt": (29.8026, -9.4464), "agadir": (30.42, -9.58), "talaint": (29.5214, -9.6942),
               "ait_melloul": (30.3602, -9.4906)}
URL_NASA = "https://power.larc.nasa.gov/api/temporal/daily/point"
PERIODES = {"automne": (9, 10, 11), "hiver": (12, 1, 2), "printemps": (3, 4, 5)}
SCENARIOS = {"seche": 0.2, "normale": 0.5, "humide": 0.8}
PLUIES = ["pluie_agadir_saison", "pluie_ybt_saison", "pluie_nasa_automne", "pluie_nasa_hiver",
          "pluie_nasa_printemps", "pluie_nationale_mm"]
CHALEUR = ["et0_saison", "t2m_printemps", "t2m_max_printemps"]          # plus élevées en saison sèche
_cache: dict[tuple[int, dt.date], pd.Series | None] = {}


def saison_courante(jour: dt.date) -> int:
    """Année de début de la saison agricole (septembre → août) qui contient ce jour."""
    return jour.year - (jour.month < 9)


def jours_de(saison: int, periode: str) -> pd.DatetimeIndex:
    mois = PERIODES[periode]
    debut = pd.Timestamp(saison + (mois[0] < 9), mois[0], 1)
    fin = pd.Timestamp(saison + (mois[-1] < 9), mois[-1], 1) + pd.offsets.MonthEnd(0)
    return pd.date_range(debut, fin, freq="D")


def _pluie_point(lat: float, lon: float, debut: dt.date, fin: dt.date) -> pd.Series:
    url = (f"{URL_NASA}?parameters=PRECTOTCORR&community=AG&latitude={lat}&longitude={lon}"
           f"&start={debut:%Y%m%d}&end={fin:%Y%m%d}&format=JSON")
    with urllib.request.urlopen(url, timeout=float(os.getenv("API_NASA_DELAI_S", "15"))) as r:
        valeurs = json.load(r)["properties"]["parameter"]["PRECTOTCORR"]
    s = pd.Series({pd.Timestamp(k): float(v) for k, v in valeurs.items()}, dtype=float)
    return s.where(s >= 0)                      # NASA POWER met -999 sur un jour pas encore traité


def pluie_observee(saison: int, aujourdhui: dt.date) -> pd.Series | None:
    """Pluie NASA POWER (mm/jour, moyenne des 4 points) du 1er septembre à hier ; None si indisponible.
    Gardée en mémoire pour la journée (un seul téléchargement par jour)."""
    cle = (saison, aujourdhui)
    if cle in _cache:
        return _cache[cle]
    if os.getenv("API_NASA_POWER", "1") == "0":
        return None
    debut, fin = dt.date(saison, 9, 1), min(aujourdhui - dt.timedelta(days=1), dt.date(saison + 1, 5, 31))
    res = None
    if fin >= debut:
        try:
            series = [_pluie_point(lat, lon, debut, fin) for lat, lon in POINTS_NASA.values()]
            jour = pd.concat(series, axis=1).mean(axis=1, skipna=False).dropna()
            res = jour if len(jour) else None
        except Exception as e:  # noqa: BLE001 — réseau, quota, format : on continue avec le scénario seul
            log.warning("NASA POWER indisponible (%s) : climat de la saison en cours = scénario", e)
    _cache.clear()
    _cache[cle] = res
    return res


def climat_scenario(m3: pd.DataFrame, scenario: str) -> dict[str, float]:
    """Valeur de chaque facteur climatique pour le scénario, d'après les saisons connues de la table M3."""
    q = SCENARIOS[scenario]
    saisons = m3.groupby("saison").first()
    out = {}
    for c in PLUIES + CHALEUR:
        v = saisons[c].dropna() if c in saisons else pd.Series(dtype=float)
        out[c] = float(v.quantile(1 - q if c in CHALEUR else q)) if len(v) else np.nan
    return out


def climat_du_jour(m3_tout: pd.DataFrame, saison: int, aujourdhui: dt.date) -> dict:
    """Pluie observée par période et ce qu'aurait donné une saison normale à la même date (pour l'affichage)."""
    obs = pluie_observee(saison, aujourdhui)
    normale = climat_scenario(m3_tout, "normale")
    periodes, observe, normale_a_date = {}, 0.0, 0.0
    for nom in PERIODES:
        jours = jours_de(saison, nom)
        vus = obs.reindex(jours).dropna() if obs is not None else pd.Series(dtype=float)
        part = len(vus) / len(jours)
        periodes[nom] = {"observe_mm": round(float(vus.sum()), 1) if len(vus) else None,
                         "part_observee": round(part, 2), "normale_mm": round(normale[f"pluie_nasa_{nom}"], 1)}
        observe += float(vus.sum())
        normale_a_date += part * normale[f"pluie_nasa_{nom}"]
    return {"source": "NASA POWER" if obs is not None else "aucune (scénario seul)",
            "observe_jusqu_au": obs.index.max().date() if obs is not None else None,
            "pluie_observee_mm": round(observe, 1) if obs is not None else None,
            "pluie_normale_a_date_mm": round(normale_a_date, 1), "periodes": periodes, "_serie": obs}


def facteurs(m3_tout: pd.DataFrame, lignes_produit: pd.DataFrame, saison: int, scenario: str,
             obs: pd.Series | None, ecart_surface_pct: float | None = None,
             ecart_n_1: float | None = None) -> tuple[pd.DataFrame, float]:
    """Une ligne de facteurs M3 (produit, saison en cours, scénario) et la pluie NASA de la saison retenue (mm)."""
    base = lignes_produit.sort_values("saison").iloc[-1]
    sc = climat_scenario(m3_tout, scenario)
    climat = dict(sc)
    for nom in PERIODES:
        jours = jours_de(saison, nom)
        vus = obs.reindex(jours).dropna() if obs is not None else pd.Series(dtype=float)
        if len(vus):
            col = f"pluie_nasa_{nom}"
            climat[col] = float(vus.sum()) + (1 - len(vus) / len(jours)) * sc[col]
    total = sum(climat[f"pluie_nasa_{p}"] for p in PERIODES)
    delta = total - sum(sc[f"pluie_nasa_{p}"] for p in PERIODES)
    for c in ("pluie_agadir_saison", "pluie_ybt_saison"):
        if np.isfinite(climat[c]):
            climat[c] = max(0.0, climat[c] + delta)
    climat["bilan_saison"] = total - climat["et0_saison"]
    ligne = {"produit": base.produit, "saison": saison, "filiere": base.filiere, "type_culture": base.type_culture,
             "ecart_surface_pct": 0.0 if ecart_surface_pct is None else float(ecart_surface_pct),
             "ecart_n_1": np.nan if ecart_n_1 is None else float(ecart_n_1), **climat}
    return pd.DataFrame([ligne]), total


def rendement_moyen(lignes_produit: pd.DataFrame) -> float | None:
    """Rendement moyen du produit (t/ha), déduit des saisons connues : rendement ÷ (1 + écart), écarts non écrêtés."""
    if "rendement_t_ha" not in lignes_produit:
        return None
    ok = lignes_produit[lignes_produit.ecart_rendement_pct.abs() < 99]
    r = (ok.rendement_t_ha / (1 + ok.ecart_rendement_pct / 100)).dropna()
    return round(float(r.median()), 3) if len(r) else None
