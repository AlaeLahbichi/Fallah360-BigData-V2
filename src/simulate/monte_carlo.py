"""Phase 8 · Un lot de la simulation Monte-Carlo (exécuté dans un pod d'un Job Kubernetes indexé).

Chaîne de Markov pluie oui/non + loi gamma des quantités (paramètres de M0 par station et par mois) : on tire
n fins de saison possibles, du lendemain de la dernière pluie observée au 31 août. Même calcul que
src/train/m0.simuler, mais avec numpy seulement (l'image de l'API n'a ni matplotlib ni scikit-learn).

Entrée  : <dossier>/entree.json  {"lots": [{"station", "graine", "n", "mois_jours", "pluie_hier", "cumul_obs",
                                            "p01", "p11", "k", "theta"}, ...]}
Sortie  : <dossier>/lot_<index>.json  {"station", "index", "n", "cumuls": [cumul de fin de saison, mm]}
Usage   : python -m src.simulate.monte_carlo --entree reports/simulations/<id>/entree.json --index 0
          (dans le Job : --index $JOB_COMPLETION_INDEX)
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import numpy as np


def simuler(p01, p11, k, theta, mois_jours, pluie_hier: bool, n: int, rng: np.random.Generator) -> np.ndarray:
    """n trajectoires de pluie journalière ; rend le cumul de chacune (mm). Paramètres : 12 valeurs (mois)."""
    p01, p11, k, theta = (np.asarray(x, dtype=float) for x in (p01, p11, k, theta))
    etat = np.full(n, bool(pluie_hier))
    cumul = np.zeros(n)
    for m in mois_jours:
        i = int(m) - 1
        etat = rng.random(n) < np.where(etat, p11[i], p01[i])
        cumul += np.where(etat, rng.gamma(k[i], theta[i], n), 0.0)
    return cumul


def executer_lot(lot: dict) -> np.ndarray:
    sim = simuler(lot["p01"], lot["p11"], lot["k"], lot["theta"], lot["mois_jours"], lot["pluie_hier"], lot["n"],
                  np.random.default_rng(lot["graine"]))
    return lot["cumul_obs"] + sim


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--entree", required=True)
    ap.add_argument("--index", type=int, default=int(os.environ.get("JOB_COMPLETION_INDEX", "0")))
    args = ap.parse_args()
    entree = Path(args.entree)
    lot = json.loads(entree.read_text())["lots"][args.index]
    cumuls = executer_lot(lot)
    (entree.parent / f"lot_{args.index}.json").write_text(json.dumps(
        {"station": lot["station"], "index": args.index, "n": lot["n"], "cumuls": np.round(cumuls, 1).tolist()}))
    print(f"lot {args.index} ({lot['station']}) : {lot['n']} saisons, médiane {np.median(cumuls):.0f} mm")


if __name__ == "__main__":
    main()
