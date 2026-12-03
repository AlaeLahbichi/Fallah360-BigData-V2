"""Cible du modèle M1 : la saison (septembre → août) sera-t-elle sèche, normale ou humide ?

Pour chaque station, on calcule le cumul de pluie de chaque saison complète, puis les terciles
de ces cumuls sur les seules saisons d'entraînement (pas de fuite d'information).
  cumul ≤ tercile bas  → « seche » ; cumul ≥ tercile haut → « humide » ; sinon « normale ».

Sorties : data/processed/saisons.csv  (station, saison, cumul_mm, taux_manquant, complete, jeu, classe)
          data/processed/terciles.csv (station, n_saisons_reference, t33, t67, retenue)
          orange/donnees/saisons_{train,validation_test}.tab (pour Orange : une ligne par saison classée,
          variables = station + pluie de septembre à décembre, c'est-à-dire ce qu'on sait au 1er janvier)
Usage   : python -m src.features.cible
"""
from __future__ import annotations

import argparse
import logging
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

log = logging.getLogger("cible")


def jeu_de(saison: int, split: dict) -> str:
    if saison <= split["fin_train"]:
        return "train"
    if saison <= split["fin_validation"]:
        return "validation"
    if saison <= split["fin_test"]:
        return "test"
    return "hors_periode"


def classer(cumul: float, t33: float, t67: float) -> str:
    if not np.isfinite(cumul) or not np.isfinite(t33):
        return ""
    return "seche" if cumul <= t33 else "humide" if cumul >= t67 else "normale"


def construire(pluie: pd.DataFrame, conf: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    s = (pluie.groupby(["station", "saison"])
         .agg(cumul_mm=("pluie_mm", "sum"), taux_manquant=("pluie_mm", lambda x: x.isna().mean()))
         .reset_index())
    s["complete"] = s.taux_manquant < conf["seuil_manquant"]
    s["jeu"] = s.saison.map(lambda a: jeu_de(a, conf["split"]))

    ref = s[s.complete & (s.jeu == "train")]
    t = (ref.groupby("station").cumul_mm
         .agg(n_saisons_reference="size", t33=lambda x: x.quantile(1 / 3), t67=lambda x: x.quantile(2 / 3))
         .reindex(s.station.unique()).reset_index())
    t["n_saisons_reference"] = t.n_saisons_reference.fillna(0).astype(int)
    t["retenue"] = t.n_saisons_reference >= conf["min_saisons_reference"]

    s = s.merge(t[["station", "t33", "t67", "retenue"]], on="station")
    s["classe"] = [classer(c, a, b) if (ok and comp) else "" for c, a, b, ok, comp
                   in zip(s.cumul_mm, s.t33, s.t67, s.retenue, s.complete)]
    s.loc[~s.complete, "cumul_mm"] = np.nan
    return s.drop(columns=["t33", "t67", "retenue"]), t


# Format natif d'Orange : 3 lignes d'entête (noms, types, rôles) ; « ? » = valeur manquante.
# Les valeurs des colonnes discrètes sont listées explicitement : sinon un fichier sans saison « humide »
# aurait une cible à 2 valeurs, incompatible avec celle de l'entraînement.
COLONNES_ORANGE = (
    [("station", "agadir ait_melloul talaint ybt", ""), ("sep", "c", ""), ("oct", "c", ""), ("nov", "c", ""),
     ("dec", "c", ""), ("classe", "seche normale humide", "class")]
    + [(m, "c", "meta") for m in ["jan", "fev", "mar", "avr", "mai", "jun", "jul", "aou"]]
    + [("cumul_mm", "c", "meta"), ("saison", "c", "meta"), ("jeu", "train validation test", "meta")]
)


def ecrire_tab(df: pd.DataFrame, chemin: Path, colonnes=COLONNES_ORANGE) -> None:
    noms = [c for c, _, _ in colonnes]
    with chemin.open("w", encoding="utf-8") as f:
        for i in range(3):
            f.write("\t".join(col[i] for col in colonnes) + "\n")
        df[noms].round(1).to_csv(f, sep="\t", header=False, index=False, na_rep="?")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--params", default="params.yaml")
    params = yaml.safe_load(Path(ap.parse_args().params).read_text())
    pluie = pd.read_parquet(Path(params["parse"]["dossier_sortie"]) / "pluie.parquet")
    saisons, terciles = construire(pluie, params["m1"])
    out = Path("data/processed")
    out.mkdir(parents=True, exist_ok=True)
    saisons.round(2).to_csv(out / "saisons.csv", index=False)
    terciles.round(1).to_csv(out / "terciles.csv", index=False)
    noms = {9: "sep", 10: "oct", 11: "nov", 12: "dec", 1: "jan", 2: "fev", 3: "mar", 4: "avr", 5: "mai", 6: "jun", 7: "jul", 8: "aou"}
    mois = (pluie.assign(m=pluie.date.dt.month.map(noms))
            .pivot_table(index=["station", "saison"], columns="m", values="pluie_mm", aggfunc="sum")[list(noms.values())]
            .reset_index())
    orange = mois.merge(saisons[saisons.classe != ""][["station", "saison", "jeu", "cumul_mm", "classe"]],
                        on=["station", "saison"])
    dossier_orange = Path("orange/donnees")
    dossier_orange.mkdir(parents=True, exist_ok=True)
    ecrire_tab(orange[orange.jeu == "train"], dossier_orange / "saisons_train.tab")
    ecrire_tab(orange[orange.jeu.isin(["validation", "test"])], dossier_orange / "saisons_validation_test.tab")
    log.info("terciles :\n%s", terciles.round(1).to_string(index=False))
    log.info("classes :\n%s", saisons[saisons.classe != ""].groupby(["jeu", "classe"]).size().unstack(fill_value=0))


if __name__ == "__main__":
    main()
