"""Lecture des fichiers « Situation journalière des barrages dans le bassin du Tensift » (data.gov.ma).

Un fichier = un mois. La position du tableau change d'un mois à l'autre (novembre 2026 est décalé d'une colonne,
la ligne des noms est parfois au-dessus d'une ligne vide) : on repère donc la cellule « JOUR », puis :
  - la ligne « CAPACITÉ NORMALE (Mm³) » juste au-dessus de « JOUR » ;
  - la ligne des noms de barrages au-dessus de la capacité ;
  - pour chaque barrage, deux colonnes : RESERVE (Mm3) et TAUX DE REMPLISSAGE (%).
Le mois et l'année viennent du titre de la feuille (« Oct_2026 »), de la date écrite dans le tableau, ou du nom
du fichier (« aout_2026 »).
"""
from __future__ import annotations

import io
import re
import unicodedata
from datetime import date, datetime
from pathlib import Path

import openpyxl
import pandas as pd

MOIS = {"janv": 1, "fevr": 2, "mars": 3, "avr": 4, "mai": 5, "juin": 6, "juil": 7, "aout": 8, "sept": 9,
        "oct": 10, "nov": 11, "dec": 12}


class SituationIllisible(ValueError):
    """Le fichier n'a pas la structure attendue."""


def _sans_accents(texte: str) -> str:
    return unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode().lower()


def mois_du_texte(texte: str) -> tuple[int, int] | None:
    """« Oct_2026 », « data_barrages_tensift_aout_2026 » → (2026, 10) ou (2026, 8)."""
    t = _sans_accents(texte)
    annee = re.search(r"(20\d{2})", t)
    for cle, mois in MOIS.items():
        if re.search(rf"(^|[^a-z]){cle}", t) and annee:
            return int(annee.group(1)), mois
    return None


def _cellule(ligne: list, j: int):
    return ligne[j] if 0 <= j < len(ligne) else None


def lire_situation(source: Path | bytes, nom: str | None = None) -> pd.DataFrame:
    """Une ligne par barrage et par jour : nom, date, reserve_mm3, taux_remplissage_pct, capacite_mm3."""
    wb = openpyxl.load_workbook(io.BytesIO(source) if isinstance(source, bytes) else source,
                                read_only=True, data_only=True)
    try:
        feuille = wb[wb.sheetnames[0]]
        titre = feuille.title
        lignes = [list(r) for r in feuille.iter_rows(values_only=True)]
    finally:
        wb.close()

    i0 = j0 = None
    for i, ligne in enumerate(lignes[:15]):
        for j, c in enumerate(ligne):
            if isinstance(c, str) and c.strip().upper() == "JOUR":
                i0, j0 = i, j
                break
        if i0 is not None:
            break
    if i0 is None:
        raise SituationIllisible("cellule « JOUR » introuvable")

    i_cap = next((i for i in range(i0 - 1, -1, -1)
                  if isinstance(_cellule(lignes[i], j0), str) and "CAPACIT" in lignes[i][j0].upper()), None)
    if i_cap is None:
        raise SituationIllisible("ligne « CAPACITÉ NORMALE » introuvable")
    i_noms = next((i for i in range(i_cap - 1, -1, -1)
                   if isinstance(_cellule(lignes[i], j0 + 1), str) and lignes[i][j0 + 1].strip()), None)
    if i_noms is None:
        raise SituationIllisible("ligne des noms de barrages introuvable")

    # mois du fichier : titre de la feuille, sinon une date écrite au-dessus du tableau, sinon le nom du fichier
    periode = mois_du_texte(titre)
    if periode is None:
        dates = [c for ligne in lignes[:i0] for c in ligne if isinstance(c, (datetime, date))]
        periode = (dates[0].year, dates[0].month) if dates else mois_du_texte(nom or Path(str(source)).name)
    if periode is None:
        raise SituationIllisible("mois du fichier introuvable")
    annee, mois = periode

    barrages = []
    for j in range(j0 + 1, len(lignes[i_noms]), 2):
        nom_b, cap = _cellule(lignes[i_noms], j), _cellule(lignes[i_cap], j)
        if isinstance(nom_b, str) and nom_b.strip() and isinstance(cap, (int, float)):
            barrages.append((nom_b.strip(), float(cap), j))

    enregistrements = []
    for ligne in lignes[i0 + 1:]:
        jour = _cellule(ligne, j0)
        if not isinstance(jour, (int, float)) or not 1 <= int(jour) <= 31:
            continue
        try:
            jour_date = date(annee, mois, int(jour))
        except ValueError:                      # 31 d'un mois de 30 jours
            continue
        for nom_b, cap, j in barrages:
            reserve, taux = _cellule(ligne, j), _cellule(ligne, j + 1)
            if isinstance(reserve, (int, float)):
                enregistrements.append((nom_b, jour_date, float(reserve),
                                        float(taux) if isinstance(taux, (int, float)) else 100 * reserve / cap, cap))
    if not enregistrements:
        raise SituationIllisible("aucune réserve lue")
    return pd.DataFrame(enregistrements, columns=["nom", "date", "reserve_mm3", "taux_remplissage_pct",
                                                  "capacite_mm3"])
