"""Étape 3 : lecture des barrages, modèles hydrologiques, et qualité des tables silver (Delta).

Les tests de qualité lisent les vraies tables dans MinIO : ignorés si MinIO ne répond pas (CI) ou si le silver
n'a pas encore été construit (make silver).
"""
from __future__ import annotations

import socket
from datetime import date, datetime
from pathlib import Path

import numpy as np
import openpyxl
import pandas as pd
import pytest
import yaml

from src.parse.barrages import SituationIllisible, lire_situation, mois_du_texte
from src.spark import hydrologie as h

PARAMS = yaml.safe_load(Path("params.yaml").read_text(encoding="utf-8"))
CONF_BARRAGES = PARAMS["silver"]["barrages"]


# --- lecture des fichiers « situation journalière des barrages » ---------------------------------------------------
def classeur_situation(chemin, decalage=0, titre="Nov_2026", date_haut=None):
    """Même structure que les fichiers data.gov.ma, avec `decalage` colonnes vides à gauche."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = titre
    vide = [None] * decalage
    ws.append([*vide, date_haut, " Yacoub El Mansour", None, "Lalla Takerkoust", None])
    ws.append([])
    ws.append([*vide, "CAPACITÉ NORMALE\n(Mm³)", 57.45, None, 50.82, None])
    ws.append([*vide, "JOUR", "RESERVE (Mm3)", "TAUX", "RESERVE (Mm3)", "TAUX"])
    ws.append([*vide, 1, 46.0, 80.07, 39.9, 78.5])
    ws.append([*vide, 2, 45.5, None, 39.0, 76.7])
    ws.append([*vide, 31, 1.0, 1.0, 1.0, 1.0])          # 31 novembre : n'existe pas, ignoré
    wb.save(chemin)
    return chemin


def test_situation_decalee_et_mois_du_titre(tmp_path):
    d = lire_situation(classeur_situation(tmp_path / "x.xlsx", decalage=1))
    assert set(d.nom) == {"Yacoub El Mansour", "Lalla Takerkoust"}
    assert set(d.date) == {date(2026, 11, 1), date(2026, 11, 2)}
    assert d.loc[(d.nom == "Yacoub El Mansour") & (d.date == date(2026, 11, 1)), "reserve_mm3"].item() == 46.0
    # taux absent : recalculé depuis la capacité
    taux = d.loc[(d.nom == "Yacoub El Mansour") & (d.date == date(2026, 11, 2)), "taux_remplissage_pct"].item()
    assert taux == pytest.approx(100 * 45.5 / 57.45)


def test_mois_depuis_la_date_ou_le_nom(tmp_path):
    d = lire_situation(classeur_situation(tmp_path / "x.xlsx", titre="Feuil1", date_haut=datetime(2026, 10, 1)))
    assert d.date.min() == date(2026, 10, 1)
    assert mois_du_texte("data_barrages_tensift_aout_2026") == (2026, 8)
    assert mois_du_texte("Data_Barrages_Tensift_Sept_2026") == (2026, 9)
    assert mois_du_texte("rien") is None


def test_situation_illisible(tmp_path):
    openpyxl.Workbook().save(tmp_path / "vide.xlsx")
    with pytest.raises(SituationIllisible):
        lire_situation(tmp_path / "vide.xlsx")


# --- modèles hydrologiques ----------------------------------------------------------------------------------------
def test_modele_debit_retrouve_une_recession():
    dates = pd.date_range("2000-01-01", periods=3000)
    rng = np.random.default_rng(0)
    pluie = pd.Series(np.where(rng.random(3000) < 0.05, rng.gamma(2, 10, 3000), 0.0), index=dates)
    debit = pd.Series(0.0, index=dates)
    for t in range(1, 3000):           # vrai modèle : log1p(Q) = 0,8 log1p(Q veille) + 0,3 log1p(P)
        debit.iloc[t] = np.expm1(0.8 * np.log1p(debit.iloc[t - 1]) + 0.3 * np.log1p(pluie.iloc[t]))
    coef = h.ajuster_debit(debit, pluie)
    assert coef[h.NOMS_DEBIT.index("log_debit_veille")] == pytest.approx(0.8, abs=0.02)
    sim = h.derouler_debit(coef, pluie[2000:], float(debit.iloc[1999]))
    assert h.nse(debit[2000:], sim) > 0.95
    assert (sim >= 0).all()


def test_bilan_barrage_reste_entre_culot_et_capacite():
    n = 2000
    dates = pd.date_range("2000-01-01", periods=n)
    pluie = np.where(np.arange(n) % 90 == 0, 80.0, 0.0)
    et0 = np.full(n, 5.0)
    bruit = h.bruit_gestion(n, 0.35, 0.9, 1)
    r = h.simuler_reserve(pluie, et0, dates.month.to_numpy(), 50.0, CONF_BARRAGES, 5.0, 0.05, bruit)
    assert r.min() >= CONF_BARRAGES["culot_rel"] * 50.0 - 1e-9
    assert r.max() <= 50.0 + 1e-9
    assert bruit.mean() == pytest.approx(1.0, abs=0.15)


def test_calage_des_prelevements_retrouve_la_baisse():
    dates = pd.date_range("2026-08-01", periods=60)
    reel = pd.DataFrame({"date": dates, "reserve_mm3": 40.0 - 0.1 * np.arange(60)})
    meteo = pd.DataFrame({"pluie_mm": 0.0, "et0_mm": 0.0}, index=dates)       # sans évaporation ni pluie
    base = h.caler_prelevements(reel, meteo, 50.0, CONF_BARRAGES)
    profil = np.asarray(CONF_BARRAGES["profil_prelevements"])
    attendu = 0.1 / profil[dates.month - 1][1:].mean()
    assert base == pytest.approx(attendu, rel=0.1)


# --- qualité des tables silver (vraies données) -------------------------------------------------------------------
def _minio_repond() -> bool:
    try:
        socket.create_connection(("localhost", 9000), timeout=1).close()
        return True
    except OSError:
        return False


@pytest.fixture(scope="module")
def silver():
    if not _minio_repond():
        pytest.skip("MinIO ne répond pas : lancer make services")
    from pyspark.errors import AnalysisException

    from src.spark.session import chemin, session
    spark = session("tests-silver")
    try:
        return {t: spark.read.format("delta").load(chemin("silver", t)).toPandas()
                for t in ("lieux", "meteo", "debits", "barrages")}
    except AnalysisException as e:                       # table absente
        pytest.skip(f"silver absent : lancer make silver ({type(e).__name__})")


def test_memes_colonnes_partout(silver):
    for table in ("meteo", "debits", "barrages"):
        assert {"lieu", "date", "source"} <= set(silver[table].columns)
        assert set(silver[table].source) <= {"reel", "simule"}
    toutes = [c for t in ("meteo", "debits", "barrages") for c in silver[t].columns
              if c not in ("lieu", "date", "source")]
    assert len(toutes) == len(set(toutes)), "une même colonne dans deux tables de mesures"
    for anciens in ("station", "barrage", "PRECTOTCORR", "T2M", "valeur"):
        assert all(anciens not in df.columns for df in silver.values())


def test_une_ligne_par_lieu_date_source(silver):
    for table in ("meteo", "debits", "barrages"):
        assert not silver[table].duplicated(["lieu", "date", "source"]).any(), table


def test_periode_et_valeurs(silver):
    m, d, b = silver["meteo"], silver["debits"], silver["barrages"]
    fin = pd.Timestamp(PARAMS["silver"]["fin"]).date()
    for df in (m, d, b):
        assert df.date.max() <= fin                      # rien au-delà d'aujourd'hui
    assert m.date.min() == pd.Timestamp(PARAMS["silver"]["debut"]).date()
    assert (m.pluie_mm.dropna() >= 0).all() and m.pluie_mm.max() < 400
    assert (d.debit_m3s >= 0).all()
    assert (d.crue == (d.debit_m3s >= PARAMS["silver"]["debits"]["seuil_crue_m3s"])).all()
    assert b.taux_remplissage_pct.between(0, 100.5).all()


def test_regles_de_fusion(silver):
    m = silver["meteo"]
    assert set(m.origine_pluie.dropna()) <= {"sol", "nasa_recalee", "ybt_transposee"}
    avant_nasa = m[m.date < date(1981, 1, 1)]
    assert avant_nasa.meteo_reconstituee.all() and (avant_nasa.source == "simule").all()
    ybt = m[(m.lieu == "ybt") & (m.date < date(2024, 9, 1)) & (m.date >= date(1970, 9, 1))]
    assert (ybt.origine_pluie == "sol").mean() > 0.9       # pluie principale : le pluviomètre au sol
    reel = silver["barrages"].query("source == 'reel'")
    assert reel.date.min() >= date(2026, 8, 1) and len(reel) >= 600
    debits_simules = silver["debits"].query("source == 'simule'")
    assert debits_simules.date.min() > silver["debits"].query("source == 'reel'").date.max()
