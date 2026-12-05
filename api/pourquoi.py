"""« Pourquoi ? » : les 3 variables qui ont le plus pesé sur UNE prévision, en une phrase simple.

Valeurs SHAP approchées par permutations (même définition que `make shap`) : on part de lignes d'entraînement tirées
au hasard (la « situation moyenne ») et on y remplace les variables, une à une, par celles de la prévision demandée.
L'écart de sortie à chaque remplacement est la contribution de la variable. Toutes les lignes passent dans le modèle
en un seul appel ; la somme des contributions donne exactement l'écart entre la prévision et la moyenne.
"""
from __future__ import annotations

import logging
from collections.abc import Callable

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)

FOND = 20               # lignes d'entraînement = situation moyenne
PERMUTATIONS = 6        # ordres de remplacement tirés au hasard
GRAINE = 42

# cle de l'API → (ce qui est expliqué, échelle, unité affichée, décimales)
CIBLES = {
    "saison": ("la probabilité d'une saison sèche", 100, "points", 1),
    "debit": ("la probabilité de crue", 100, "points", 1),
    "rendement": ("l'écart de rendement", 1, "points de %", 1),
    "barrages": ("la variation de la réserve sur 7 jours", 1, "Mm³", 2),
}


def sortie(cle: str, env) -> Callable[[pd.DataFrame], np.ndarray]:
    """Même valeur que l'onglet Explicabilité (src/evaluate/explication.py), lue dans l'enveloppe du champion."""
    if cle == "saison":
        from src.train.modele import CLASSES, probabilites
        return lambda X: probabilites(env.outil, env._modele, X)[:, CLASSES.index("seche")]
    if cle == "debit":
        from src.train.modele_m2 import proba_crue
        return lambda X: proba_crue(env.outil, env._modele, X)
    from src.train.modele_m3 import prevoir
    return lambda X: prevoir(env.outil, env._modele, X, getattr(env, "categories", {}))


def contributions(f: Callable[[pd.DataFrame], np.ndarray], x: pd.Series, fond: pd.DataFrame,
                  facteurs: list[str], graine: int = GRAINE) -> tuple[np.ndarray, float, float]:
    """→ (contribution de chaque facteur, valeur moyenne, valeur prévue) ; contributions.sum() = prévue − moyenne."""
    rng = np.random.default_rng(graine)
    n, b = len(facteurs), len(fond)
    ordres = [rng.permutation(n) for _ in range(PERMUTATIONS)]
    blocs = []
    for ordre in ordres:
        z = fond[facteurs].reset_index(drop=True).astype(object)
        blocs.append(z.copy())
        for j in ordre:
            z[facteurs[j]] = x[facteurs[j]]
            blocs.append(z.copy())
    X = pd.concat(blocs, ignore_index=True)
    for c in facteurs:                                 # types d'origine (nombres) pour le modèle
        if pd.api.types.is_numeric_dtype(fond[c]):
            X[c] = pd.to_numeric(X[c], errors="coerce")
    v = np.asarray(f(X), dtype=float).reshape(PERMUTATIONS, n + 1, b).mean(axis=2)
    phi = np.zeros(n)
    for p, ordre in enumerate(ordres):
        phi[ordre] += np.diff(v[p])
    return phi / PERMUTATIONS, float(v[:, 0].mean()), float(v[:, -1].mean())


def _nombre(v, decimales: int) -> str:
    return f"{v:,.{decimales}f}".replace(",", " ").replace(".", ",")


def _valeur(v) -> str | float | None:
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return None
    if isinstance(v, (int, float, np.integer, np.floating)):
        return round(float(v), 2)
    return str(v)


def expliquer(cle: str, modele, x: pd.DataFrame, table: pd.DataFrame) -> dict | None:
    """Phrase « Pourquoi ? » pour la 1re ligne de x ; None si le calcul échoue (la prévision n'est jamais bloquée)."""
    try:
        env = modele.enveloppe
        facteurs = list(env.facteurs)
        train = table[table.jeu.astype(str) == "train"] if "jeu" in table else table
        fond = train[facteurs].sample(min(FOND, len(train)), random_state=GRAINE)
        quoi, echelle, unite, dec = CIBLES[cle]
        f = sortie(cle, env)
        phi, moyenne, prevue = contributions(lambda X: np.asarray(f(X), dtype=float) * echelle, x.iloc[0], fond,
                                             facteurs)
        libelles = {v["nom"]: v["libelle"] for v in (modele.explication or {}).get("variables", [])}
        top = [j for j in np.argsort(-np.abs(phi))[:3] if abs(phi[j]) >= 0.5 * 10 ** -dec]   # un effet affiché « 0,0 » n'explique rien
        facteurs_top = [{"nom": facteurs[j], "libelle": libelles.get(facteurs[j], facteurs[j].replace("_", " ")),
                         "valeur": _valeur(x.iloc[0][facteurs[j]]), "contribution": round(float(phi[j]), dec + 1)}
                        for j in top]
        morceaux = []
        for t in facteurs_top:
            v = t["valeur"]
            ici = "" if v is None else f" ({_nombre(v, 0 if v == int(v) else 2) if isinstance(v, float) else v})"
            sens = "fait monter" if t["contribution"] > 0 else "fait baisser"
            morceaux.append(f"{t['libelle'].lower()}{ici} {sens} {quoi} de {_nombre(abs(t['contribution']), dec)} "
                            f"{unite}")
        moy = f"{_nombre(moyenne, dec)} {'Mm³' if cle == 'barrages' else '%'}"
        if not morceaux:
            phrase = f"Pourquoi ? Cette prévision est proche de la situation moyenne ({moy})."
        else:
            phrase = (f"Pourquoi ? Par rapport à une situation moyenne ({moy}), surtout : "
                      + " ; ".join(morceaux) + ".")
        return {"phrase": phrase, "valeur_moyenne": round(moyenne, dec + 1), "valeur_prevue": round(prevue, dec + 1),
                "unite": unite, "facteurs": facteurs_top,
                "methode": f"SHAP approché ({PERMUTATIONS} permutations, {len(fond)} lignes d'entraînement)"}
    except Exception:
        log.warning("« pourquoi » %s non calculé", cle, exc_info=True)
        return None
