"""Phase 8 · Dérive des données : PSI (Population Stability Index) par variable, pour M1 à M4.

PSI = Σ (p_nouveau − p_référence) × ln(p_nouveau / p_référence), sur les déciles de la référence.
  < 0,1 stable · 0,1 à 0,2 à surveiller · > 0,2 dérive (réentraînement automatique, voir monitor_flow).

Référence = les lignes connues quand le modèle a été entraîné : tout ce qui est ≤ la coupure enregistrée dans
reports/surveillance/reference_<m>.json (créée par « make surveillance-reference », mise à jour après chaque
promotion). Nouvelles lignes = celles d'après la coupure (nouvelles saisons pour M1 et M3, nouveaux jours pour
M2 et M4). Pour M2 et M4 la référence est restreinte aux mêmes mois de l'année (débit et réserves sont
saisonniers : comparer novembre à toute l'année serait une fausse alerte) ; pour M4 aux barrages réels.

Usage : python -m src.monitor.derive --reference [--modele m2]     (enregistre la coupure = données actuelles)
        python -m src.monitor.derive [--modele m2]                 (calcule le PSI, écrit derive_<m>.json)
        python -m src.monitor.derive --simuler-derive --modele m2  (démonstration : nouvelles lignes = un
                                                                    échantillon récent décalé de +2 écarts-types)
"""
from __future__ import annotations

import argparse
import json
import logging
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

log = logging.getLogger("derive")
SORTIE = Path("reports/surveillance")
PLANCHER = 1e-4                       # proportion minimale d'une classe (évite ln(0))


def psi(reference: pd.Series | np.ndarray, nouveau: pd.Series | np.ndarray, classes: int = 10) -> float | None:
    """PSI d'une variable numérique ; None si trop peu de valeurs. Classes = quantiles de la référence."""
    ref = pd.Series(reference, dtype=float).dropna().to_numpy()
    nou = pd.Series(nouveau, dtype=float).dropna().to_numpy()
    if len(ref) < classes or len(nou) == 0:
        return None
    bords = np.unique(np.quantile(ref, np.linspace(0, 1, classes + 1)))
    if len(bords) < 3:                # variable (presque) constante dans la référence : deux classes
        bords = np.array([-np.inf, bords[-1], np.inf])
    bords[0], bords[-1] = -np.inf, np.inf
    p_ref = np.clip(np.histogram(ref, bords)[0] / len(ref), PLANCHER, None)
    p_nou = np.clip(np.histogram(nou, bords)[0] / len(nou), PLANCHER, None)
    return float(np.sum((p_nou - p_ref) * np.log(p_nou / p_ref)))


def statut(valeur: float | None, conf: dict) -> str:
    if valeur is None:
        return "non_mesurable"
    if valeur > conf["seuil_reentrainer"]:
        return "derive"
    return "a_surveiller" if valeur >= conf["seuil_surveiller"] else "stable"


def variables(df: pd.DataFrame, mconf: dict) -> list[str]:
    exclure = set(mconf.get("exclure", []))
    return [c for c in df.select_dtypes("number").columns if c not in exclure]


def _temps(df: pd.DataFrame, mconf: dict) -> pd.Series:
    return pd.to_datetime(df["date"]) if mconf["temps"] == "date" else df["saison"].astype(int)


def separer(df: pd.DataFrame, mconf: dict, coupure) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(référence, nouvelles lignes) selon la coupure ; mêmes mois et barrages réels si demandé."""
    t = _temps(df, mconf)
    coupure = pd.Timestamp(coupure) if mconf["temps"] == "date" else int(coupure)
    ref, nou = df[t <= coupure], df[t > coupure]
    if mconf.get("reference_reelle") and "source" in ref:
        ref = ref[ref.source.astype(str) == "reel"]
    if mconf.get("meme_mois") and len(nou):
        mois_ref = pd.to_datetime(ref["date"]).dt.month
        memes = ref[mois_ref.isin(set(pd.to_datetime(nou["date"]).dt.month))]
        ref = memes if len(memes) >= 3 * len(nou) or len(memes) >= 200 else ref
    return ref, nou


def enregistrer_reference(modele: str, params: dict, sortie: Path = SORTIE) -> dict:
    mconf = params["surveillance"]["modeles"][modele]
    df = pd.read_parquet(mconf["fichier"])
    t = _temps(df, mconf)
    ref = {"modele": modele, "temps": mconf["temps"],
           "jusqu_au": str(t.max().date()) if mconf["temps"] == "date" else int(t.max()),
           "lignes": len(df), "cree_le": datetime.now().isoformat(timespec="seconds")}
    sortie.mkdir(parents=True, exist_ok=True)
    (sortie / f"reference_{modele}.json").write_text(json.dumps(ref, indent=2))
    log.info("%s : référence jusqu'au %s (%d lignes)", modele, ref["jusqu_au"], len(df))
    return ref


def decaler(nou: pd.DataFrame, ref: pd.DataFrame, cols: list[str], ecarts: float = 2.0) -> pd.DataFrame:
    """Démonstration : décale chaque variable de `ecarts` écarts-types de la référence (dérive simulée)."""
    out = nou.copy()
    for c in cols:
        out[c] = out[c] + ecarts * float(ref[c].std() or 1.0)
    return out


def surveiller(modele: str, params: dict, sortie: Path = SORTIE, simuler: bool = False) -> dict:
    conf = params["surveillance"]
    mconf = conf["modeles"][modele]
    fichier_ref = sortie / f"reference_{modele}.json"
    if not fichier_ref.exists():
        enregistrer_reference(modele, params, sortie)
    coupure = json.loads(fichier_ref.read_text())["jusqu_au"]
    df = pd.read_parquet(mconf["fichier"])
    cols = variables(df, mconf)
    ref, nou = separer(df, mconf, coupure)
    if simuler:                       # échantillon récent de la référence, décalé : la dérive doit être vue
        t = _temps(ref, mconf)
        recent = ref[t >= t.quantile(0.9)].head(max(conf["min_lignes"], 60))
        nou = decaler(recent, ref, cols)
    res = {"modele": modele, "date": datetime.now().isoformat(timespec="seconds"), "reference_jusqu_au": coupure,
           "lignes_reference": len(ref), "lignes_nouvelles": len(nou), "simulation": simuler,
           "seuils": {"surveiller": conf["seuil_surveiller"], "reentrainer": conf["seuil_reentrainer"]}}
    if len(nou) < conf["min_lignes"]:
        res.update(statut="attente", psi={}, variables_en_derive=[], psi_max=None,
                   message=f"{len(nou)} ligne(s) nouvelle(s) depuis le {coupure} : moins de {conf['min_lignes']}, "
                           "on attend d'en avoir assez")
    else:
        valeurs = {c: psi(ref[c], nou[c], conf["classes"]) for c in cols}
        mesures = {c: round(v, 4) for c, v in valeurs.items() if v is not None}
        pire = max(mesures.values(), default=None)
        res.update(psi=dict(sorted(mesures.items(), key=lambda x: -x[1])), psi_max=pire, statut=statut(pire, conf),
                   variables_en_derive=[c for c, v in mesures.items() if v > conf["seuil_reentrainer"]],
                   variables_a_surveiller=[c for c, v in mesures.items()
                                           if conf["seuil_surveiller"] <= v <= conf["seuil_reentrainer"]])
        res["message"] = (f"PSI max {pire:.2f} sur {len(nou)} lignes nouvelles"
                          + (f" ; en dérive : {', '.join(res['variables_en_derive'][:5])}"
                             if res["variables_en_derive"] else ""))
    sortie.mkdir(parents=True, exist_ok=True)
    (sortie / f"derive_{modele}.json").write_text(json.dumps(res, indent=2, ensure_ascii=False))
    log.info("%s : %s (%s)", modele, res["statut"], res["message"])
    return res


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--modele", choices=["m1", "m2", "m3", "m4"])
    ap.add_argument("--reference", action="store_true", help="enregistre la coupure (données actuelles)")
    ap.add_argument("--simuler-derive", action="store_true", help="démonstration : dérive simulée")
    args = ap.parse_args()
    params = yaml.safe_load(Path("params.yaml").read_text())
    for m in [args.modele] if args.modele else list(params["surveillance"]["modeles"]):
        if args.reference:
            enregistrer_reference(m, params)
        else:
            surveiller(m, params, simuler=args.simuler_derive)


if __name__ == "__main__":
    main()
