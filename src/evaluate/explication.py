"""Explicabilité des champions (phase 9) : SHAP sur chaque @champion M1 à M4.

Pour chaque modèle, sur le jeu de test (jamais vu à l'entraînement) :
- importance globale : moyenne de |SHAP| par variable, et le sens de l'effet (valeur haute → prévision en hausse
  ou en baisse) ;
- explication d'une prévision marquante (la plus forte du test) : chaque variable ajoute ou retire sa part, de la
  prévision moyenne jusqu'à la prévision du modèle (la somme tombe juste) ;
- 3 graphiques (importance, beeswarm, cascade de l'exemple).

SHAP est calculé sur la sortie lisible de chaque modèle (probabilité de saison sèche, probabilité de crue, écart
de rendement en %, variation de la réserve en Mm³), par permutation : la même méthode pour FLAML et H2O.

Sorties : reports/explication/<modele>.json et .png, et les mêmes fichiers dans MLflow, dans l'exécution de la
version champion (dossier « explication ») : l'API les lit avec le champion et les sert à l'admin (GET /explication).
Aucun entraînement : les modèles sont seulement lus.

Usage : python -m src.evaluate.explication [--modeles m1,m2] [--n 200]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import warnings
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

log = logging.getLogger("explication")
SORTIE = Path("reports/explication")
FOND = 50                                     # lignes d'entraînement tirées au hasard : la « prévision moyenne »
GRAINE = 42
AVERTISSEMENT = ("SHAP décrit ce que le modèle a appris à regarder, pas une cause physique : une variable importante "
                 "est liée à la prévision dans les données passées, elle ne la provoque pas forcément.")

LIBELLES = {
    # M1 saison
    "station": "Station", "mois_saison": "Mois de la saison", "cumul_mm": "Pluie cumulée depuis septembre",
    "ratio_normale": "Pluie cumulée / normale", "pluie_recente_mm": "Pluie récente", "nb_jours_pluie": "Jours de pluie",
    "ecart_jours_pluie": "Écart de jours de pluie / normale", "max_jour_mm": "Plus forte pluie en un jour",
    "jours_depuis_pluie": "Jours depuis la dernière pluie", "cumul_nasa_mm": "Pluie cumulée (satellite)",
    "ratio_nasa_normale": "Pluie satellite / normale", "et0_mm": "Évaporation (ET0)",
    "bilan_mm": "Bilan pluie − évaporation", "t2m_moy": "Température moyenne", "rh2m_moy": "Humidité de l'air",
    # M2 débit
    "debit_j": "Débit du jour", "debit_j_1": "Débit d'hier", "debit_j_2": "Débit d'avant-hier",
    "montee_j": "Montée du débit", "debit_max_7j": "Débit max. sur 7 jours", "debit_moy_30j": "Débit moyen sur 30 jours",
    "pluie_ybt_j": "Pluie du jour (Y. B. Tachfine)", "pluie_ybt_3j": "Pluie 3 jours (Y. B. Tachfine)",
    "pluie_ybt_7j": "Pluie 7 jours (Y. B. Tachfine)", "pluie_agadir_j": "Pluie du jour (Agadir)",
    "pluie_agadir_3j": "Pluie 3 jours (Agadir)", "pluie_agadir_7j": "Pluie 7 jours (Agadir)",
    "pluie_nasa_j": "Pluie du jour (satellite)", "pluie_nasa_3j": "Pluie 3 jours (satellite)",
    "pluie_nasa_7j": "Pluie 7 jours (satellite)", "pluie_nasa_30j": "Pluie 30 jours (satellite)",
    "cumul_nasa_saison": "Pluie de la saison (satellite)", "bilan_30j": "Bilan pluie − évaporation 30 jours",
    "t2m_j": "Température du jour",
    # M3 rendement
    "filiere": "Filière", "type_culture": "Irrigué ou pluvial", "ecart_surface_pct": "Écart de surface",
    "ecart_n_1": "Écart de rendement l'an dernier", "pluie_agadir_saison": "Pluie de la saison (Agadir)",
    "pluie_ybt_saison": "Pluie de la saison (Y. B. Tachfine)", "pluie_nasa_automne": "Pluie d'automne",
    "pluie_nasa_hiver": "Pluie d'hiver", "pluie_nasa_printemps": "Pluie de printemps",
    "et0_saison": "Évaporation de la saison", "bilan_saison": "Bilan pluie − évaporation de la saison",
    "t2m_printemps": "Température de printemps", "t2m_max_printemps": "Température max. de printemps",
    "pluie_nationale_mm": "Pluie nationale",
    # M4 barrages
    "barrage": "Barrage", "groupe": "Taille du barrage", "capacite_mm3": "Capacité", "reserve_j": "Réserve du jour",
    "taux_j": "Taux de remplissage", "variation_1j": "Variation sur 1 jour", "variation_3j": "Variation sur 3 jours",
    "variation_7j": "Variation sur 7 jours", "mois": "Mois", "et0_7j": "Évaporation 7 jours",
}


@dataclass(frozen=True)
class Cible:
    cle: str                    # clé de l'API (saison, debit, rendement, barrages)
    registre: str
    nom: str
    libelle: str
    unite: str
    echelle: float              # ×100 pour une probabilité → points de pourcentage
    decrire: Callable[[pd.Series], str]
    max_test: int               # lignes de test expliquées


def _date(v) -> str:
    return str(pd.Timestamp(v).date())


CIBLES = {
    "m1": Cible("saison", "m1_saison", "p_seche", "Probabilité d'une saison sèche", "pts", 100,
                lambda r: f"{r.station}, saison {int(r.saison)}-{int(r.saison) + 1}, décision au {r.date_decision}", 200),
    "m2": Cible("debit", "m2_debit", "p_crue", "Probabilité de crue le lendemain", "pts", 100,
                lambda r: f"{r.station}, le {_date(r.date)}", 200),
    "m3": Cible("rendement", "m3_rendement", "ecart_rendement_pct", "Écart de rendement à la moyenne", "%", 1,
                lambda r: f"{r.produit} ({r.type_culture}), saison {int(r.saison)}", 200),
    "m4": Cible("barrages", "m4_barrages", "variation_7j", "Variation de la réserve dans 7 jours", "Mm³", 1,
                lambda r: f"{r.barrage}, le {_date(r.date)}", 120),
}


def sortie_du_modele(m: str, env) -> Callable[[pd.DataFrame], np.ndarray]:
    """La valeur expliquée, calculée par le même code que l'enveloppe MLflow (mêmes types de colonnes)."""
    if m == "m1":
        from src.train.modele import CLASSES, probabilites
        return lambda X: probabilites(env.outil, env._modele, X)[:, CLASSES.index("seche")]
    if m == "m2":
        from src.train.modele_m2 import proba_crue
        return lambda X: proba_crue(env.outil, env._modele, X)
    from src.train.modele_m3 import prevoir
    return lambda X: prevoir(env.outil, env._modele, X, getattr(env, "categories", {}))


def _categorielles(X: pd.DataFrame) -> list[str]:
    return [c for c in X.columns if not pd.api.types.is_numeric_dtype(X[c])]


def _valeur(v) -> str | float | None:
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return None
    if isinstance(v, (int, float, np.integer, np.floating)):
        return round(float(v), 2)
    return str(v)


def resumer(m: str, facteurs: list[str], cats: list[str], test: pd.DataFrame, valeurs: np.ndarray,
            base: np.ndarray) -> tuple[dict, int]:
    """Valeurs SHAP → importance globale, sens de l'effet et explication de la prévision la plus marquante."""
    c = CIBLES[m]
    prevu = base + valeurs.sum(axis=1)
    importance = np.abs(valeurs).mean(axis=0)
    total = importance.sum() or 1.0
    variables = []
    for j in np.argsort(-importance):
        nom = facteurs[j]
        if nom in cats:
            sens = "categorie"
        else:
            x = pd.to_numeric(test[nom], errors="coerce").reset_index(drop=True)
            rho = pd.Series(valeurs[:, j]).corr(x, method="spearman") if x.nunique() > 1 else np.nan
            sens = "hausse" if rho > 0.3 else "baisse" if rho < -0.3 else "variable"
        variables.append({"nom": nom, "libelle": LIBELLES.get(nom, nom.replace("_", " ")),
                          "importance": round(float(importance[j]), 4),
                          "part_pct": round(float(100 * importance[j] / total), 1), "sens": sens})

    i = int(np.argmax(prevu)) if m in ("m1", "m2") else int(np.argmax(np.abs(prevu - base)))
    ordre = np.argsort(-np.abs(valeurs[i]))
    garder, reste = ordre[:6], ordre[6:]
    contributions = [{"nom": facteurs[j], "libelle": LIBELLES.get(facteurs[j], facteurs[j]),
                      "valeur": _valeur(test.iloc[i][facteurs[j]]), "contribution": round(float(valeurs[i, j]), 3)}
                     for j in garder]
    if len(reste):
        contributions.append({"nom": "autres", "libelle": f"{len(reste)} autres variables", "valeur": None,
                              "contribution": round(float(valeurs[i, reste].sum()), 3)})
    resume = {
        "cible": {"nom": c.nom, "libelle": c.libelle, "unite": c.unite},
        "jeu": "test", "n": len(test), "date": dt.datetime.now(dt.UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "valeur_moyenne": round(float(base.mean()), 3), "variables": variables,
        "exemple": {"description": c.decrire(test.iloc[i]), "valeur_moyenne": round(float(base[i]), 3),
                    "valeur_prevue": round(float(prevu[i]), 3), "contributions": contributions},
        "avertissement": AVERTISSEMENT,
    }
    return resume, i


def calculer(m: str, env, f: pd.DataFrame, n_max: int) -> dict:
    """Valeurs SHAP (permutation) sur le test ; renvoie le résumé (JSON) et les tableaux pour les graphiques."""
    import shap

    c = CIBLES[m]
    facteurs = list(env.facteurs)
    cats = _categorielles(f[facteurs])
    brut = sortie_du_modele(m, env)

    # SHAP ne travaille qu'avec des nombres : chaque catégorie (station, filière…) devient un code, et redevient
    # du texte juste avant d'appeler le modèle.
    modalites = {col: sorted(f[col].dropna().astype(str).unique()) for col in cats}

    def coder(X: pd.DataFrame) -> np.ndarray:
        X = X.copy()
        for col in cats:
            X[col] = X[col].astype(str).map({v: k for k, v in enumerate(modalites[col])})
        return X.to_numpy(dtype=float)

    def predire(Z: np.ndarray) -> np.ndarray:
        X = pd.DataFrame(Z, columns=facteurs)
        for col in cats:
            X[col] = [modalites[col][int(k)] for k in X[col]]
        return np.asarray(brut(X), dtype=float) * c.echelle

    train, test = f[f.jeu == "train"], f[f.jeu == "test"].reset_index(drop=True)
    if len(test) > n_max:
        # M2 : les crues sont rares (7 jours sur 2 920 en test) ; on les garde toutes, sinon aucun exemple de crue
        rares = test[test.crue.astype(str) == "oui"] if m == "m2" else test.iloc[:0]
        autres = test.drop(rares.index).sample(n_max - len(rares), random_state=GRAINE)
        test = pd.concat([rares, autres]).reset_index(drop=True)
    fond = train[facteurs].sample(min(FOND, len(train)), random_state=GRAINE)
    masque = shap.maskers.Independent(coder(fond), max_samples=FOND)
    explicateur = shap.PermutationExplainer(predire, masque, feature_names=facteurs, seed=GRAINE)
    sv = explicateur(coder(test[facteurs]), max_evals=4 * len(facteurs) + 2, silent=True)
    valeurs, base = np.asarray(sv.values, dtype=float), np.asarray(sv.base_values, dtype=float)
    resume, i = resumer(m, facteurs, cats, test, valeurs, base)
    resume["methode"] = f"SHAP par permutation ({len(test)} lignes du test, fond de {len(fond)} lignes d'entraînement)"
    return {"resume": resume, "valeurs": valeurs, "base": base, "test": test[facteurs], "cats": cats, "i": i}


def graphiques(m: str, calc: dict, dossier: Path) -> list[Path]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import shap

    r, c = calc["resume"], CIBLES[m]
    X = calc["test"].copy()
    for col in calc["cats"]:                                # couleurs du beeswarm : catégories → codes
        X[col] = X[col].astype("category").cat.codes
    noms = [LIBELLES.get(n, n) for n in X.columns]
    exp = shap.Explanation(calc["valeurs"], base_values=calc["base"], data=X.to_numpy(dtype=float), feature_names=noms)
    titre = f"{c.registre} · {r['cible']['libelle']} ({r['cible']['unite']})"
    fichiers = []
    for nom, dessiner in [("importance", lambda: shap.plots.bar(exp, max_display=12, show=False)),
                          ("beeswarm", lambda: shap.plots.beeswarm(exp, max_display=12, show=False)),
                          ("exemple", lambda: shap.plots.waterfall(exp[calc["i"]], max_display=10, show=False))]:
        plt.figure()
        dessiner()
        plt.title(titre if nom != "exemple" else f"{titre}\n{r['exemple']['description']}", fontsize=10)
        chemin = dossier / f"{m}_{nom}.png"
        plt.savefig(chemin, dpi=120, bbox_inches="tight")
        plt.close("all")
        fichiers.append(chemin)
    return fichiers


def expliquer(m: str, n_max: int | None = None) -> dict:
    from mlflow import MlflowClient

    from api import service

    c = CIBLES[m]
    client = MlflowClient()
    mv = client.get_model_version_by_alias(c.registre, "champion")
    champion = service.charger_champion(c.registre)
    f = pd.read_parquet(f"data/processed/{m}_features.parquet")
    log.info("%s v%s (%s) : SHAP sur %d facteurs…", c.registre, champion.version, champion.outil,
             len(champion.enveloppe.facteurs))
    calc = calculer(m, champion.enveloppe, f, n_max or c.max_test)
    resume = {"modele": c.registre, "cle": c.cle, "version": champion.version, "outil": champion.outil,
              "execution": champion.execution, **calc["resume"]}

    SORTIE.mkdir(parents=True, exist_ok=True)
    fichiers = graphiques(m, calc, SORTIE)
    texte = json.dumps(resume, ensure_ascii=False, indent=2)
    (SORTIE / f"{m}.json").write_text(texte, encoding="utf-8")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        client.log_text(mv.run_id, texte, "explication/explication.json")
        for p in fichiers:
            client.log_artifact(mv.run_id, str(p), "explication")
    client.set_model_version_tag(c.registre, mv.version, "explication", resume["date"])
    return resume


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s : %(message)s")
    for bruyant in ("h2o", "mlflow", "urllib3", "shap", "matplotlib", "api"):
        logging.getLogger(bruyant).setLevel(logging.WARNING)
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--modeles", default="m1,m2,m3,m4")
    a.add_argument("--n", type=int, default=None, help="lignes de test expliquées (défaut : 200, 120 pour M4)")
    args = a.parse_args()
    for m in args.modeles.split(","):
        r = expliquer(m.strip(), args.n)
        top = ", ".join(f"{v['libelle']} ({v['part_pct']:.0f} %)" for v in r["variables"][:3])
        print(f"{r['modele']} v{r['version']} : {top} · exemple : {r['exemple']['description']}", flush=True)


if __name__ == "__main__":
    main()
