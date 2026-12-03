"""Génère, pour un modèle, le workflow Orange complet : données → répartition → algorithmes → évaluation → explication.

Étapes du workflow (de gauche à droite) :
  1. Données       un seul fichier (toutes les lignes étiquetées, colonne « jeu ») + tableau + distribution
  2. Répartition   trois « Select Rows » sur la colonne « jeu » : entraînement / validation / test
                   (découpage dans le temps, jamais au hasard : voir params.yaml)
  3. Algorithmes   les mêmes familles que les AutoML du projet ; widget natif quand il existe, sinon
                   « Python Script » qui branche l'algorithme scikit-learn (il s'exécute seul, rien à cliquer)
  4. Évaluation    « Test and Score » en validation et en test, puis graphes : scores par algorithme
                   (diagramme en barres : PR-AUC, rappel, précision, F1, exactitude de la classe suivie),
                   matrice de confusion, courbe ROC, courbe de calibration
  5. Explication   Explain Model (valeurs SHAP) et Permutation Importance sur la validation

Sortie : orange/orange_<MODÈLE>/<modèle>_tous_algorithmes.ows (ex. orange/orange_M1/m1_tous_algorithmes.ows) ;
le modèle exporté par make orange-m1 est rangé dans le même dossier.

À lancer avec le Python de VOTRE Orange (le format des réglages change entre versions) :
    make orange MODELE=m1        (= /opt/anaconda3/bin/python -I orange/generer_tous_algorithmes.py orange m1)

Pour ajouter un modèle (M2, M3, M4…) : ajouter une entrée dans MODELES, avec son fichier .tab complet
(produit par le pipeline DVC) et la classe à surveiller ; « tache: regression » pour une cible numérique (M3, M4) :
algorithmes de régression, scores MAE / RMSE / R², pas de matrice de confusion ni de courbe ROC.
"""
import io
import os
import sys
import unicodedata

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from AnyQt.QtWidgets import QApplication

app = QApplication([])

from Orange.canvas.config import Config
from Orange.data import ContinuousVariable, Domain, StringVariable, Table
from Orange.widgets.data.owfile import OWFile
from Orange.widgets.data.owpythonscript import OWPythonScript
from Orange.widgets.data.owselectrows import OWSelectRows
from Orange.widgets.data.owtable import OWTable
from Orange.widgets.evaluate.owcalibrationplot import OWCalibrationPlot
from Orange.widgets.evaluate.owconfusionmatrix import OWConfusionMatrix
from Orange.widgets.evaluate.owrocanalysis import OWROCAnalysis
from Orange.widgets.evaluate.owtestandscore import OWTestAndScore
from Orange.widgets.model.owgradientboosting import OWGradientBoosting
from Orange.widgets.model.owlinearregression import OWLinearRegression
from Orange.widgets.model.owlogisticregression import OWLogisticRegression
from Orange.widgets.model.owrandomforest import OWRandomForest
from Orange.widgets.model.owsavemodel import OWSaveModel
from Orange.widgets.utils.filedialogs import RecentPath
from Orange.widgets.visualize.owbarplot import OWBarPlot
from Orange.widgets.visualize.owdistributions import OWDistributions
from orangecanvas.registry import WidgetRegistry
from orangecanvas.scheme import Scheme, SchemeLink, SchemeNode, SchemeTextAnnotation
from orangecanvas.scheme.readwrite import scheme_to_ows_stream
from orangecontrib.explain.widgets.owexplainmodel import OWExplainModel
from orangecontrib.explain.widgets.owpermutationimportance import OWPermutationImportance

MODELES = {
    "m1": {
        "titre": "M1 · classe de la saison",
        "sortie": "m1_tous_algorithmes.ows",
        "donnees": "m1_complet.tab",
        "jeux": {"train": "Entraînement (≤ 2015)", "validation": "Validation (2016-2019)",
                 "test": "Test (2020-2023)"},
        "classe_suivie": "seche",
        "expliques": ["Régression logistique L1", "Forêt aléatoire"],
        "note": (
            "M1 · prévoir la classe de la saison (seche / normale / humide)\n\n"
            "1. Données : une ligne = station × saison × date de décision (1er nov → 1er mars),\n"
            "   15 facteurs connus à la date (cumul, écart à la normale, jours de pluie, ET0…).\n"
            "2. Répartition dans le temps (colonne « jeu ») : entraînement ≤ 2015 (350 lignes),\n"
            "   validation 2016-2019 (40) pour CHOISIR, test 2020-2023 (40) pour RENDRE COMPTE.\n"
            "3. Algorithmes (chaque modèle entraîné est enregistré dans orange_M1/modeles/) :\n"
            "   Gradient Boosting, régression logistique L1 et L2, forêt aléatoire,\n"
            "   Extra Trees, XGBoost ; entraînés sur l'entraînement seulement.\n"
            "4. Évaluation : « Scores par algorithme » = rappel / précision de « seche » et F1 en barres.\n"
            "   Objectif M1 : rappel « seche » ≥ 0,75 et précision ≥ 0,50.\n"
            "5. Explication : quels facteurs poussent vers « seche » (SHAP, importance par permutation).\n\n"
            "Données : make data ; workflow : make orange ; export vers MLflow : make orange-m1."
        ),
    },
    "m2": {
        "titre": "M2 · crue de l'oued le lendemain",
        "sortie": "m2_tous_algorithmes.ows",
        "donnees": "m2_complet.tab",
        "jeux": {"train": "Entraînement (≤ 2015)", "validation": "Validation (2016-2019)",
                 "test": "Test (2020-2023)"},
        "classe_suivie": "oui",
        "expliques": ["Régression logistique L1", "Forêt aléatoire"],
        # crues rares (≈ 2,5 % des jours) : classes équilibrées quand Orange le permet
        "reglages": {"Régression logistique L1": {"class_weight": True},
                     "Régression logistique L2": {"class_weight": True},
                     "Forêt aléatoire": {"class_weight": True}},
        "params_sklearn": {"Extra Trees": ", class_weight='balanced'"},
        "note": (
            "M2 · prévoir la crue de demain (débit de J+1 ≥ 10 m³/s : crue = oui / non)\n\n"
            "1. Données : une ligne = station (Aït Melloul, Talaint) × jour J, 21 facteurs connus le soir\n"
            "   de J (débit du jour et des jours passés, pluie au sol et satellite, bilan d'eau…).\n"
            "2. Répartition dans le temps (colonne « jeu ») : entraînement ≤ 2015 (19 356 jours, 489 crues),\n"
            "   validation 2016-2019 (2 554 jours, 16 crues) pour CHOISIR, test 2020-2023 (2 920, 7) pour RENDRE COMPTE.\n"
            "3. Algorithmes (chaque modèle entraîné est enregistré dans orange_M2/modeles/) :\n"
            "   Gradient Boosting, régression logistique L1 et L2, forêt aléatoire,\n"
            "   Extra Trees, XGBoost ; classes équilibrées pour la logistique, la forêt et Extra Trees.\n"
            "4. Évaluation : « Scores par algorithme » = PR-AUC « oui » (métrique principale), rappel,\n"
            "   précision. La référence « demain = aujourd'hui » fait PR-AUC 0,38 en validation.\n"
            "5. Explication : quels facteurs annoncent une crue (SHAP, importance par permutation).\n\n"
            "Données : make data ; workflow : make orange MODELE=m2 ; export vers MLflow : make orange-m2."
        ),
    },
    "m3": {
        "titre": "M3 · écart de rendement par culture",
        "tache": "regression",
        "sortie": "m3_tous_algorithmes.ows",
        "donnees": "m3_complet.tab",
        "jeux": {"train": "Entraînement (2010/11-2017/18)", "validation": "Validation (2018/19-2019/20)",
                 "test": "Test (2020/21-2021/22)"},
        "expliques": ["Régression linéaire L1 (Lasso)", "Forêt aléatoire"],
        "note": (
            "M3 · prévoir l'écart de rendement d'une culture à sa moyenne (en points de %)\n\n"
            "1. Données : une ligne = produit (100 cultures, production nationale) × saison agricole,\n"
            "   14 facteurs connus fin mai (filière, type pluviale / irriguée, surface semée, écart\n"
            "   de la saison passée, pluie et température du Souss-Massa, pluie nationale MEF).\n"
            "2. Répartition dans le temps (colonne « jeu ») : entraînement 2010/11-2017/18 (800 lignes),\n"
            "   validation 2018/19-2019/20 (200) pour CHOISIR, test 2020/21-2021/22 (200) pour RENDRE COMPTE.\n"
            "3. Algorithmes de régression (chaque modèle entraîné est enregistré dans orange_M3/modeles/) :\n"
            "   Gradient Boosting, régression linéaire L1 (Lasso) et L2 (Ridge), forêt aléatoire,\n"
            "   Extra Trees, XGBoost ; entraînés sur l'entraînement seulement.\n"
            "4. Évaluation : « Scores par algorithme » = MAE (métrique principale, en points de %), RMSE, R².\n"
            "   À battre : la moyenne historique (écart prévu 0), MAE 23,2 en validation.\n"
            "5. Explication : quels facteurs font monter ou baisser le rendement (SHAP, permutation).\n\n"
            "Données : make data ; workflow : make orange MODELE=m3 ; export vers MLflow : make orange-m3."
        ),
    },
    "m4": {
        "titre": "M4 · réserve des barrages à J+7",
        "tache": "regression",
        "sortie": "m4_tous_algorithmes.ows",
        "donnees": "m4_complet.tab",
        "jeux": {"train": "Entraînement (simulé 1981-2024 + août 2026)", "validation": "Validation (septembre 2026)",
                 "test": "Test (octobre 2026)"},
        "expliques": ["Régression linéaire L1 (Lasso)", "Forêt aléatoire"],
        "couleur": "groupe",
        "titre_distribution": "Distribution de la variation à 7 jours par groupe de barrages",
        "nom_reference": "mae_reserve_inchangee",
        "note": (
            "M4 · prévoir la variation de réserve d'un barrage sur 7 jours (Mm³)\n\n"
            "1. Données : une ligne = barrage (5 barrages du Tensift) × jour J, 14 facteurs connus le jour J\n"
            "   (réserve et taux du jour, variations des 1 / 3 / 7 derniers jours, mois, pluie, ET0, température).\n"
            "   data.gov.ma n'a que 3 mois réels : l'entraînement se fait sur un réservoir SIMULÉ\n"
            "   (apports − prélèvements − évaporation, 1981-2024) + août 2026 réel (79 650 lignes).\n"
            "2. Répartition (colonne « jeu ») : validation = septembre 2026 réel (115) pour CHOISIR,\n"
            "   test = octobre 2026 réel (120) pour RENDRE COMPTE.\n"
            "3. Algorithmes de régression (chaque modèle entraîné est enregistré dans orange_M4/modeles/) :\n"
            "   Gradient Boosting, régression linéaire L1 (Lasso) et L2 (Ridge), forêt aléatoire,\n"
            "   Extra Trees, XGBoost ; entraînés sur l'entraînement seulement.\n"
            "4. Évaluation : « Scores par algorithme » = MAE (Mm³, métrique principale), RMSE, R².\n"
            "   À battre : « réserve inchangée » (variation prévue 0), MAE 0,82 Mm³ en validation.\n"
            "5. Explication : quels facteurs font baisser ou monter la réserve (SHAP, permutation).\n\n"
            "Données : make data ; workflow : make orange MODELE=m4 ; export vers MLflow : make orange-m4."
        ),
    },
}

GRAINE = 42

SCRIPT_SKLEARN = '''# Algorithme scikit-learn branché dans Orange : {role}
# Ce script s'exécute à l'arrivée des données d'entraînement et envoie un apprenant à Test and Score.
from {base_module} import {base_classe}
from {module} import {classe}


class Apprenant({base_classe}):
    __wraps__ = {classe}
    name = "{nom}"

    def __init__(self, preprocessors=None, **params):
        super().__init__(preprocessors=preprocessors)
        self.params = params


out_learner = Apprenant({params})
out_classifier = out_learner(in_data) if in_data is not None else None  # modèle entraîné (→ Save Model)
'''

SCRIPT_SCORES = '''# Scores par algorithme, à partir des résultats de Test and Score (entrée « Object »).
# Sortie : une ligne par algorithme -> diagramme en barres et tableau.
import numpy as np
from Orange.data import ContinuousVariable, Domain, StringVariable, Table

CLASSE = "{classe}"
res = in_object
valeurs = list(res.domain.class_var.values)
k = valeurs.index(CLASSE)
vrai = res.actual.astype(int)


def pr_auc(y, score):
    """Précision moyenne (aire sous la courbe précision-rappel) de la classe suivie."""
    ordre = np.argsort(-score, kind="mergesort")
    y = y[ordre]
    if y.sum() == 0:
        return 0.0
    precision = np.cumsum(y) / np.arange(1, len(y) + 1)
    return float((precision * y).sum() / y.sum())


lignes, noms = [], []
for i, (nom, prevu) in enumerate(zip(res.learner_names, res.predicted.astype(int))):
    vp = np.sum((vrai == k) & (prevu == k))
    rappel = vp / max(np.sum(vrai == k), 1)
    precision = vp / max(np.sum(prevu == k), 1)
    f1 = []
    for c in range(len(valeurs)):
        tp = np.sum((vrai == c) & (prevu == c))
        p, r = tp / max(np.sum(prevu == c), 1), tp / max(np.sum(vrai == c), 1)
        f1.append(0 if p + r == 0 else 2 * p * r / (p + r))
    lignes.append([pr_auc((vrai == k).astype(int), res.probabilities[i][:, k]),
                   rappel, precision, np.mean(f1), np.mean(prevu == vrai)])
    noms.append([nom])
domaine = Domain([ContinuousVariable(f"pr_auc_{{CLASSE}}"), ContinuousVariable(f"rappel_{{CLASSE}}"), ContinuousVariable(f"precision_{{CLASSE}}"),
                  ContinuousVariable("f1_macro"), ContinuousVariable("exactitude")],
                 metas=[StringVariable("algorithme")])
out_data = Table.from_numpy(domaine, np.array(lignes), metas=np.array(noms, dtype=object))
'''

SCRIPT_SCORES_REGRESSION = '''# Scores par algorithme (régression), à partir des résultats de Test and Score (entrée « Object »).
# Sortie : une ligne par algorithme -> diagramme en barres et tableau. MAE : la métrique principale.
import numpy as np
from Orange.data import ContinuousVariable, Domain, StringVariable, Table

res = in_object
vrai = res.actual.astype(float)
lignes, noms = [], []
for nom, prevu in zip(res.learner_names, res.predicted.astype(float)):
    err = prevu - vrai
    r2 = 1 - np.sum(err ** 2) / max(np.sum((vrai - vrai.mean()) ** 2), 1e-12)
    lignes.append([np.mean(np.abs(err)), np.sqrt(np.mean(err ** 2)), r2, np.mean(np.abs(vrai))])
    noms.append([nom])
domaine = Domain([ContinuousVariable("mae"), ContinuousVariable("rmse"), ContinuousVariable("r2"),
                  ContinuousVariable("mae_moyenne_historique")], metas=[StringVariable("algorithme")])
out_data = Table.from_numpy(domaine, np.array(lignes), metas=np.array(noms, dtype=object))
'''

BASE_CLASSIFICATION = {"base_module": "Orange.classification.base_classification", "base_classe": "SklLearner"}
BASE_REGRESSION = {"base_module": "Orange.regression.base_regression", "base_classe": "SklLearnerRegression"}

# (nom affiché, widget, réglages) ; widget None = Python Script (réglages = algorithme scikit-learn)
ALGORITHMES = [
    ("Gradient Boosting", OWGradientBoosting, {"method_index": 0}),
    ("Régression logistique L1", OWLogisticRegression, {"penalty_type": 0}),
    ("Régression logistique L2", OWLogisticRegression, {"penalty_type": 1}),
    ("Forêt aléatoire", OWRandomForest, {"use_random_state": True}),
    ("Extra Trees", None,
     {"role": "arbres extrêmement aléatoires", "module": "sklearn.ensemble",
      "classe": "ExtraTreesClassifier", "params": f"n_estimators=200, random_state={GRAINE}", **BASE_CLASSIFICATION}),
    ("XGBoost", OWGradientBoosting, {"method_index": 1}),
]

# Régression (M3, M4) : mêmes familles ; la régression linéaire remplace la logistique (alpha = 1).
ALPHA_1 = OWLinearRegression.alphas.index(1.0)
ALGORITHMES_REGRESSION = [
    ("Gradient Boosting", OWGradientBoosting, {"method_index": 0}),
    ("Régression linéaire L1 (Lasso)", OWLinearRegression, {"reg_type": OWLinearRegression.Lasso,
                                                            "alpha_index": ALPHA_1}),
    ("Régression linéaire L2 (Ridge)", OWLinearRegression, {"reg_type": OWLinearRegression.Ridge,
                                                            "alpha_index": ALPHA_1}),
    ("Forêt aléatoire", OWRandomForest, {"use_random_state": True}),
    ("Extra Trees", None,
     {"role": "arbres extrêmement aléatoires", "module": "sklearn.ensemble",
      "classe": "ExtraTreesRegressor", "params": f"n_estimators=200, random_state={GRAINE}", **BASE_REGRESSION}),
    ("XGBoost", OWGradientBoosting, {"method_index": 1}),
]


def pack(w):
    """Réglages du widget. Les widgets d'une même classe partagent leurs « contextes » en mémoire : on ne garde
    que celui du widget, sinon trois Select Rows enregistreraient chacun les conditions des deux autres."""
    donnees = w.settingsHandler.pack_data(w)
    if "context_settings" in donnees and getattr(w, "current_context", None) is not None:
        donnees["context_settings"] = [w.current_context]
    return donnees


SOUS_DOSSIER_MODELES = "modeles"  # orange_Mx/modeles/ : un fichier .pkcls par algorithme, écrit à l'ouverture


def nom_fichier(nom):
    """« Régression linéaire L1 (Lasso) » → « regression_lineaire_l1_lasso.pkcls »."""
    ascii_ = unicodedata.normalize("NFKD", nom).encode("ascii", "ignore").decode()
    ascii_ = "".join(c if c.isalnum() else " " for c in ascii_)  # « (Lasso) » → « lasso »
    return "_".join(ascii_.lower().split()) + ".pkcls"


def dossier_modele(dossier, cle):
    """Un dossier par modèle : orange/orange_M1, orange/orange_M2… (workflow .ows + modèle exporté)."""
    d = os.path.join(dossier, f"orange_{cle.upper()}")
    os.makedirs(d, exist_ok=True)
    return d


def main(dossier, cle):
    conf = MODELES[cle]
    f_donnees = os.path.join(dossier, "donnees", conf["donnees"])
    donnees = Table(f_donnees)
    jeu = donnees.domain["jeu"]
    regression = conf.get("tache") == "regression"
    classe = conf.get("classe_suivie")
    algorithmes = ALGORITHMES_REGRESSION if regression else ALGORITHMES
    nom_reference = conf.get("nom_reference", "mae_moyenne_historique")  # MAE de la prévision « variation 0 »

    def fichier(chemin):
        rp = RecentPath(chemin, "basedir", os.path.relpath(chemin, dossier_modele(dossier, cle)))  # relatif au .ows
        w = OWFile.__new__(OWFile, stored_settings={"recent_paths": [rp], "source": OWFile.LOCAL_FILE})
        w.__init__()
        app.processEvents()
        assert w.data is not None and w.data.domain.class_var is not None, "File n'a pas chargé " + chemin
        return pack(w)

    def selection(nom_jeu):
        w = OWSelectRows()
        w.set_data(donnees)
        w.remove_all_rows()
        w.add_row(jeu, 0, [jeu.values.index(nom_jeu) + 1])  # « jeu » est <nom_jeu>
        w.conditions_changed()
        app.processEvents()
        return pack(w), donnees[[jeu.values[int(v)] == nom_jeu for v in donnees.get_column("jeu")]]

    def apprenant(cls, nom, reglages):
        w = cls()
        for k, v in reglages.items():
            cible = w
            *chemin, attr = k.split(".")
            for c in chemin:
                cible = getattr(cible, c)
            setattr(cible, attr, v)
        w.learner_name = nom
        return pack(w)

    def sauvegarde(nom):
        w = OWSaveModel()
        w.stored_path = SOUS_DOSSIER_MODELES  # relatif au .ows : orange_Mx/modeles/
        w.stored_name = nom_fichier(nom)
        w.filter = OWSaveModel.filters[0]
        w.auto_save = True  # enregistre dès que le modèle arrive (ouverture du workflow)
        return pack(w)

    def script(nom, texte):
        w = OWPythonScript.__new__(OWPythonScript, stored_settings={
            "__version__": OWPythonScript.settings_version,
            "scriptLibrary": [{"name": nom, "script": texte, "filename": None}],
            "currentScriptIndex": 0, "scriptText": texte})
        w.__init__()
        return pack(w)

    def test_and_score(train, test):
        ts = OWTestAndScore()
        ts.set_train_data(train)
        ts.set_test_data(test)
        ts.handleNewSignals()
        ts.resampling = OWTestAndScore.TestOnTest
        if not regression:
            ts.class_selection = classe
        return pack(ts)

    def distributions():
        w = OWDistributions()
        w.set_data(donnees)
        if regression:  # distribution de la cible, couleur = type de culture (M3) ou groupe de barrages (M4)
            w.var, w.cvar = donnees.domain.class_var, donnees.domain[conf.get("couleur", "type_culture")]
        else:  # répartition des jeux, couleur = classe
            w.var, w.cvar = jeu, donnees.domain.class_var
        return pack(w)

    def barres():
        if regression:
            dom = Domain([ContinuousVariable("mae"), ContinuousVariable("rmse"), ContinuousVariable("r2"),
                          ContinuousVariable(nom_reference)], metas=[StringVariable("algorithme")])
            w = OWBarPlot()
            w.set_data(Table.from_numpy(dom, [[0.5, 0.5, 0.5, 0.5]], metas=[["x"]]))
            w.selected_var, w.annot_var = dom["mae"], dom.metas[0]
            return pack(w)
        dom = Domain([ContinuousVariable(f"pr_auc_{classe}"), ContinuousVariable(f"rappel_{classe}"),
                      ContinuousVariable(f"precision_{classe}"),
                      ContinuousVariable("f1_macro"), ContinuousVariable("exactitude")],
                     metas=[StringVariable("algorithme")])
        exemple = Table.from_numpy(dom, [[0.5, 0.5, 0.5, 0.5, 0.5]], metas=[["x"]])
        w = OWBarPlot()
        w.set_data(exemple)
        w.selected_var, w.annot_var = dom[conf.get("score_graphe", f"pr_auc_{classe}")], dom.metas[0]
        return pack(w)

    reg = WidgetRegistry()
    Config.widget_discovery(reg).run(Config.widgets_entry_points())
    sch = Scheme(title=conf["titre"], description="Projet MLOps Fellah360 · HydroTwin. Données data.gov.ma (ODbL).")

    def node(cls, titre, pos, props):
        n = SchemeNode(reg.widget(f"{cls.__module__}.{cls.__name__}"), title=titre, position=pos, properties=props)
        sch.add_node(n)
        return n

    def lien(a, sortie, b, entree):
        sch.add_link(SchemeLink(a, a.output_channel(sortie), b, b.input_channel(entree)))

    # 1. Données
    n_f = node(OWFile, f"Données {cle.upper()} ({len(donnees)} lignes)", (40, 520), fichier(f_donnees))
    n_tab = node(OWTable, "Tableau des données", (40, 340), pack(OWTable()))
    n_dist = node(OWDistributions, conf.get("titre_distribution", "Distribution de l'écart par type de culture")
                  if regression
                  else "Répartition train / validation / test", (40, 700), distributions())
    lien(n_f, "Data", n_tab, "Data")
    lien(n_f, "Data", n_dist, "Data")

    # 2. Répartition
    n_jeu, tables = {}, {}
    for i, (nom_jeu, titre) in enumerate(conf["jeux"].items()):
        props, tables[nom_jeu] = selection(nom_jeu)
        n_jeu[nom_jeu] = node(OWSelectRows, titre, (220, 360 + 160 * i), props)
        lien(n_f, "Data", n_jeu[nom_jeu], "Data")
    n_tr = n_jeu["train"]

    # 4. Évaluation (créée avant les algorithmes pour pouvoir les y relier)
    evals = {}
    for j, (nom_jeu, y) in enumerate([("validation", 300), ("test", 820)]):
        titre = conf["jeux"][nom_jeu]
        n_ts = node(OWTestAndScore, f"Test and Score · {titre}", (900, y),
                    test_and_score(tables["train"], tables[nom_jeu]))
        lien(n_tr, "Matching Data", n_ts, "Data")
        lien(n_jeu[nom_jeu], "Matching Data", n_ts, "Test Data")
        texte = (SCRIPT_SCORES_REGRESSION.replace("mae_moyenne_historique", nom_reference) if regression
                 else SCRIPT_SCORES.format(classe=classe))
        n_sc = node(OWPythonScript, f"Scores par algorithme · {nom_jeu}", (1100, y - 150),
                    script("Scores par algorithme", texte))
        n_bar = node(OWBarPlot, f"Graphe des scores · {nom_jeu}", (1300, y - 200), barres())
        n_stab = node(OWTable, f"Tableau des scores · {nom_jeu}", (1300, y - 90), pack(OWTable()))
        lien(n_ts, "Evaluation Results", n_sc, "Object")
        lien(n_sc, "Data", n_bar, "Data")
        lien(n_sc, "Data", n_stab, "Data")
        if not regression:  # matrice de confusion, ROC et calibration n'ont de sens qu'en classification
            n_cm = node(OWConfusionMatrix, f"Matrice de confusion · {nom_jeu}", (1100, y),
                        pack(OWConfusionMatrix()))
            n_roc = node(OWROCAnalysis, f"Courbe ROC « {classe} » · {nom_jeu}", (1300, y + 40),
                         pack(OWROCAnalysis()))
            n_cal = node(OWCalibrationPlot, f"Calibration · {nom_jeu}", (1100, y + 140), pack(OWCalibrationPlot()))
            for n in (n_cm, n_roc, n_cal):
                lien(n_ts, "Evaluation Results", n, "Evaluation Results")
        evals[nom_jeu] = n_ts

    # 3. Algorithmes
    noeud_algo = {}
    for i, (nom, cls, reglages) in enumerate(algorithmes):
        pos = (520, 120 + 160 * i)
        if cls is None:
            r = {**reglages, "params": reglages["params"] + conf.get("params_sklearn", {}).get(nom, "")}
            n = node(OWPythonScript, nom, pos, script(nom, SCRIPT_SKLEARN.format(nom=nom, **r)))
        else:
            n = node(cls, nom, pos, apprenant(cls, nom, {**reglages, **conf.get("reglages", {}).get(nom, {})}))
        lien(n_tr, "Matching Data", n, "Data")  # entraîne le modèle (et déclenche les Python Script à l'ouverture)
        for n_ts in evals.values():
            lien(n, "Learner", n_ts, "Learner")
        n_sv = node(OWSaveModel, f"Sauvegarde · {nom}", (700, 120 + 160 * i), sauvegarde(nom))
        lien(n, "Classifier" if cls is None else "Model", n_sv, "Model")
        noeud_algo[nom] = n

    # 5. Explication (sur la validation, avec le modèle entraîné sur l'entraînement)
    for k, nom in enumerate(conf["expliques"]):
        y = 1180 + 160 * k
        n_sh = node(OWExplainModel, f"Explication SHAP · {nom}", (900, y), pack(OWExplainModel()))
        n_pi = node(OWPermutationImportance, f"Importance par permutation · {nom}", (1100, y),
                    pack(OWPermutationImportance()))
        for n in (n_sh, n_pi):
            lien(noeud_algo[nom], "Model", n, "Model")
            lien(n_jeu["validation"], "Matching Data", n, "Data")

    sch.add_annotation(SchemeTextAnnotation((1500, 40, 520, 360), conf["note"]))
    for texte, rect in [("1 · Données", (20, 250, 160, 30)), ("2 · Répartition", (200, 290, 180, 30)),
                        ("3 · Algorithmes", (500, 60, 200, 30)), ("4 · Évaluation", (900, 10, 200, 30)),
                        ("5 · Explication", (900, 1110, 200, 30))]:
        sch.add_annotation(SchemeTextAnnotation(rect, texte))

    buf = io.BytesIO()
    scheme_to_ows_stream(sch, buf, pretty=True, pickle_fallback=True)
    os.makedirs(os.path.join(dossier_modele(dossier, cle), SOUS_DOSSIER_MODELES), exist_ok=True)
    sortie = os.path.join(dossier_modele(dossier, cle), conf["sortie"])
    with open(sortie, "wb") as f:
        f.write(buf.getvalue())
    print("écrit", sortie, "|", len(algorithmes), "algorithmes |", len(sch.nodes), "widgets |",
          len(sch.links), "liens | lignes :", {k: len(v) for k, v in tables.items()})


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "m1")
