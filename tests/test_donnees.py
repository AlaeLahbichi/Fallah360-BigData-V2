"""Tests de qualité sur les vraies données parsées (ignorés si `make data` n'a pas encore tourné)."""
from pathlib import Path

import pandas as pd
import pytest

INTERIM = Path(__file__).resolve().parents[1] / "data" / "interim"
pytestmark = pytest.mark.skipif(not (INTERIM / "pluie.parquet").exists(), reason="données absentes : lancer make data")


@pytest.fixture(scope="module")
def pluie():
    return pd.read_parquet(INTERIM / "pluie.parquet")


@pytest.fixture(scope="module")
def debit():
    return pd.read_parquet(INTERIM / "debit.parquet")


def test_pas_de_doublons(pluie, debit):
    assert not pluie.duplicated(["station", "date"]).any()
    assert not debit.duplicated(["station", "date"]).any()


def test_valeurs_positives(pluie, debit):
    assert (pluie.pluie_mm.dropna() >= 0).all()
    assert (debit.debit_m3s.dropna() >= 0).all()


def test_pluie_journaliere_plausible(pluie):
    # Record journalier au Maroc de l'ordre de 200-300 mm : au-delà, c'est une erreur de saisie
    assert pluie.pluie_mm.max() < 400


def test_dates_dans_la_saison(pluie, debit):
    for df in (pluie, debit):
        debut_saison = df.date.dt.year - (df.date.dt.month < 9)
        assert (debut_saison == df.saison).all()


def test_stations_attendues(pluie, debit):
    assert set(pluie.station) == {"ybt", "agadir", "talaint", "ait_melloul"}
    assert set(debit.station) == {"ait_melloul", "talaint"}


def test_totaux_identiques_aux_fichiers():
    c = pd.read_csv(INTERIM / "controle_totaux.csv")
    p = c[c.variable == "pluie"]
    assert len(p) > 1000 and (p.ecart < 0.05).all()
    d = c[c.variable == "debit"]
    assert (d.ecart <= 0.05 * d.fichier.abs() + 0.05).all()   # arrondis des moyennes : 5 % au plus
