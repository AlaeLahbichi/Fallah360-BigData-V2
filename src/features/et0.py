"""Évapotranspiration de référence ET0 (FAO-56, Penman-Monteith), en mm/jour.

ET0 = l'eau qu'un gazon bien arrosé perdrait dans la journée : c'est la « soif » de l'air.
Entrées NASA POWER : T2M, T2M_MAX, T2M_MIN (°C), RH2M (%), WS2M (m/s), ALLSKY_SFC_SW_DWN (MJ/m²/jour).
Quand le rayonnement manque (NASA ne le donne qu'à partir de 1984), on utilise la formule de Hargreaves
(FAO-56, équation 52), qui n'a besoin que des températures.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

SIGMA = 4.903e-9      # constante de Stefan-Boltzmann (MJ/K⁴/m²/jour)
GSC = 0.0820          # constante solaire (MJ/m²/min)


def pression_vapeur(t):
    return 0.6108 * np.exp(17.27 * t / (t + 237.3))


def rayonnement_extraterrestre(lat_deg: float, jour_annee) -> np.ndarray:
    """Ra (MJ/m²/jour), FAO-56 équation 21."""
    phi = np.radians(lat_deg)
    j = np.asarray(jour_annee, dtype=float)
    dr = 1 + 0.033 * np.cos(2 * np.pi * j / 365)
    delta = 0.409 * np.sin(2 * np.pi * j / 365 - 1.39)
    ws = np.arccos(np.clip(-np.tan(phi) * np.tan(delta), -1, 1))
    return 24 * 60 / np.pi * GSC * dr * (ws * np.sin(phi) * np.sin(delta) + np.cos(phi) * np.cos(delta) * np.sin(ws))


def et0_fao56(meteo: pd.DataFrame, lat_deg: float, altitude_m: float) -> pd.Series:
    """ET0 journalière (mm) à partir d'un tableau NASA POWER indexé par date."""
    tmoy, tmax, tmin = meteo.T2M, meteo.T2M_MAX, meteo.T2M_MIN
    ra = rayonnement_extraterrestre(lat_deg, pd.DatetimeIndex(meteo.index).day_of_year)

    es = (pression_vapeur(tmax) + pression_vapeur(tmin)) / 2
    ea = meteo.RH2M / 100 * es
    delta = 4098 * pression_vapeur(tmoy) / (tmoy + 237.3) ** 2
    p = 101.3 * ((293 - 0.0065 * altitude_m) / 293) ** 5.26
    gamma = 0.000665 * p
    rs = meteo.ALLSKY_SFC_SW_DWN
    rso = (0.75 + 2e-5 * altitude_m) * ra
    rnl = (SIGMA * ((tmax + 273.16) ** 4 + (tmin + 273.16) ** 4) / 2 * (0.34 - 0.14 * np.sqrt(ea))
           * (1.35 * np.clip(rs / rso, 0.25, 1.0) - 0.35))
    rn = 0.77 * rs - rnl
    u2 = meteo.WS2M
    pm = (0.408 * delta * rn + gamma * 900 / (tmoy + 273) * u2 * (es - ea)) / (delta + gamma * (1 + 0.34 * u2))

    hargreaves = 0.0023 * 0.408 * ra * (tmoy + 17.8) * np.sqrt((tmax - tmin).clip(lower=0))
    return pm.where(rs.notna(), hargreaves).clip(lower=0).rename("et0_mm")
