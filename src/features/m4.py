"""Facteurs de M4 (réserve des barrages à J+7) : un réservoir SIMULÉ pour apprendre, les barrages RÉELS du Tensift
pour choisir et rendre compte.

Pourquoi simuler : data.gov.ma ne publie que 3 mois de réserves journalières (août, septembre, octobre 2026) pour
5 barrages du bassin du Tensift, en pleine saison sèche. Trop peu pour apprendre. La feuille de route (phase 4,
étape 5) prévoit donc un réservoir simulé par un bilan d'eau :

    réserve(J+1) = réserve(J) + apports − prélèvements − évaporation      (bornée entre 0 et la capacité)

  apports        débit journalier du Souss à Aït Melloul (1981 → 2024), mis à l'échelle : en moyenne
                 apport_annuel_rel × capacité par an, et au moins couverture_demande × la demande annuelle
                 (prélèvements + évaporation) : un barrage est dimensionné pour ce qu'on lui demande
                 (crues rares et fortes, beaucoup de jours à zéro)
  évaporation    coef_evaporation_lac × ET0 (NASA POWER au barrage) × surface du lac ; la surface suit
                 réserve^(2/3), lac plein = capacité ÷ profondeur moyenne
  prélèvements   base × profil du mois × variations de gestion (bruit log-normal corrélé d'un jour à l'autre),
                 réduits en proportion sous seuil_economie_rel de remplissage (restrictions de sécheresse) ; la base est CALÉE sur août 2026 réel (baisse
                 observée − évaporation), jamais sur septembre ou octobre.

Chaque barrage simulé garde sa vraie capacité et son climat NASA POWER. ET0 : formule de Hargreaves (températures
seules) partout, car NASA POWER n'a pas encore le rayonnement des derniers mois : la même formule pour les données
simulées et réelles, donc pas de décalage entre entraînement et validation.

Une ligne = un barrage × un jour J. Facteurs connus le jour J :
  barrage, groupe                  catégories (groupe : grand ≥ seuil_grand_mm3, petit sinon)
  capacite_mm3, reserve_j, taux_j  capacité normale, réserve du jour (Mm³) et taux de remplissage (%)
  variation_1j / _3j / _7j         réserve(J) − réserve(J−1 / J−3 / J−7)
  mois                             mois de J (1 → 12)
  pluie_nasa_7j / _30j             pluie NASA POWER des 7 / 30 derniers jours au barrage
  et0_7j, bilan_30j                ET0 des 7 derniers jours ; pluie − ET0 sur 30 jours
  t2m_j                            température du jour
Cible : variation_future_7j = réserve(J+7) − réserve(J) (Mm³). La réserve prévue = reserve_j + cible.

Jeux : simulé → train ; réel : J et J+7 dans le même mois (août → train, septembre → validation, octobre → test).

Sorties : data/processed/m4_features.parquet, data/processed/m4_simulation.parquet (réserves simulées)
          orange/donnees/m4_complet.tab (colonne « jeu » : Orange fait le découpage)
Usage   : python -m src.features.m4
"""
from __future__ import annotations

import argparse
import logging
import re
import unicodedata
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from src.features.et0 import rayonnement_extraterrestre

log = logging.getLogger("features.m4")
CIBLE = "variation_future_7j"
MOIS = {"janv": 1, "fev": 2, "mars": 3, "avr": 4, "mai": 5, "juin": 6, "juil": 7, "aout": 8, "sept": 9,
        "oct": 10, "nov": 11, "dec": 12}


# ---------------------------------------------------------------- réserves réelles (data.gov.ma)

def _sans_accent(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()


def mois_du_fichier(nom: str) -> tuple[int, int]:
    n = _sans_accent(nom)
    annee = int(re.search(r"20\d\d", n).group())
    for cle, m in sorted(MOIS.items(), key=lambda x: -len(x[0])):
        if re.search(rf"[_\W]{cle}", n):
            return annee, m
    raise ValueError(f"mois introuvable dans {nom}")


def lire_fichier_barrages(chemin: Path, noms: dict[str, str]) -> pd.DataFrame:
    """Un fichier mensuel : ligne 0 = noms des barrages (une colonne sur deux), ligne « CAPACITÉ », ligne « JOUR »,
    puis un jour par ligne (réserve en Mm³, taux en %). La mise en page varie un peu d'un mois à l'autre."""
    brut = pd.read_excel(chemin, header=None)
    col0 = brut[0].astype(str).str.strip().str.upper()
    i_cap = col0[col0.str.startswith("CAPACIT")].index[0]
    i_jour = col0[col0 == "JOUR"].index[0]
    annee, mois = mois_du_fichier(chemin.name)
    lignes = []
    for c in range(1, brut.shape[1], 2):
        nom = str(brut.iat[0, c]).strip()
        if nom not in noms:
            raise ValueError(f"barrage inconnu « {nom} » dans {chemin.name} : l'ajouter à m4.noms")
        cap = float(brut.iat[i_cap, c])
        for i in range(i_jour + 1, len(brut)):
            jour = pd.to_numeric(brut.iat[i, 0], errors="coerce")
            res = pd.to_numeric(brut.iat[i, c], errors="coerce")
            if pd.notna(jour) and 1 <= jour <= 31 and pd.notna(res):
                lignes.append({"barrage": noms[nom], "date": pd.Timestamp(annee, mois, int(jour)),
                               "reserve_mm3": float(res), "capacite_mm3": cap})
    return pd.DataFrame(lignes)


def lire_barrages(dossier: str, noms: dict[str, str]) -> pd.DataFrame:
    f = pd.concat([lire_fichier_barrages(p, noms) for p in sorted(Path(dossier).glob("*.xls*"))])
    return f.drop_duplicates(["barrage", "date"], keep="last").sort_values(["barrage", "date"]).reset_index(drop=True)


# ---------------------------------------------------------------- climat aux barrages (NASA POWER)

def et0_hargreaves(meteo: pd.DataFrame, lat: float) -> pd.Series:
    """ET0 (mm/jour), FAO-56 équation 52 : températures seules."""
    ra = rayonnement_extraterrestre(lat, pd.DatetimeIndex(meteo.index).day_of_year)
    t = meteo.T2M
    return (0.0023 * 0.408 * ra * (t + 17.8) * np.sqrt((meteo.T2M_MAX - meteo.T2M_MIN).clip(lower=0))).clip(lower=0)


def climat_barrages(conf_nasa: dict) -> dict[str, pd.DataFrame]:
    out = {}
    for b, c in conf_nasa["stations"].items():
        m = pd.read_csv(Path(conf_nasa["dossier"]) / f"{b}.csv", parse_dates=["date"]).set_index("date")
        out[b] = pd.DataFrame({"pluie": m.PRECTOTCORR, "et0": et0_hargreaves(m, c["lat"]), "t2m": m.T2M})
    return out


# ---------------------------------------------------------------- réservoir simulé

def surface_km2(reserve, capacite: float, profondeur_m: float):
    """Surface du lac : capacité (Mm³) ÷ profondeur (m) = surface pleine (km²), puis ∝ réserve^(2/3)."""
    return capacite / profondeur_m * (np.clip(reserve, 0, None) / capacite) ** (2 / 3)


def evaporation_mm3(et0_mm, reserve, capacite: float, sim: dict):
    # 1 mm sur 1 km² = 1 000 m³ = 0,001 Mm³
    return sim["coef_evaporation_lac"] * et0_mm * surface_km2(reserve, capacite, sim["profondeur_moyenne_m"]) * 1e-3


def caler_prelevements(reel: pd.DataFrame, climat: dict, sim: dict, periode: list[str]) -> pd.Series:
    """Base des prélèvements (Mm³/jour, profil = 1) : baisse moyenne de la réserve en août − évaporation.
    Les apports d'août sont supposés nuls (saison sèche). Plancher : prelevement_min_rel × capacité."""
    debut, fin = pd.Timestamp(periode[0]), pd.Timestamp(periode[1])
    base = {}
    for b, g in reel[(reel.date >= debut) & (reel.date <= fin)].groupby("barrage"):
        g = g.sort_values("date")
        cap = g.capacite_mm3.iat[0]
        jours = (g.date.iat[-1] - g.date.iat[0]).days
        baisse = (g.reserve_mm3.iat[0] - g.reserve_mm3.iat[-1]) / jours
        et0 = climat[b].et0.loc[debut:fin].mean()
        evap = float(evaporation_mm3(et0, g.reserve_mm3.mean(), cap, sim))
        base[b] = max(baisse - evap, sim["prelevement_min_rel"] * cap)
    return pd.Series(base, name="prelevement_base_mm3_j")


def simuler(capacite: float, base: float, apports: pd.Series, climat: pd.DataFrame, sim: dict,
            rng: np.random.Generator) -> pd.Series:
    """Réserve journalière simulée (Mm³) sur les dates des apports."""
    dates = apports.index
    et0 = climat.et0.reindex(dates).interpolate(limit_direction="both").to_numpy()
    a = apports.to_numpy()
    profil = np.asarray(sim["profil_prelevements"])[dates.month - 1]
    phi, s = sim["persistance_bruit"], sim["bruit_prelevements"]
    z = np.empty(len(dates))
    z[0] = rng.standard_normal()
    eps = rng.standard_normal(len(dates))
    for t in range(1, len(dates)):
        z[t] = phi * z[t - 1] + np.sqrt(1 - phi ** 2) * eps[t]
    gestion = np.exp(s * z - s ** 2 / 2)
    r = np.empty(len(dates))
    economie = sim["seuil_economie_rel"]
    res = sim["reserve_initiale_rel"] * capacite
    for t in range(len(dates)):
        prel = base * profil[t] * gestion[t] * min(1.0, res / (economie * capacite))  # on économise en sécheresse
        res = float(np.clip(res + a[t] - prel - evaporation_mm3(et0[t], res, capacite, sim), 0, capacite))
        r[t] = res
    return pd.Series(r, index=dates, name="reserve_mm3")


def apports_relatifs(debit: pd.DataFrame, station: str, debut: str) -> pd.Series:
    """Forme des apports : débit journalier ÷ débit moyen (moyenne 1). Jours manquants = 0."""
    q = debit[debit.station == station].set_index("date").debit_m3s.sort_index()
    q = q[q.index >= pd.Timestamp(debut)]
    q = q.reindex(pd.date_range(q.index.min(), q.index.max(), freq="D")).fillna(0)
    return q / q.mean()


def simulation(reel: pd.DataFrame, climat: dict, debit: pd.DataFrame, conf: dict) -> tuple[pd.DataFrame, pd.Series]:
    sim = conf["simulation"]
    base = caler_prelevements(reel, climat, sim, conf["split"]["calage"])
    forme = apports_relatifs(debit, sim["station_apports"], sim["debut"])
    rng = np.random.default_rng(sim["graine"])
    morceaux = []
    for b, cap in reel.groupby("barrage").capacite_mm3.first().items():
        demande = (base[b] * np.mean(sim["profil_prelevements"]) * 365.25
                   + float(evaporation_mm3(climat[b].et0.mean(), 0.5 * cap, cap, sim)) * 365.25)
        annuel = max(sim["apport_annuel_rel"] * cap, sim["couverture_demande"] * demande)
        apports = forme * annuel / 365.25
        r = simuler(cap, base[b], apports, climat[b], sim, rng)
        morceaux.append(pd.DataFrame({"barrage": b, "date": r.index, "reserve_mm3": r.to_numpy(),
                                      "capacite_mm3": cap}))
    return pd.concat(morceaux, ignore_index=True), base


# ---------------------------------------------------------------- facteurs

def facteurs_barrage(g: pd.DataFrame, climat: pd.DataFrame, horizon: int) -> pd.DataFrame:
    """Facteurs d'un barrage sur une série journalière continue (index = date)."""
    g = g.set_index("date").sort_index()
    g = g.reindex(pd.date_range(g.index.min(), g.index.max(), freq="D"))
    r = g.reserve_mm3
    # cumuls climatiques sur la série NASA complète (les 30 jours avant le 1er août réel sont connus)
    c = pd.DataFrame({"pluie_nasa_7j": climat.pluie.rolling(7).sum(), "pluie_nasa_30j": climat.pluie.rolling(30).sum(),
                      "et0_7j": climat.et0.rolling(7).sum(), "bilan_30j": (climat.pluie - climat.et0).rolling(30).sum(),
                      "t2m_j": climat.t2m}).reindex(g.index)
    cap = g.capacite_mm3.ffill().bfill()
    return pd.DataFrame({
        "capacite_mm3": cap, "reserve_j": r, "taux_j": 100 * r / cap,
        "variation_1j": r - r.shift(1), "variation_3j": r - r.shift(3), "variation_7j": r - r.shift(7),
        "mois": g.index.month, **{k: c[k] for k in c},
        CIBLE: r.shift(-horizon) - r, "reserve_j7": r.shift(-horizon),
    }, index=g.index).rename_axis("date").reset_index()


def jeu_reel(dates: pd.Series, split: dict, horizon: int) -> pd.Series:
    """Jeu d'une ligne réelle : J et J+7 dans la même période ; sinon vide (ligne écartée)."""
    jeu = pd.Series(np.nan, index=dates.index, dtype=object)
    for nom, (d, f) in [("train", split["calage"]), ("validation", split["validation"]), ("test", split["test"])]:
        dedans = (dates >= pd.Timestamp(d)) & (dates + pd.Timedelta(days=horizon) <= pd.Timestamp(f))
        jeu[dedans] = nom
    return jeu


def construire(reel: pd.DataFrame, simule: pd.DataFrame, climat: dict, conf: dict) -> pd.DataFrame:
    h = conf["horizon_j"]
    morceaux = []
    for source, df in [("simule", simule), ("reel", reel)]:
        for b, g in df.groupby("barrage"):
            f = facteurs_barrage(g[["date", "reserve_mm3", "capacite_mm3"]], climat[b], h).assign(
                barrage=b, source=source)
            morceaux.append(f)
    f = pd.concat(morceaux, ignore_index=True)
    f["jeu"] = np.where(f.source == "simule", "train", None)
    reels = f.source == "reel"
    f.loc[reels, "jeu"] = jeu_reel(f.loc[reels, "date"], conf["split"], h)
    utiles = conf["facteurs"]["utilises"]
    numeriques = [c for c in utiles if c not in conf["facteurs"]["categoriels"] and c != "groupe"]
    f = f.dropna(subset=["jeu", CIBLE, *numeriques]).copy()
    f["groupe"] = np.where(f.capacite_mm3 >= conf["seuil_grand_mm3"], "grand", "petit")
    f["annee"] = f.date.dt.year
    return f.sort_values(["source", "barrage", "date"], ascending=[False, True, True]).reset_index(drop=True)


# ---------------------------------------------------------------- Orange

def colonnes_orange(conf: dict, f: pd.DataFrame) -> list[tuple[str, str, str]]:
    cats = conf["facteurs"]["categoriels"]
    cols = [(c, " ".join(sorted(f[c].unique())), "") if c in cats else (c, "c", "")
            for c in conf["facteurs"]["utilises"]]
    return cols + [(CIBLE, "c", "class"), ("date", "s", "meta"), ("source", "simule reel", "meta"),
                   ("jeu", "train validation test", "meta")]


def ecrire_tab(df: pd.DataFrame, chemin: Path, colonnes) -> None:
    """Fichier .tab d'Orange (3 lignes d'en-tête). Réserves et variations à 3 décimales (de l'ordre de 0,01 Mm³),
    le reste à 1 : le fichier reste sous 10 Mo, taille au-delà de laquelle Orange ne le charge pas tout seul."""
    noms = [c for c, _, _ in colonnes]
    decimales = {c: 3 if c.startswith(("reserve", "variation", "capacite")) else 1 for c in noms}
    with chemin.open("w", encoding="utf-8") as fh:
        for i in range(3):
            fh.write("\t".join(col[i] for col in colonnes) + "\n")
        df[noms].assign(date=df.date.dt.strftime("%Y-%m-%d")).round(decimales).to_csv(
            fh, sep="\t", header=False, index=False, na_rep="?")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--params", default="params.yaml")
    params = yaml.safe_load(Path(ap.parse_args().params).read_text())
    conf = params["m4"]
    reel = lire_barrages(conf["barrages"], conf["noms"])
    climat = climat_barrages(params["nasa_power_tensift"])
    debit = pd.read_parquet(Path(params["parse"]["dossier_sortie"]) / "debit.parquet")
    simule, base = simulation(reel, climat, debit, conf)
    f = construire(reel, simule, climat, conf)

    out = Path("data/processed")
    out.mkdir(parents=True, exist_ok=True)
    f.to_parquet(out / "m4_features.parquet", index=False)
    simule.to_parquet(out / "m4_simulation.parquet", index=False)
    dossier = Path("orange/donnees")
    dossier.mkdir(parents=True, exist_ok=True)
    ecrire_tab(f, dossier / "m4_complet.tab", colonnes_orange(conf, f))

    log.info("réel : %d jours × %d barrages (%s → %s)", reel.date.nunique(), reel.barrage.nunique(),
             reel.date.min().date(), reel.date.max().date())
    log.info("prélèvements calés sur août (Mm³/jour, profil 1) :\n%s", base.round(4).to_string())
    log.info("lignes par jeu et source :\n%s", f.groupby(["jeu", "source"]).size().to_string())
    resume = f.groupby(["source", "jeu"])[CIBLE].agg(["mean", "std", lambda x: x.abs().mean()])
    log.info("variation sur 7 jours (Mm³) : moyenne, écart-type, MAE « réserve inchangée » :\n%s",
             resume.round(3).to_string())
    taux = simule.assign(t=simule.reserve_mm3 / simule.capacite_mm3).groupby("barrage").t.describe()
    log.info("taux de remplissage simulé :\n%s", taux[["mean", "min", "25%", "50%", "max"]].round(2).to_string())


if __name__ == "__main__":
    main()
