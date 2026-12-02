"""Tests du parseur de grilles « jour × mois » sur des fichiers synthétiques (aucune vraie donnée)."""
import math

import openpyxl
import pytest

from src.parse.grilles import GrilleIllisible, convertir, est_synthese, lire_grille

MOIS = ["Sep", "Oct", "Nov", "Déc", "Jan", "Fév", "Mar", "Avr", "Mai", "Juin", "Juil", "Aoû"]


def ecrire_grille(chemin, saison="2015/2016", valeurs=None, entete_ligne=5, col=1, totaux=None):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.cell(row=2, column=13, value="Année hydrologique:")
    ws.cell(row=2, column=14, value=saison)
    r0 = entete_ligne + 1
    ws.cell(row=r0, column=col + 1, value="Jour")
    for k, m in enumerate(MOIS):
        ws.cell(row=r0, column=col + 2 + k, value=m)
    for jour in range(1, 32):
        ws.cell(row=r0 + jour, column=col + 1, value=jour)
        for k in range(12):
            v = (valeurs or {}).get((jour, k), 0)
            ws.cell(row=r0 + jour, column=col + 2 + k, value=v)
    if totaux:
        for k, v in enumerate(totaux):
            ws.cell(row=r0 + 32, column=col + 2 + k, value=v)
    wb.save(chemin)
    return chemin


@pytest.mark.parametrize("cellule,attendu", [
    (4.3, (4.3, "mesure")), (0, (0.0, "mesure")), ("T", (0.0, "trace")), (" t ", (0.0, "trace")),
    ("TR", (0.0, "trace")), ("G", (0.0, "trace")), ("2,5", (2.5, "mesure")),
])
def test_convertir_valeurs(cellule, attendu):
    assert convertir(cellule) == attendu


@pytest.mark.parametrize("cellule", [None, "M", "?", "#####", "..2", ""])
def test_convertir_manquantes(cellule):
    valeur, qualite = convertir(cellule)
    assert math.isnan(valeur) and qualite == "manquante"


def test_saison_et_dates(tmp_path):
    g = lire_grille(ecrire_grille(tmp_path / "x.xlsx", valeurs={(5, 0): 12.5, (1, 4): "T"}))
    assert g.saison == 2015
    j = g.jours.set_index("date")
    assert j.loc["2015-09-05", "valeur"] == 12.5          # septembre → année de début
    assert j.loc["2016-01-01", "qualite"] == "trace"      # janvier → année suivante
    assert j.index.min().strftime("%Y-%m-%d") == "2015-09-01"
    assert j.index.max().strftime("%Y-%m-%d") == "2016-08-31"


def test_dates_impossibles_supprimees(tmp_path):
    g = lire_grille(ecrire_grille(tmp_path / "x.xlsx", saison="2014/2015"))
    dates = set(g.jours.date.dt.strftime("%m-%d"))
    assert "02-29" not in dates and "02-30" not in dates and "04-31" not in dates
    assert len(g.jours) == 365


def test_annee_bissextile(tmp_path):
    g = lire_grille(ecrire_grille(tmp_path / "x.xlsx", saison="2015/2016"))
    assert len(g.jours) == 366


def test_entete_decalee_et_format_debits(tmp_path):
    g = lire_grille(ecrire_grille(tmp_path / "x.xlsx", saison="1993- 1994", entete_ligne=7, col=0))
    assert g.saison == 1993 and len(g.jours) == 365


def test_totaux_lus(tmp_path):
    totaux = [float(k) for k in range(12)]
    g = lire_grille(ecrire_grille(tmp_path / "x.xlsx", totaux=totaux))
    assert g.totaux[9] == 0.0 and g.totaux[8] == 11.0


def test_fichier_sans_entete(tmp_path):
    wb = openpyxl.Workbook()
    wb.active["A1"] = "rien"
    wb.save(tmp_path / "vide.xlsx")
    with pytest.raises(GrilleIllisible):
        lire_grille(tmp_path / "vide.xlsx")


def test_fichiers_de_synthese_reperes(tmp_path):
    assert est_synthese(tmp_path / "Pj_ait_melloul_6235___precip__2f3f3f15.xlsx")
    assert not est_synthese(tmp_path / "Pj._Talaint_37591___Talaint-2015__ba8e8e43.xlsx")
