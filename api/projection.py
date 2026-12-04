"""M1 et M4 pour la saison EN COURS (2026-2027), à un mois choisi : les facteurs reconstruits au moment de la demande.

Principe commun (« années analogues ») :
  - la météo déjà tombée est OBSERVÉE : historique NASA POWER (data/raw/nasa_power*, DVC) complété par l'API
    journalière NASA POWER jusqu'à hier ;
  - les jours encore à venir sont pris dans une année passée, la même pour tous les points : celle dont la pluie sur
    ces mêmes jours du calendrier est au quantile 20 % (« seche »), 50 % (« normale ») ou 80 % (« humide ») des années
    connues. On garde ainsi des journées réalistes (jours de pluie, orages, chaleur) au lieu d'une moyenne lisse ;
  - si la date visée est déjà passée (tout est observé), un seul résultat : « observe ».

M1 (saison de pluie, aux dates de décision 1er novembre … 1er mars) : le modèle a appris avec la pluie des
pluviomètres au sol, qui n'est pas publiée en direct. Elle est ESTIMÉE à partir de NASA POWER au même point,
étalonnée sur les saisons d'entraînement : quantité × (pluie au sol ÷ pluie NASA), et un « jour de pluie » NASA
compté au seuil qui redonne le même nombre moyen de jours de pluie qu'au sol (NASA a beaucoup de petites pluies).

M4 (réserve des barrages à J+7) : la prévision est ENCHAÎNÉE par pas de 7 jours depuis la dernière réserve réelle
publiée (data.gov.ma), avec le climat observé puis celui de l'année analogue. Le 1er pas reçoit l'élan réel (variations
des derniers jours publiés) ; les suivants un élan nul : le modèle lit une hausse récente comme une crue en cours
(appris sur le réservoir simulé), et sa propre hausse prévue, réinjectée, remplissait le barrage en quelques pas.
Les erreurs s'additionnent à chaque pas : la fourchette finale combine celles des pas (somme quadratique, erreurs
supposées indépendantes).

Sans réseau (ou API_NASA_POWER=0) : tout ce qui suit la fin de l'historique vient de l'année analogue.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from src.features.et0 import et0_fao56, rayonnement_extraterrestre

log = logging.getLogger("api")

URL_NASA = "https://power.larc.nasa.gov/api/temporal/daily/point"
PARAMETRES = ["PRECTOTCORR", "T2M", "T2M_MAX", "T2M_MIN", "RH2M", "WS2M", "ALLSKY_SFC_SW_DWN"]
SCENARIOS = {"seche": 0.2, "normale": 0.5, "humide": 0.8}
SAISON = 2026                                     # la seule saison projetée (septembre 2026 → août 2027)

# = params.yaml nasa_power.stations / nasa_power_tensift.stations, m1.facteurs, m4 (vérifié par tests/test_api.py)
POINTS_M1 = {"ybt": (29.8026, -9.4464), "agadir": (30.42, -9.58), "talaint": (29.5214, -9.6942),
             "ait_melloul": (30.3602, -9.4906)}
ALTITUDE_M1 = {"ybt": 250, "agadir": 30, "talaint": 500, "ait_melloul": 40}
POINTS_M4 = {"yacoub_el_mansour": (31.14, -8.13), "lalla_takerkoust": (31.36, -8.13),
             "sidi_m_ben_slimane": (31.3, -8.6), "abou_el_abbass_sebti": (31.1, -8.85),
             "moulay_abderrahmane": (31.4, -9.45)}
DATES_M1 = ["11-01", "12-01", "01-01", "02-01", "03-01"]
MOIS_M4 = [9, 10, 11, 12, 1, 2, 3, 4, 5, 6, 7, 8]
FENETRE_RECENTE_J, SEUIL_GRAND_MM3, HORIZON_J = 30, 40, 7
_live: dict = {}
_etalonnage: dict[int, dict] = {}


def dossier_brut() -> Path:
    """data/raw, à côté des tables de facteurs (API_DONNEES = …/data/processed)."""
    return Path(os.getenv("API_DONNEES_BRUTES") or Path(os.getenv("API_DONNEES", "data/processed")).parent / "raw")


def date_de(saison: int, mmjj: str) -> dt.date:
    m, j = map(int, mmjj.split("-"))
    return dt.date(saison + (m < 9), m, j)


def fin_du_mois(saison: int, mois: int) -> dt.date:
    debut = pd.Timestamp(saison + (mois < 9), mois, 1)
    return (debut + pd.offsets.MonthEnd(0)).date()


# --- météo : historique + NASA POWER en direct ---------------------------------------------------------------------
@lru_cache(maxsize=4)
def historique(sous_dossier: str, points: tuple[str, ...]) -> dict[str, pd.DataFrame]:
    d = dossier_brut() / sous_dossier
    return {p: pd.read_csv(d / f"{p}.csv", parse_dates=["date"]).set_index("date")[PARAMETRES] for p in points}


def _nasa_point(lat: float, lon: float, debut: dt.date, fin: dt.date) -> pd.DataFrame:
    url = (f"{URL_NASA}?parameters={','.join(PARAMETRES)}&community=AG&latitude={lat}&longitude={lon}"
           f"&start={debut:%Y%m%d}&end={fin:%Y%m%d}&format=JSON")
    with urllib.request.urlopen(url, timeout=float(os.getenv("API_NASA_DELAI_S", "15"))) as r:
        par = json.load(r)["properties"]["parameter"]
    df = pd.DataFrame({p: pd.Series(par[p], dtype=float) for p in PARAMETRES})
    df.index = pd.to_datetime(df.index, format="%Y%m%d")
    return df.where(df > -900)                  # -999 : jour pas encore traité par la NASA


def meteo_observee(sous_dossier: str, points: dict[str, tuple[float, float]],
                   aujourdhui: dt.date) -> tuple[dict[str, pd.DataFrame], str]:
    """Historique de chaque point, prolongé par NASA POWER jusqu'à hier, coupé au dernier jour où la pluie est connue
    PARTOUT (même fin pour tous les points). Le téléchargement est gardé en mémoire pour la journée."""
    histo = historique(sous_dossier, tuple(points))
    debut = min(h.index.max() for h in histo.values()).date() + dt.timedelta(days=1)
    fin = aujourdhui - dt.timedelta(days=1)
    source, extra = "historique NASA POWER", {}
    if fin >= debut and os.getenv("API_NASA_POWER", "1") != "0":
        cle = (sous_dossier, aujourdhui)
        if cle not in _live:
            try:
                with ThreadPoolExecutor(len(points)) as ex:
                    res = dict(zip(points, ex.map(lambda p: _nasa_point(*points[p], debut, fin), points)))
            except Exception as e:  # noqa: BLE001 — réseau, quota, format : on continue avec l'historique seul
                log.warning("NASA POWER indisponible (%s) : la suite vient de l'année analogue", e)
                res = {}
            for k in [k for k in _live if k[0] == sous_dossier]:
                del _live[k]
            _live[cle] = res
        extra = _live[cle]
        if extra:
            source = "NASA POWER (historique + direct)"
    meteo = {p: pd.concat([h, extra[p]]) if p in extra else h for p, h in histo.items()}
    meteo = {p: m[~m.index.duplicated(keep="last")].sort_index() for p, m in meteo.items()}
    fin_commune = min(m.PRECTOTCORR.dropna().index.max() for m in meteo.values())
    return {p: m[m.index <= fin_commune] for p, m in meteo.items()}, source


def completer(meteo: dict[str, pd.DataFrame], histo: dict[str, pd.DataFrame], jusqu_au: dt.date,
              scenario: str) -> tuple[dict[str, pd.DataFrame], int | None]:
    """Jours après la fin de l'observation et jusqu'à `jusqu_au` : copiés d'une année analogue (même calendrier).
    Renvoie la météo complète et la saison analogue (année de septembre ; None si rien n'était à compléter)."""
    derniere = min(m.index.max() for m in meteo.values())
    manque = pd.date_range(derniere + pd.Timedelta(days=1), pd.Timestamp(jusqu_au), freq="D")
    if manque.empty:
        return meteo, None
    fin_histo = min(h.PRECTOTCORR.dropna().index.max() for h in histo.values())
    debut_histo = max(h.index.min() for h in histo.values())
    candidats = []
    for k in range(1, 80):                                         # k années en arrière
        jours = manque - pd.DateOffset(years=k)
        if jours.min() < debut_histo:
            break
        if jours.max() > fin_histo:
            continue
        pluie = np.mean([h.PRECTOTCORR.reindex(jours).sum(min_count=len(jours) * 9 // 10) for h in histo.values()])
        if np.isfinite(pluie):
            candidats.append((pluie, k))
    if not candidats:
        raise ValueError("aucune année analogue complète dans l'historique NASA POWER")
    candidats.sort()
    _, k = candidats[round(SCENARIOS[scenario] * (len(candidats) - 1))]
    jours = manque - pd.DateOffset(years=k)
    out = {}
    for p, m in meteo.items():
        ajout = histo[p][~histo[p].index.duplicated()].reindex(jours).interpolate(limit_direction="both")
        ajout.index = manque
        out[p] = pd.concat([m, ajout])
    return out, int(manque[0].year - k - (manque[0].month < 9))


# --- M1 : saison de pluie ------------------------------------------------------------------------------------------
def etalonnage_m1(m1: pd.DataFrame) -> dict[str, dict]:
    """Par station : facteur pluie sol ÷ NASA, seuil NASA d'un « jour de pluie », normales (saisons d'entraînement
    complètes, par date de décision, comme src/features/m1.py). Calculé une fois par table."""
    if id(m1) in _etalonnage:
        return _etalonnage[id(m1)]
    ref = m1[(m1.jeu.astype(str) == "train") & m1.complete.fillna(False).astype(bool)]
    histo = historique("nasa_power", tuple(POINTS_M1))
    seuils = np.arange(0.5, 8.01, 0.25)

    def ecarts(g: pd.DataFrame, st: str) -> np.ndarray:
        """Jours ≥ seuil NASA − jours de pluie au sol, pour chaque ligne et chaque seuil candidat."""
        pluie = histo[st].PRECTOTCORR
        out = []
        for _, r in g.iterrows():
            lim = pd.Timestamp(date_de(int(r.saison), r.date_decision))
            w = pluie[pd.Timestamp(int(r.saison), 9, 1): lim - pd.Timedelta(days=1)].to_numpy()
            out.append([(w >= s).sum() - r.nb_jours_pluie for s in seuils])
        return np.array(out).reshape(-1, len(seuils))

    par_station = {st: ref[ref.station.astype(str) == st] for st in POINTS_M1}
    e_st = {st: ecarts(g, st) for st, g in par_station.items()}
    e_tous = np.vstack(list(e_st.values()))
    seuil_tous = float(seuils[np.abs(e_tous.mean(0)).argmin()]) if len(e_tous) else 1.0
    facteur_tous = float(ref.cumul_mm.sum() / ref.cumul_nasa_mm.sum()) if len(ref) else 1.0
    res = {}
    for st, g in par_station.items():
        normales = g.groupby("date_decision").agg(cumul=("cumul_mm", "mean"), jours=("nb_jours_pluie", "mean"),
                                                  nasa=("cumul_nasa_mm", "mean"))
        res[st] = {"facteur": float(g.cumul_mm.sum() / g.cumul_nasa_mm.sum()) if len(g) else facteur_tous,
                   "seuil_mm": float(seuils[np.abs(e_st[st].mean(0)).argmin()]) if len(g) else seuil_tous,
                   "normales": normales.to_dict("index")}
    _etalonnage.clear()
    _etalonnage[id(m1)] = res
    return res


def facteurs_m1(meteo: pd.DataFrame, station: str, saison: int, mmjj: str, etal: dict) -> dict:
    """Une ligne de facteurs M1 (mêmes définitions que src/features/m1.py) à partir de la météo NASA journalière."""
    lim = pd.Timestamp(date_de(saison, mmjj))
    j = meteo[(meteo.index >= pd.Timestamp(saison, 9, 1)) & (meteo.index < lim)]
    e = etal[station]
    sol = j.PRECTOTCORR * e["facteur"]
    pluvieux = j.PRECTOTCORR >= e["seuil_mm"]
    recent = j.index >= lim - pd.Timedelta(days=FENETRE_RECENTE_J)
    et0 = float(et0_fao56(j, POINTS_M1[station][0], ALTITUDE_M1[station]).sum())
    derniere = j.index[pluvieux].max() if pluvieux.any() else j.index.min()
    n = e["normales"].get(mmjj, {})
    cumul, nb, nasa = float(sol.sum()), int(pluvieux.sum()), float(j.PRECTOTCORR.sum())
    return {"station": station, "saison": saison, "date_decision": mmjj, "mois_saison": (lim.month - 9) % 12,
            "cumul_mm": cumul, "part_manquante": 0.0, "pluie_recente_mm": float(sol[recent].sum()),
            "nb_jours_pluie": nb, "max_jour_mm": float(sol.max()), "cumul_nasa_mm": nasa, "et0_mm": et0,
            "t2m_moy": float(j.T2M.mean()), "rh2m_moy": float(j.RH2M.mean()),
            "jours_depuis_pluie": int((lim - derniere).days), "bilan_mm": cumul - et0,
            "ratio_normale": cumul / n["cumul"] if n.get("cumul") else np.nan,
            "ecart_jours_pluie": nb - n["jours"] if n.get("jours") is not None else np.nan,
            "ratio_nasa_normale": nasa / n["nasa"] if n.get("nasa") else np.nan}


def lignes_m1(m1: pd.DataFrame, station: str, mmjj: str, aujourdhui: dt.date) -> dict:
    """Facteurs M1 de la saison 2026-2027 à la date de décision : un par scénario (ou un seul « observe »)."""
    etal = etalonnage_m1(m1)
    meteo, source = meteo_observee("nasa_power", POINTS_M1, aujourdhui)
    histo = historique("nasa_power", tuple(POINTS_M1))
    veille = date_de(SAISON, mmjj) - dt.timedelta(days=1)
    debut = dt.date(SAISON, 9, 1)
    vu = meteo[station].index.max().date()
    observe_jusqu = min(vu, veille) if vu >= debut else None
    obs = meteo[station].PRECTOTCORR[pd.Timestamp(debut):pd.Timestamp(veille)]
    noms = ["observe"] if vu >= veille else list(SCENARIOS)
    lignes, analogues = [], {}
    for nom in noms:
        complet, annee = (meteo, None) if nom == "observe" else completer(meteo, histo, veille, nom)
        lignes.append(facteurs_m1(complet[station], station, SAISON, mmjj, etal))
        analogues[nom] = annee
    a_date = etal[station]["normales"].get(mmjj, {}).get("nasa")
    return {"lignes": pd.DataFrame(lignes), "scenarios": noms, "analogues": analogues,
            "climat": {"source": source, "observe_jusqu_au": observe_jusqu,
                       "pluie_observee_mm": round(float(obs.sum()), 1) if observe_jusqu else None,
                       "pluie_normale_a_date_mm": round(float(a_date), 1) if a_date else None},
            "etalonnage": {"facteur_sol_nasa": round(etal[station]["facteur"], 3),
                           "seuil_jour_pluie_nasa_mm": etal[station]["seuil_mm"]}}


# --- M4 : réserve des barrages -------------------------------------------------------------------------------------
def climat_barrage(meteo: pd.DataFrame, lat: float) -> pd.DataFrame:
    """Comme src/features/m4.py : ET0 de Hargreaves (températures seules)."""
    ra = rayonnement_extraterrestre(lat, pd.DatetimeIndex(meteo.index).day_of_year)
    et0 = (0.0023 * 0.408 * ra * (meteo.T2M + 17.8) * np.sqrt((meteo.T2M_MAX - meteo.T2M_MIN).clip(lower=0))).clip(0)
    return pd.DataFrame({"pluie": meteo.PRECTOTCORR, "et0": et0, "t2m": meteo.T2M}, index=meteo.index)


def reserves_reelles(m4: pd.DataFrame, barrage: str) -> pd.Series:
    """Réserves réelles journalières (Mm³) : reserve_j des lignes, et reserve_j7 pour les 7 derniers jours."""
    t = m4[m4.barrage.astype(str) == barrage].sort_values("date")
    d = pd.to_datetime(t.date)
    r = pd.concat([pd.Series(t.reserve_j.to_numpy(), index=d),
                   pd.Series(t.reserve_j7.to_numpy(), index=d + pd.Timedelta(days=HORIZON_J))])
    return r[~r.index.duplicated()].sort_index().dropna()


def projeter_m4(predire, m4: pd.DataFrame, barrage: str, cible: dt.date, aujourdhui: dt.date) -> dict:
    """Réserve du barrage à la date cible, par scénario : prévisions M4 enchaînées de 7 en 7 jours.
    `predire(X)` = le champion M4 (colonnes reserve_j7, reserve_bas, reserve_haut)."""
    reel = reserves_reelles(m4, barrage)
    cap = float(m4[m4.barrage.astype(str) == barrage].capacite_mm3.iloc[-1])
    d0 = reel.index.max()
    meteo, source = meteo_observee("nasa_power_tensift", POINTS_M4, aujourdhui)
    histo = historique("nasa_power_tensift", tuple(POINTS_M4))
    groupe = "grand" if cap >= SEUIL_GRAND_MM3 else "petit"
    base = {"barrage": barrage, "groupe": groupe, "capacite_mm3": round(cap, 2), "date_cible": cible,
            "derniere_reserve": {"date": d0.date(), "reserve_mm3": round(float(reel.iloc[-1]), 3)},
            "climat": {"source": source, "observe_jusqu_au": meteo[barrage].index.max().date()}}
    cible_ts = pd.Timestamp(cible)

    def point(i, v) -> dict:
        return {"date": i.date() if hasattr(i, "date") else i, "reserve_mm3": round(float(v), 3)}

    if cible_ts <= d0:                                   # mois déjà publié par data.gov.ma : la réserve réelle
        r = reel[reel.index <= cible_ts]
        v = float(r.iloc[-1])
        return {**base, "scenarios": [{
            "scenario": "observe", "annee_analogue": None, "pluie_mm": None, "reserve_mm3": round(v, 3),
            "fourchette_mm3": {"bas": round(v, 3), "haut": round(v, 3)}, "taux_remplissage_pct": round(100 * v / cap, 1),
            "trajectoire": [point(i, x) for i, x in r.iloc[::-7].iloc[::-1].items()]}]}

    pas = -(-(cible_ts - d0).days // HORIZON_J)                 # le dernier pas part de d0 + 7 × (pas − 1)
    fin_climat = (d0 + pd.Timedelta(days=HORIZON_J * (pas - 1))).date()
    noms = ["observe"] if base["climat"]["observe_jusqu_au"] >= fin_climat else list(SCENARIOS)
    etats = {}
    for nom in noms:
        complet, annee = (meteo, None) if nom == "observe" else completer(meteo, histo, fin_climat, nom)
        c = climat_barrage(complet[barrage], POINTS_M4[barrage][0])
        cumuls = pd.DataFrame({"pluie_nasa_7j": c.pluie.rolling(7).sum(), "pluie_nasa_30j": c.pluie.rolling(30).sum(),
                               "et0_7j": c.et0.rolling(7).sum(), "bilan_30j": (c.pluie - c.et0).rolling(30).sum(),
                               "t2m_j": c.t2m})
        etats[nom] = {"annee": annee, "cumuls": cumuls, "pluie": c.pluie, "serie": reel.copy(), "v_bas": 0.0,
                      "v_haut": 0.0}
    j = d0
    while j < cible_ts:
        lignes = []
        for e in etats.values():
            s = e["serie"].reindex(pd.date_range(e["serie"].index.min(), j, freq="D")).interpolate()
            r = float(s.iloc[-1])
            # Élan (variations passées) : le réel au 1er pas ; ensuite zéro, sinon la hausse prévue d'un pas est lue
            # par le pas suivant comme une crue en cours et la réserve s'emballe jusqu'au plein (constaté).
            elan = {f"variation_{n}j": r - float(s.get(j - pd.Timedelta(days=n), r)) if j == d0 else 0.0
                    for n in (1, 3, 7)}
            lignes.append({"barrage": barrage, "groupe": groupe, "capacite_mm3": cap, "reserve_j": r,
                           "taux_j": 100 * r / cap, **elan, "mois": j.month, **e["cumuls"].loc[j].to_dict()})
        p = predire(pd.DataFrame(lignes))
        for e, (_, q) in zip(etats.values(), p.iterrows()):
            e["v_bas"] += max(float(q.reserve_j7 - q.reserve_bas), 0.0) ** 2
            e["v_haut"] += max(float(q.reserve_haut - q.reserve_j7), 0.0) ** 2
            e["serie"] = pd.concat([e["serie"], pd.Series([float(np.clip(q.reserve_j7, 0, cap))],
                                                          index=[j + pd.Timedelta(days=HORIZON_J)])])
        j += pd.Timedelta(days=HORIZON_J)

    scenarios = []
    for nom, e in etats.items():
        s = e["serie"].reindex(pd.date_range(e["serie"].index.min(), e["serie"].index.max(), freq="D")).interpolate()
        v = float(s.loc[cible_ts])
        traj = [point(i, x) for i, x in s[(s.index >= d0) & (s.index < cible_ts)].iloc[::7].items()]
        pluie = e["pluie"][(e["pluie"].index > d0) & (e["pluie"].index <= cible_ts)]
        scenarios.append({"scenario": nom, "annee_analogue": e["annee"], "pluie_mm": round(float(pluie.sum()), 1),
                          "reserve_mm3": round(v, 3),
                          "fourchette_mm3": {"bas": round(max(v - e["v_bas"] ** 0.5, 0.0), 3),
                                             "haut": round(min(v + e["v_haut"] ** 0.5, cap), 3)},
                          "taux_remplissage_pct": round(100 * v / cap, 1),
                          "trajectoire": [*traj, point(cible, v)]})
    return {**base, "scenarios": scenarios}
