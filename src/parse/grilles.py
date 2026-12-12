"""Lecture des grilles « jour × mois » de data.gov.ma (pluie et débits journaliers).

Chaque fichier couvre une saison hydrologique (septembre → août) :
une ligne d'entête « Jour | Sep | Oct | … | Aoû », puis 31 lignes (jours), puis des totaux.
On produit un format long : une ligne par jour, avec la valeur et sa qualité.

Règles de qualité (écrites aussi dans le README) :
- nombre            → qualite = "mesure"
- T, t, TR (traces) → valeur 0.0, qualite = "trace"   (pluie inférieure à 0,1 mm)
- G (gouttes)       → valeur 0.0, qualite = "trace"
- M, ?, #####, autre texte, cellule vide → valeur NaN, qualite = "manquante"
- date impossible (30 février, 31 avril…) → ligne supprimée
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import openpyxl
import pandas as pd

TRACES = {"T", "TR", "G"}
# Ordre des mois dans une saison hydrologique
MOIS_SAISON = [9, 10, 11, 12, 1, 2, 3, 4, 5, 6, 7, 8]
RE_SAISON = re.compile(r"((?:19|20)\d{2})\s*[-/]\s*((?:19|20)?\d{2})")
RE_ANNEE_FICHIER = re.compile(r"((?:19|20)\d{2})(?:\s*[-_]\s*(?:19|20)\d{2})?")
FICHIERS_SYNTHESE = re.compile(r"_(precip|sdata|tabc)_", re.IGNORECASE)


class GrilleIllisible(ValueError):
    """Le fichier n'a pas la structure attendue."""


@dataclass
class Grille:
    saison: int                 # année de début de la saison (2015 pour 2015/2016)
    jours: pd.DataFrame         # date, valeur, qualite
    totaux: dict[int, float]    # mois → total (ou moyenne) indiqué dans le fichier, si présent


def est_synthese(chemin: Path | str) -> bool:
    return bool(FICHIERS_SYNTHESE.search(Path(chemin).name))


def lignes_classeur(source: Path | bytes) -> list[list]:
    """Lignes de la première feuille d'un classeur Excel : un chemin, ou le contenu du fichier (lu par Spark)."""
    wb = openpyxl.load_workbook(io.BytesIO(source) if isinstance(source, bytes) else source,
                                read_only=True, data_only=True)
    try:
        return [list(r) for r in wb[wb.sheetnames[0]].iter_rows(values_only=True)]
    finally:
        wb.close()


def convertir(cellule) -> tuple[float, str]:
    """Une cellule → (valeur, qualité)."""
    if cellule is None:
        return np.nan, "manquante"
    if isinstance(cellule, bool):
        return np.nan, "manquante"
    if isinstance(cellule, (int, float)):
        return (float(cellule), "mesure") if np.isfinite(cellule) else (np.nan, "manquante")
    texte = str(cellule).strip().upper().replace(",", ".")
    if texte in TRACES:
        return 0.0, "trace"
    try:
        return float(texte), "mesure"
    except ValueError:
        return np.nan, "manquante"


def _trouver_entete(lignes: list[list]) -> tuple[int, int]:
    for i, ligne in enumerate(lignes[:25]):
        for j, c in enumerate(ligne):
            if isinstance(c, str) and c.strip().lower() == "jour":
                return i, j
    raise GrilleIllisible("ligne d'entête « Jour » introuvable")


def _trouver_saison(lignes: list[list], nom_fichier: str) -> int:
    for ligne in lignes[:10]:
        for c in ligne:
            if c is not None and (m := RE_SAISON.search(str(c))):
                return int(m.group(1))
    if m := RE_ANNEE_FICHIER.search(nom_fichier):
        return int(m.group(1))
    raise GrilleIllisible("année hydrologique introuvable")


def lire_grille(source: Path | bytes, nom: str | None = None) -> Grille:
    """source : chemin du fichier, ou son contenu (nom = nom du fichier, pour y lire l'année si besoin)."""
    lignes = lignes_classeur(source)
    i0, j0 = _trouver_entete(lignes)
    saison = _trouver_saison(lignes, nom or Path(source).name)

    enregistrements = []
    derniere = i0
    for ligne in lignes[i0 + 1: i0 + 40]:
        jour = ligne[j0] if j0 < len(ligne) else None
        if not isinstance(jour, (int, float)) or not 1 <= int(jour) <= 31:
            break
        derniere += 1
        for k, mois in enumerate(MOIS_SAISON):
            col = j0 + 1 + k
            valeur, qualite = convertir(ligne[col] if col < len(ligne) else None)
            annee = saison if mois >= 9 else saison + 1
            enregistrements.append((annee, mois, int(jour), valeur, qualite))
    if derniere - i0 < 28:
        raise GrilleIllisible(f"seulement {derniere - i0} lignes de jours")

    df = pd.DataFrame(enregistrements, columns=["annee", "mois", "jour", "valeur", "qualite"])
    df["date"] = pd.to_datetime({"year": df.annee, "month": df.mois, "day": df.jour}, errors="coerce")
    df = df.dropna(subset=["date"])[["date", "valeur", "qualite"]].sort_values("date").reset_index(drop=True)

    # Ligne de totaux juste après le jour 31 (pluie : sans libellé ; débits : « Moyen » 2 lignes plus bas)
    totaux: dict[int, float] = {}
    for ligne in lignes[derniere + 1: derniere + 4]:
        libelle = str(ligne[j0]).strip().lower() if ligne[j0] is not None else ""
        if libelle in ("", "moyen", "total"):
            vals = [convertir(ligne[j0 + 1 + k] if j0 + 1 + k < len(ligne) else None)[0] for k in range(12)]
            if sum(np.isfinite(v) for v in vals) >= 6:
                totaux = {m: v for m, v in zip(MOIS_SAISON, vals) if np.isfinite(v)}
                break
    return Grille(saison=saison, jours=df, totaux=totaux)
