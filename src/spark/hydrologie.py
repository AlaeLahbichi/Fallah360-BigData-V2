"""Modèles hydrologiques de la couche silver : fonctions pandas pures, appelées par Spark lieu par lieu
(`groupBy("lieu").applyInPandas(...)` : chaque station ou barrage est une tâche Spark).

(Le recalage de la pluie NASA sur l'échelle de la pluie au sol est fait en Spark SQL : src/spark/silver.py.)

2. Débits 2024-2026 : modèle pluie → débit (régression sur le log du débit, apprise sur les débits réels),
   déroulé jour après jour depuis le dernier débit mesuré.
3. Barrages 1970-2026 : bilan d'eau journalier
       réserve(J) = réserve(J-1) + apports − évaporation du lac − prélèvements, bornée entre un culot et la capacité
   apports : pluie efficace passée par un réservoir linéaire (le bassin versant restitue l'eau sur plusieurs jours) ;
   évaporation : ET0 × coefficient × surface du lac (qui diminue quand le lac se vide) ;
   prélèvements : irrigation et eau potable, profil mensuel, réduits quand le lac est bas, avec des variations de
   gestion (bruit corrélé d'un jour à l'autre).
   Le calage utilise les mois réels publiés (août à novembre 2026) : le niveau des prélèvements reproduit la
   baisse observée, et le coefficient des apports donne, en moyenne sur 1981-2025, le remplissage observé à la
   même saison.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# --- 2. modèle pluie → débit ------------------------------------------------------------------------------------
NOMS_DEBIT = ["constante", "log_debit_veille", "log_pluie_j", "log_pluie_j1", "log_pluie_j2", "log_pluie_3_9j",
              "log_pluie_10_39j", "saison_sin", "saison_cos"]


def _entrees_debit(pluie: pd.Series) -> pd.DataFrame:
    """Facteurs pluie du modèle de débit (sans le débit de la veille), indexés comme la pluie."""
    p = pluie.fillna(0.0)
    jour = pd.DatetimeIndex(p.index).day_of_year
    return pd.DataFrame({
        "constante": 1.0,
        "log_pluie_j": np.log1p(p),
        "log_pluie_j1": np.log1p(p.shift(1)),
        "log_pluie_j2": np.log1p(p.shift(2)),
        "log_pluie_3_9j": np.log1p(p.shift(3).rolling(7, min_periods=1).sum()),
        "log_pluie_10_39j": np.log1p(p.shift(10).rolling(30, min_periods=1).sum()),
        "saison_sin": np.sin(2 * np.pi * jour / 365.25),
        "saison_cos": np.cos(2 * np.pi * jour / 365.25),
    }, index=p.index)


def ajuster_debit(debit: pd.Series, pluie: pd.Series) -> np.ndarray:
    """Coefficients (moindres carrés) de log1p(débit J) sur log1p(débit J-1) et la pluie des jours passés."""
    x = _entrees_debit(pluie)
    x["log_debit_veille"] = np.log1p(debit.shift(1))
    y = np.log1p(debit)
    ok = x.notna().all(axis=1) & y.notna()
    coef, *_ = np.linalg.lstsq(x.loc[ok, NOMS_DEBIT].to_numpy(), y[ok].to_numpy(), rcond=None)
    return coef


def derouler_debit(coef: np.ndarray, pluie: pd.Series, debit_initial: float) -> pd.Series:
    """Débit simulé jour après jour (chaque jour repart du débit simulé la veille)."""
    x = _entrees_debit(pluie)
    x["log_debit_veille"] = 0.0
    a = x[NOMS_DEBIT].fillna(0.0).to_numpy()
    i_veille = NOMS_DEBIT.index("log_debit_veille")
    y, sortie = np.log1p(max(debit_initial, 0.0)), np.empty(len(a))
    for t in range(len(a)):
        a[t, i_veille] = y
        y = float(a[t] @ coef)
        sortie[t] = max(np.expm1(y), 0.0)
    return pd.Series(sortie, index=pluie.index)


def nse(observe: pd.Series, simule: pd.Series) -> float:
    """Efficacité de Nash-Sutcliffe (1 = parfait, 0 = pas mieux que la moyenne)."""
    d = pd.concat({"o": observe, "s": simule}, axis=1).dropna()
    return float(1 - ((d.o - d.s) ** 2).sum() / ((d.o - d.o.mean()) ** 2).sum())


# --- 3. bilan d'eau d'un barrage --------------------------------------------------------------------------------


def bruit_gestion(n: int, ecart: float, persistance: float, graine: int) -> np.ndarray:
    """Facteur multiplicatif ≥ 0, de moyenne 1, corrélé d'un jour à l'autre (AR(1) sur le log)."""
    rng = np.random.default_rng(graine)
    e = rng.normal(0, ecart * np.sqrt(1 - persistance ** 2), n)
    z = np.empty(n)
    z[0] = rng.normal(0, ecart)
    for t in range(1, n):
        z[t] = persistance * z[t - 1] + e[t]
    return np.exp(z - ecart ** 2 / 2)


def simuler_reserve(pluie: np.ndarray, et0: np.ndarray, mois: np.ndarray, capacite: float, conf: dict,
                    apport_mm3_par_mm: float, prelevement_mm3_j: float, bruit: np.ndarray) -> np.ndarray:
    """Réserve journalière (Mm³) par le bilan d'eau. conf : params.yaml → silver.barrages."""
    profil = np.asarray(conf["profil_prelevements"])
    k = conf["recession_bassin"]
    surface_pleine_m2 = capacite * 1e6 / conf["profondeur_moyenne_m"]
    culot = conf["culot_rel"] * capacite
    r, stock_bassin = conf["reserve_initiale_rel"] * capacite, 0.0
    sortie = np.empty(len(pluie))
    for t in range(len(pluie)):
        stock_bassin = k * stock_bassin + max(np.nan_to_num(pluie[t]) - conf["seuil_pluie_mm"], 0.0)
        apport = apport_mm3_par_mm * (1 - k) * stock_bassin
        surface = surface_pleine_m2 * (r / capacite) ** (2 / 3)
        evaporation = conf["coef_evaporation_lac"] * np.nan_to_num(et0[t]) / 1000 * surface / 1e6
        economie = min(1.0, (r / capacite) / conf["seuil_economie_rel"])
        prelevement = prelevement_mm3_j * profil[mois[t] - 1] * economie * bruit[t]
        r = min(max(r + apport - evaporation - prelevement, culot), capacite)
        sortie[t] = r
    return sortie


def caler_prelevements(reel: pd.DataFrame, meteo: pd.DataFrame, capacite: float, conf: dict) -> float:
    """Prélèvement de base (Mm³/jour, pour un mois de profil 1) qui reproduit la baisse observée.

    reel : date, reserve_mm3 (mois publiés) ; meteo : pluie_mm, et0_mm indexés par date.
    Bilan sur les jours secs (moins de seuil_pluie_mm sur 3 jours, donc sans apport) : baisse totale − évaporation
    totale = prélèvements totaux. Un bilan global, et non une médiane jour par jour, car les lâchers se font par
    épisodes (plusieurs jours à −2 Mm³, puis des jours sans mouvement).
    """
    profil = np.asarray(conf["profil_prelevements"])
    r = reel.set_index("date").reserve_mm3.sort_index()
    r.index = pd.DatetimeIndex(r.index)
    veille = r.shift(1)
    pluie_3j = meteo.pluie_mm.fillna(0).rolling(3, min_periods=1).sum().reindex(r.index)
    sec = (pluie_3j < conf["seuil_pluie_mm"]) & veille.notna() & (r.index.to_series().diff().dt.days == 1)
    surface = capacite * 1e6 / conf["profondeur_moyenne_m"] * (veille / capacite) ** (2 / 3)
    et0 = meteo.et0_mm.reindex(r.index).fillna(meteo.et0_mm.mean())
    evaporation = conf["coef_evaporation_lac"] * et0 / 1000 * surface / 1e6
    economie = np.minimum(1.0, (veille / capacite) / conf["seuil_economie_rel"])
    poids = profil[r.index.month - 1] * economie
    base = ((veille - r - evaporation)[sec].sum()) / poids[sec].sum() if sec.any() else 0.0
    return float(max(base, conf["prelevement_min_rel"] * capacite))


def caler_apports(pluie: np.ndarray, et0: np.ndarray, mois: np.ndarray, dates: pd.DatetimeIndex, capacite: float,
                  conf: dict, prelevement: float, bruit: np.ndarray, cible_rel: float) -> float:
    """Apport (Mm³ par mm de pluie efficace) tel que le remplissage moyen simulé, aux mêmes mois que les données
    réelles et sur la période de calage, égale le remplissage réel observé (dichotomie, sur une échelle log)."""
    debut, fin = conf["periode_calage"]
    fenetre = (dates >= debut) & (dates <= fin) & np.isin(mois, conf["mois_reels"])
    bas, haut = 1e-4, 1e4
    for _ in range(50):
        milieu = np.sqrt(bas * haut)
        r = simuler_reserve(pluie, et0, mois, capacite, conf, milieu, prelevement, bruit)
        if r[fenetre].mean() / capacite < cible_rel:
            bas = milieu
        else:
            haut = milieu
    return float(np.sqrt(bas * haut))
