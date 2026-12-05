"""Explicabilité des champions (phase 9) : SHAP sur chaque @champion M1 à M4.

Pour chaque modèle, sur le jeu de test (jamais vu à l'entraînement) :
- importance globale : moyenne de |SHAP| par variable, et le sens de l'effet (valeur haute → prévision en hausse
  ou en baisse) ;
- explication d'une prévision marquante (la plus forte du test) : chaque variable ajoute ou retire sa part, de la
  prévision moyenne jusqu'à la prévision du modèle (la somme tombe juste) ;
- 3 graphiques (importance, beeswarm, cascade de l'exemple) ;
- LIME : explication locale de l'exemple et de 9 autres lignes du test, comparée à SHAP (mêmes 3 variables en tête ?
  même sens ?) ;
- EBM (InterpretML, déjà entraîné en phase 4) : courbes d'effet des variables principales et comparaison de sa
  performance avec le champion ; s'il est presque aussi bon (écart ≤ 5 %), il est à préférer car lisible tel quel.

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
LIME_LIGNES = 10                               # l'exemple + 9 lignes du test tirées au hasard
LIME_TIRAGES = 5000                            # voisins générés par LIME pour chaque ligne
TOLERANCE_EBM = 0.05                           # EBM « presque aussi bon » : au plus 5 % moins bon sur la validation
SELECTION = {"m1": ("rappel_seche_validation", True), "m2": ("pr_auc_crue_validation", True),
             "m3": ("mae_validation", False), "m4": ("mae_validation", False)}   # (métrique, plus haut = mieux)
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
    noms = {facteurs.index(col): modalites[col] for col in cats}
    lime, poids = comparer_lime(predire, coder(train[facteurs].sample(min(5000, len(train)), random_state=GRAINE)),
                                coder(test[facteurs]), facteurs, noms, valeurs, i)
    resume["lime"] = lime
    return {"resume": resume, "valeurs": valeurs, "base": base, "test": test[facteurs], "cats": cats, "i": i,
            "lime": poids}


def comparer_lime(predire, fond: np.ndarray, X: np.ndarray, facteurs: list[str], noms_cat: dict[int, list[str]],
                  valeurs: np.ndarray, i: int) -> tuple[dict, dict[int, float]]:
    """LIME (modèle linéaire local autour d'une ligne) sur l'exemple SHAP et 9 autres lignes ; accord avec SHAP."""
    from lime.lime_tabular import LimeTabularExplainer

    mediane = np.nanmedian(fond, axis=0)              # LIME ne gère pas les trous : médiane d'entraînement

    def remplir(Z: np.ndarray) -> np.ndarray:
        Z = Z.copy()
        r, c = np.where(np.isnan(Z))
        Z[r, c] = mediane[c]
        return Z

    explicateur = LimeTabularExplainer(remplir(fond), mode="regression", feature_names=facteurs,
                                       categorical_features=list(noms_cat), categorical_names=noms_cat,
                                       discretize_continuous=True, random_state=GRAINE)
    rng = np.random.default_rng(GRAINE)
    autres = rng.choice([k for k in range(len(X)) if k != i], size=min(LIME_LIGNES - 1, len(X) - 1), replace=False)
    accord, sens, r2, exemple, poids_exemple = [], [], [], [], {}
    for k in [i, *map(int, autres)]:
        e = explicateur.explain_instance(remplir(X[k:k + 1])[0], predire, num_features=len(facteurs),
                                         num_samples=LIME_TIRAGES)
        poids = dict(next(iter(e.local_exp.values())))
        r2.append(float(e.score))                       # R² du modèle linéaire local de LIME
        top_shap = list(np.argsort(-np.abs(valeurs[k]))[:3])
        top_lime = sorted(poids, key=lambda j: -abs(poids[j]))[:3]
        accord.append(len(set(top_shap) & set(top_lime)) / 3)
        sens.append(np.mean([np.sign(poids.get(j, 0)) == np.sign(valeurs[k, j]) for j in top_shap]))
        if k == i:
            poids_exemple = poids
            conditions = dict(e.as_list())
            exemple = [{"nom": facteurs[j], "libelle": LIBELLES.get(facteurs[j], facteurs[j]),
                        "condition": next((c for c in conditions if facteurs[j] in c), facteurs[j]),
                        "poids": round(float(poids[j]), 3), "shap": round(float(valeurs[k, j]), 3)}
                       for j in sorted(poids, key=lambda j: -abs(poids[j]))[:6]]
    return {"methode": f"LIME tabulaire ({LIME_TIRAGES} voisins, variables continues découpées en quartiles)",
            "n_lignes": len(accord), "accord_top3_pct": round(100 * float(np.mean(accord)), 1),
            "meme_sens_pct": round(100 * float(np.mean(sens)), 1), "r2_local_moyen": round(float(np.mean(r2)), 3),
            "exemple": exemple,
            "lecture": "accord = part des 3 variables SHAP les plus fortes que LIME place aussi dans ses 3 premières ; "
                       "sens = même signe d'effet ; R² local = part de la sortie du modèle que la droite de LIME "
                       "reproduit autour de la ligne (faible → LIME peu fiable ici). SHAP, lui, est additif et exact."}, \
        poids_exemple


def comparer_ebm(m: str, run_champion: str, dossier: Path) -> tuple[dict, Path | None]:
    """Meilleur EBM de la phase 4 (lu dans MLflow, pas réentraîné) : performance face au champion et courbes d'effet."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import mlflow

    met, haut = SELECTION[m]
    t = pd.read_csv(f"reports/metrics/{m}_comparaison.csv")
    champ, ebm = t[t.run_id == run_champion], t[t.tag_outil == "ebm"]
    if champ.empty:                                    # champion ré-enregistré dans un autre run : même nom d'exécution
        nom = mlflow.MlflowClient().get_run(run_champion).data.tags.get("mlflow.runName")
        champ = t[t.execution == nom]
    if champ.empty or ebm.empty:
        return {"disponible": False}, None
    e, c = ebm.sort_values(met, ascending=not haut).iloc[0], champ.iloc[0]
    ecart = (c[met] - e[met]) / abs(c[met]) if haut else (e[met] - c[met]) / abs(c[met])   # > 0 : EBM moins bon
    test = met.replace("_validation", "_test")
    proche = bool(ecart <= TOLERANCE_EBM)
    resultat = {
        "disponible": True, "execution": e.execution, "run_id": e.run_id, "metrique": met,
        "ebm": round(float(e[met]), 4), "champion": round(float(c[met]), 4),
        "ebm_test": round(float(e[test]), 4) if test in t else None,
        "champion_test": round(float(c[test]), 4) if test in t else None,
        "ecart_pct": round(100 * float(ecart), 1), "presque_aussi_bon": proche,
        "conclusion": (f"EBM presque aussi bon ({100 * ecart:+.1f} % sur {met}) : lisible tel quel, il est à préférer "
                       "si l'équité et la calibration passent aussi (décision de promotion à prendre)." if proche else
                       f"EBM nettement moins bon ({100 * ecart:+.1f} % sur {met}) : on garde le champion, expliqué "
                       "par SHAP ; les courbes EBM servent de contrôle."),
    }
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        modele = mlflow.pyfunc.load_model(f"runs:/{e.run_id}/modele").unwrap_python_model()._modele
    g = modele.explain_global()
    imp = g.data()
    total = float(np.sum(imp["scores"])) or 1.0
    termes = [{"terme": n, "libelle": " × ".join(LIBELLES.get(x, x) for x in n.split(" & ")),
               "part_pct": round(100 * float(s) / total, 1)}
              for n, s in sorted(zip(imp["names"], imp["scores"], strict=True), key=lambda z: -z[1])[:8]]
    resultat["termes"] = termes
    resultat["note"] = "Un terme « A × B » est une interaction : l'effet de A dépend de B."
    simples = [k for k in np.argsort(-np.asarray(imp["scores"])) if " & " not in imp["names"][k]][:4]
    classe = list(getattr(modele, "classes_", [])).index("seche") if m == "m1" else None
    fig, axes = plt.subplots(2, 2, figsize=(10, 7))
    for ax, k in zip(axes.flat, simples, strict=False):
        d = g.data(int(k))
        y = np.asarray(d["scores"], dtype=float)
        y = y[:, classe] if y.ndim == 2 and classe is not None else y
        if len(d["names"]) == len(y) + 1:                         # variable continue : marches entre les bornes
            ax.stairs(y, np.asarray(d["names"], dtype=float), color="#2f6f4f", linewidth=2)
        else:
            ax.bar([str(n) for n in d["names"]], y, color="#2f6f4f")
            ax.tick_params(axis="x", rotation=60, labelsize=7)
        ax.axhline(0, color="#999", linewidth=0.8)
        ax.set_title(LIBELLES.get(imp["names"][k], imp["names"][k]), fontsize=9)
    fig.suptitle(f"{CIBLES[m].registre} · EBM {e.execution} : effet de chaque variable "
                 f"({'logit' if m in ('m1', 'm2') else CIBLES[m].unite})", fontsize=10)
    fig.tight_layout()
    chemin = dossier / f"{m}_ebm.png"
    fig.savefig(chemin, dpi=120)
    plt.close("all")
    return resultat, chemin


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
    if r.get("lime", {}).get("exemple"):                    # LIME et SHAP côte à côte, pour l'exemple
        lignes = r["lime"]["exemple"][::-1]
        y = np.arange(len(lignes))
        fig, ax = plt.subplots(figsize=(8, 0.5 * len(lignes) + 1.5))
        ax.barh(y + 0.2, [x["shap"] for x in lignes], 0.4, label="SHAP (contribution)", color="#2f6f4f")
        ax.barh(y - 0.2, [x["poids"] for x in lignes], 0.4, label="LIME (poids local)", color="#c98a2b")
        ax.set_yticks(y, [x["condition"] for x in lignes], fontsize=8)
        ax.axvline(0, color="#999", linewidth=0.8)
        ax.legend(fontsize=8)
        ax.set_title(f"{titre}\nLIME et SHAP sur {r['exemple']['description']}", fontsize=10)
        chemin = dossier / f"{m}_lime.png"
        fig.savefig(chemin, dpi=120, bbox_inches="tight")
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
    resume["ebm"], png = comparer_ebm(m, mv.run_id, SORTIE)
    fichiers += [png] if png else []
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
        print(f"   LIME : accord top 3 {r['lime']['accord_top3_pct']} %, même sens {r['lime']['meme_sens_pct']} %, "
              f"R² local {r['lime']['r2_local_moyen']} · "
              f"EBM : {r['ebm'].get('conclusion', 'absent')}", flush=True)


if __name__ == "__main__":
    main()
