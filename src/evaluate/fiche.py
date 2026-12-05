"""Fiches modèles (phase 9) : une fiche Markdown par @champion, liée à sa version du registre.

Contenu : usage prévu, données, performances (globales et par période du test), équité (Fairlearn), explicabilité
(SHAP, LIME, EBM), limites, version. Tout est lu, rien n'est entraîné :
- registre MLflow (version @champion, étiquettes) et artefact predictions.csv de son exécution ;
- reports/metrics/<m>_comparaison.csv et promotion_<m>.json (phases 4 et 5) ;
- reports/explication/<m>.json (make shap, à lancer avant).

Sorties : reports/fiches/<m>.md, et la même fiche dans MLflow (exécution du champion, dossier « fiche ») avec
l'étiquette de version « fiche » = date.

Usage : python -m src.evaluate.fiche [--modeles m1,m2]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

from src.evaluate.explication import AVERTISSEMENT, CIBLES

log = logging.getLogger("fiche")
SORTIE = Path("reports/fiches")

# Ce que les données ne disent pas : écrit à la main, relu avec le cahier des charges.
TEXTES = {
    "m1": {
        "titre": "M1 · Saison sèche, normale ou humide",
        "usage": "Dire, à une date de décision de la campagne (septembre à août), si la saison agricole sera "
                 "sèche, normale ou humide, pour aider à choisir les cultures et l'irrigation.",
        "utilisateurs": "Agriculteurs et conseillers agricoles du Souss-Massa (stations d'Agadir et de Youssef Ben "
                        "Tachfine).",
        "hors_usage": "Pas une prévision météo au jour près ; pas d'usage hors des deux stations suivies.",
        "donnees": "Pluie observée aux stations, pluie satellite NASA POWER et climat (température, évaporation) "
                   "cumulés jusqu'à la date de décision ; la classe vient de la pluie de la saison complète.",
        "periode": "date de décision",
        "limites": ["Très peu de saisons : 40 lignes de test, donc chaque chiffre est incertain.",
                    "Deux stations seulement ; elles ne sont pas servies aussi bien l'une que l'autre (voir l'équité)."],
    },
    "m2": {
        "titre": "M2 · Débit du lendemain et risque de crue",
        "usage": "Prévoir le débit de J+1 (fourchette 10 %–90 %) et la probabilité d'une crue (débit ≥ 10 m³/s) "
                 "aux stations hydrométriques, pour alerter avant une crue.",
        "utilisateurs": "Conseillers, gestionnaires de l'eau ; alertes poussées aux agriculteurs.",
        "hors_usage": "Pas de prévision au-delà du lendemain ; pas de dimensionnement d'ouvrages.",
        "donnees": "Débits journaliers publiés (data.gov.ma), pluie satellite et climat du jour, retards et "
                   "moyennes glissantes du débit.",
        "periode": "mois",
        "limites": [("Les crues sont rares (7 jours sur 2 920 au test) : rappel et précision bougent beaucoup avec "
                    "un seul jour de plus ou de moins."),
                    "Le modèle suit surtout le débit du jour : il voit mal une crue soudaine sans signe la veille."],
    },
    "m3": {
        "titre": "M3 · Écart de rendement d'une filière",
        "usage": "Prévoir l'écart de rendement d'une filière (en % de sa moyenne) pour la saison, avec une "
                 "fourchette, pour anticiper une bonne ou une mauvaise année.",
        "utilisateurs": "Conseillers agricoles, coopératives.",
        "hors_usage": "Pas un rendement à la parcelle ; pas de prix ni de revenu.",
        "donnees": "Statistiques agricoles par filière et par saison, pluie nationale et locale, évaporation, "
                   "écarts de surface et de rendement de la saison précédente.",
        "periode": "saison",
        "limites": [("Le modèle explique peu la variation d'une année à l'autre (R² proche de 0) : la fourchette "
                    "compte plus que la valeur centrale."),
                    ("Une ligne par filière et par saison : peu d'années, et des erreurs d'unité dans la source "
                    "(cible écrêtée à ±100 %).")],
    },
    "m4": {
        "titre": "M4 · Réserve des barrages à 7 jours",
        "usage": "Prévoir la réserve de chaque barrage dans 7 jours (fourchette 10 %–90 %), pour planifier les "
                 "lâchers et les tours d'eau.",
        "utilisateurs": "Gestionnaires de l'eau, conseillers ; alerte de réserve basse.",
        "hors_usage": "Pas de prévision saisonnière directe (la projection mensuelle enchaîne des pas de 7 jours "
                      "et ajoute leur erreur).",
        "donnees": "Réserves publiées des barrages (data.gov.ma), pluie et évaporation, variations récentes de la "
                   "réserve ; complétées par un réservoir simulé pour l'apprentissage.",
        "periode": "mois",
        "limites": ["Le modèle a appris en partie sur un réservoir simulé : les lâchers réels ne sont pas publiés.",
                    "Les petits barrages ont une erreur plus faible en Mm³ mais plus forte en % de leur capacité."],
    },
}
GROUPES = {"m1": "station", "m2": "station", "m3": "type_culture", "m4": "groupe (grands / petits barrages)"}


def _pct(v) -> str:
    return "—" if v is None or (isinstance(v, float) and np.isnan(v)) else f"{100 * v:.0f} %"


def _n(v, d: int = 2) -> str:
    return "—" if v is None or (isinstance(v, float) and np.isnan(v)) else f"{v:,.{d}f}".replace(",", " ")


def par_periode(m: str, p: pd.DataFrame) -> tuple[list[str], list[list[str]]]:
    """Performances sur le test, par période (date de décision, mois ou saison)."""
    x = p[p.jeu == "test"].copy()
    if m == "m1":
        lignes = []
        for d, g in x.groupby("date_decision"):
            seches = g[g.classe == "seche"]
            rappel = (seches.prevu == "seche").mean() if len(seches) else np.nan
            lignes.append([str(d), str(len(g)), _pct((g.prevu == g.classe).mean()), str(len(seches)), _pct(rappel)])
        return ["Date de décision", "Saisons", "Exactitude", "Saisons sèches", "Rappel « sèche »"], lignes
    if m == "m2":
        x["mois"] = pd.to_datetime(x.date).dt.month
        lignes = []
        for mo, g in x.groupby("mois"):
            crues = g[g.crue == "oui"]
            lignes.append([f"{mo:02d}", str(len(g)), str(len(crues)), str(int((crues.prevu == "oui").sum())),
                           str(int(((g.prevu == "oui") & (g.crue != "oui")).sum())),
                           _n((g.debit_q50 - g.debit_j1).abs().mean(), 3)])
        return ["Mois", "Jours", "Crues", "Crues détectées", "Fausses alertes", "MAE débit (m³/s)"], lignes
    if m == "m3":
        lignes = [[str(int(s)), str(len(g)), _n((g.prevu - g.ecart_rendement_pct).abs().mean(), 1),
                   _pct(((g.ecart_rendement_pct >= g.ecart_bas) & (g.ecart_rendement_pct <= g.ecart_haut)).mean())]
                  for s, g in x.groupby("saison")]
        return ["Saison", "Filières", "MAE (points de %)", "Dans la fourchette"], lignes
    x["mois"] = pd.to_datetime(x.date).dt.month
    lignes = [[f"{mo:02d}", str(len(g)), _n((g.reserve_prevue - g.reserve_j7).abs().mean(), 3),
               _pct(((g.reserve_j7 >= g.reserve_bas) & (g.reserve_j7 <= g.reserve_haut)).mean())]
              for mo, g in x.groupby("mois")]
    return ["Mois", "Prévisions", "MAE réserve (Mm³)", "Dans la fourchette"], lignes


def tableau(entetes: list[str], lignes: list[list[str]]) -> str:
    return "\n".join(["| " + " | ".join(entetes) + " |", "|" + "---|" * len(entetes),
                      *("| " + " | ".join(lg) + " |" for lg in lignes)])


def _equite(m: str, eq: dict, promo: dict) -> list[str]:
    if not eq:
        return ["Pas de contrôle d'équité enregistré pour cette version.", ""]
    mesure = "rappel de la classe à risque" if m in ("m1", "m2") else "erreur moyenne relative"
    s = [f"Groupes comparés : **{GROUPES[m]}**. Mesure : {mesure} par groupe (jeu de test).", "",
         tableau(["Groupe", "Valeur", "Effectif"],
                 [[str(g), _n(v, 3), str(eq.get("effectifs", {}).get(g, "—"))]
                  for g, v in eq.get("par_groupe", {}).items()]),
         ""]
    if not eq.get("mesurable", True):
        return [*s, "Écart non mesurable : trop peu de cas positifs dans un groupe.", ""]
    s += [(f"Écart entre groupes : **{_n(eq.get('ecart'), 3)}** (seuil {promo.get('regles', {}).get('seuil_equite')}) "
          f"→ {'conforme' if eq.get('ok') else '**au-dessus du seuil**'}."), ""]
    if not eq.get("ok"):
        s += [("Le champion est gardé faute de meilleur candidat ; l'écart est signalé par la porte de qualité et "
              "affiché dans l'application. Piste : ajuster le seuil par groupe (ThresholdOptimizer) quand il y aura "
              "assez de saisons pour le valider."), ""]
    return s


def _explicabilite(m: str, exp: dict | None, version: str) -> list[str]:
    c = CIBLES[m]
    if not exp or exp.get("version") != version:
        return ["Explication absente ou d'une autre version : lancer `make shap` puis `make fiches`.", ""]
    s = ["### SHAP (importance sur le test)", "",
         tableau(["Variable", "Part de l'importance", "Sens"],
                 [[v["libelle"], f"{v['part_pct']} %", v["sens"]] for v in exp["variables"][:5]]),
         "",
         (f"Exemple expliqué : {exp['exemple']['description']}, de {exp['exemple']['valeur_moyenne']} (moyenne) à "
         f"{exp['exemple']['valeur_prevue']} ({c.unite}). Graphiques : `reports/explication/{m}_*.png`."),
         ""]
    if lime := exp.get("lime"):
        s += ["### LIME comparé à SHAP", "",
              (f"Sur {lime['n_lignes']} lignes du test, les 3 variables SHAP principales sont aussi dans les 3 "
              f"premières de LIME à **{lime['accord_top3_pct']} %**, avec le même sens à **{lime['meme_sens_pct']} %**"
              f" ; R² local moyen de LIME : **{lime['r2_local_moyen']}**."),
              "",
              ("LIME ajuste une droite autour d'une seule prévision à partir de voisins tirés au hasard : quand son R² "
              "local est faible, ses poids sont instables et SHAP (additif, exact) fait foi."),
              ""]
    if (ebm := exp.get("ebm")) and ebm.get("disponible"):
        s += ["### EBM (modèle lisible, InterpretML)", "",
              tableau(["Mesure", "EBM", "Champion"],
                      [[ebm["metrique"], _n(ebm["ebm"], 4), _n(ebm["champion"], 4)],
                       [ebm["metrique"].replace("_validation", "_test"), _n(ebm.get("ebm_test"), 4),
                        _n(ebm.get("champion_test"), 4)]]),
              "",
              f"{ebm['conclusion']} Termes EBM principaux : "
              + ", ".join(f"{x['libelle']} ({x['part_pct']} %)" for x in ebm["termes"][:4])
              + f". Courbes d'effet : `reports/explication/{m}_ebm.png`.",
              ""]
    return s


def rediger(m: str, mv, p: pd.DataFrame, comp: pd.Series, promo: dict, exp: dict | None) -> str:
    t, c = TEXTES[m], CIBLES[m]
    tags = dict(mv.tags)
    versions = promo.get("versions", {})
    version = versions.get(str(mv.version)) or next(   # registre renuméroté : même exécution
        (v for v in versions.values() if v.get("execution") == comp.get("execution")), {})
    jeux = p.jeu.value_counts().to_dict()
    mesures = [k for k in comp.index if k.endswith(("_validation", "_test")) and pd.notna(comp[k])]
    entetes, lignes = par_periode(m, p)
    s = [f"# Fiche modèle · {t['titre']}", "",
         (f"*Générée le {dt.datetime.now(dt.UTC):%Y-%m-%d %H:%M} UTC par `make fiches`, à partir du registre MLflow. "
         "Ne pas modifier à la main : relancer la commande.*"), "",
         "## Version", "",
         tableau(["Élément", "Valeur"],
                 [["Modèle du registre", f"`{c.registre}` version **{mv.version}** (`@champion`)"],
                  ["Outil · exécution", f"{tags.get('outil', '?')} · `{tags.get('execution', '?')}`"],
                  ["Exécution MLflow", f"`{mv.run_id}`"],
                  ["Données (DVC)", f"`{tags.get('donnees_dvc', '?')}`"],
                  ["Porte de qualité", tags.get("porte_qualite", "—")],
                  ["Bat la référence simple (test)", tags.get("bat_reference_test", "—")]]), "",
         "## Usage prévu", "",
         f"- **But :** {t['usage']}",
         f"- **Utilisateurs :** {t['utilisateurs']}",
         f"- **Hors usage :** {t['hors_usage']}",
         f"- **Sortie expliquée :** {c.libelle} ({c.unite}).", "",
         "## Données", "",
         t["donnees"], "",
         (f"Découpage dans le temps, jamais mélangé : l'entraînement précède {jeux.get('validation', 0)} lignes de "
         f"validation puis {jeux.get('test', 0)} lignes de test."), "",
         "## Performances", "",
         tableau(["Mesure", "Valeur"], [[k, _n(float(comp[k]), 4)] for k in mesures]), "",
         f"### Par {t['periode']} (jeu de test)", "",
         tableau(entetes, lignes), "",
         "## Équité (Fairlearn)", "",
         *_equite(m, version.get("equite", {}), promo)]
    if cal := version.get("calibration"):
        etat = "correcte" if cal.get("ok") else "à surveiller"
        if cal.get("type") == "probabilite":
            detail = (f"probabilité moyenne prévue {_pct(cal['proba_moyenne'])} pour une fréquence observée de "
                      f"{_pct(cal['frequence_observee'])}")
        else:
            detail = f"{_pct(cal.get('couverture', 0))} des valeurs réelles tombent dans la fourchette q10–q90 (cible 80 %)"
        s += [f"**Calibration** ({etat}) : {detail}.", ""]
    s += ["## Explicabilité", "", *_explicabilite(m, exp, str(mv.version)),
          "## Limites", "", *(f"- {x}" for x in t["limites"])]
    if version.get("statut"):
        s.append(f"- Statut à la dernière promotion : {version['statut']}.")
    s += [f"- {AVERTISSEMENT}", ""]
    return "\n".join(s)


def fiche(m: str) -> Path:
    import mlflow
    from mlflow import MlflowClient

    c = CIBLES[m]
    client = MlflowClient()
    mv = client.get_model_version_by_alias(c.registre, "champion")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        p = pd.read_csv(mlflow.artifacts.download_artifacts(f"runs:/{mv.run_id}/predictions.csv"))
    comp = pd.read_csv(f"reports/metrics/{m}_comparaison.csv")
    ligne = comp[comp.run_id == mv.run_id]
    if ligne.empty:                                    # champion ré-enregistré : même nom d'exécution
        ligne = comp[comp.execution == client.get_run(mv.run_id).data.tags.get("mlflow.runName")]
    comp = ligne.iloc[0]
    promo_f, exp_f = Path(f"reports/metrics/promotion_{m}.json"), Path(f"reports/explication/{m}.json")
    promo = json.loads(promo_f.read_text()) if promo_f.exists() else {}
    exp = json.loads(exp_f.read_text()) if exp_f.exists() else None
    SORTIE.mkdir(parents=True, exist_ok=True)
    chemin = SORTIE / f"{m}.md"
    chemin.write_text(rediger(m, mv, p, comp, promo, exp), encoding="utf-8")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        client.log_artifact(mv.run_id, str(chemin), "fiche")
    client.set_model_version_tag(c.registre, mv.version, "fiche", dt.datetime.now(dt.UTC).strftime("%Y-%m-%d %H:%M UTC"))
    return chemin


def main() -> None:
    logging.basicConfig(level=logging.WARNING)
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--modeles", default="m1,m2,m3,m4")
    for m in a.parse_args().modeles.split(","):
        print("écrit :", fiche(m.strip()), flush=True)


if __name__ == "__main__":
    main()
