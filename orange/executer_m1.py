"""Exécution « Orange » de M1 : rejoue les algorithmes du workflow m1_tous_algorithmes.ows et exporte le meilleur.

À lancer avec le Python de VOTRE Orange (make orange-m1) :
    /opt/anaconda3/bin/python -I orange/executer_m1.py orange

Les apprenants sont reconstruits à partir des réglages enregistrés dans le .ows : changer un réglage dans Orange,
enregistrer le workflow, puis relancer ce script suffit. Chaque algorithme est entraîné sur les saisons ≤ 2015 ;
le meilleur est choisi sur la VALIDATION (précision « seche » ≥ 0,50, puis rappel « seche », puis F1), jamais
sur le test.

Sorties (lues ensuite par « python -m src.train.train --outil orange ») :
    reports/orange/m1_orange.json                tous les algorithmes et leurs scores, le meilleur
    reports/orange/m1_orange_predictions.csv     prédictions du meilleur (validation + test)
    orange/orange_M1/m1_orange_modele.pkcls      modèle Orange du meilleur, à côté du workflow
                                                 (ouvrable dans Orange par le widget Load Model)
"""
import importlib
import json
import os
import pickle
import sys

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from AnyQt.QtWidgets import QApplication

app = QApplication([])

import numpy as np
import Orange
from Orange.data import Table
from orangecanvas.scheme import readwrite
from orangecanvas.scheme.readwrite import parse_ows_stream

CLASSES = ["seche", "normale", "humide"]


def scores(vrai, prevu):
    vrai, prevu = np.asarray(vrai), np.asarray(prevu)
    vp = np.sum((vrai == "seche") & (prevu == "seche"))
    rappel = vp / max(np.sum(vrai == "seche"), 1)
    precision = vp / max(np.sum(prevu == "seche"), 1)
    f1s = []
    for c in CLASSES:
        tp = np.sum((vrai == c) & (prevu == c))
        p = tp / max(np.sum(prevu == c), 1)
        r = tp / max(np.sum(vrai == c), 1)
        f1s.append(0 if p + r == 0 else 2 * p * r / (p + r))
    return {"rappel_seche": round(float(rappel), 4), "precision_seche": round(float(precision), 4),
            "f1_macro": round(float(np.mean(f1s)), 4)}


def main(dossier):
    dossier_m1 = os.path.join(dossier, "orange_M1")
    ows = os.path.join(dossier_m1, "m1_tous_algorithmes.ows")
    desc = parse_ows_stream(open(ows, "rb"))
    noeuds = {n.id: n for n in desc.nodes}
    os.chdir(dossier)

    def widget(n):
        mod, cls = n.qualified_name.rsplit(".", 1)
        C = getattr(importlib.import_module(mod), cls)
        w = C.__new__(C, stored_settings=readwrite.loads(n.data.data, n.data.format))
        w.__init__()
        app.processEvents()
        return w

    complet = Table(os.path.join("donnees", "m1_complet.tab"))  # même découpage que le workflow : colonne « jeu »
    jeu_var = complet.domain["jeu"]
    jeux = np.array([jeu_var.values[int(v)] for v in complet.get_column("jeu")])
    train = complet[jeux == "train"]
    vt = complet[np.isin(jeux, ["validation", "test"])]

    # seuls les widgets qui envoient un apprenant (« Learner ») comptent : algorithmes et Stacking
    sources = {lien.source_node_id for lien in desc.links if lien.source_channel == "Learner"}
    W = {i: widget(noeuds[i]) for i in sources}
    apprenant_de = {}
    for i in sources:
        n = noeuds[i]
        if n.qualified_name.endswith("OWPythonScript"):  # exécute le script comme Orange à l'arrivée des données
            espace = {"in_data": train, "in_datas": [train]}
            exec(readwrite.loads(n.data.data, n.data.format)["scriptText"], espace)  # noqa: S102 (notre script)
            apprenant_de[i] = espace["out_learner"]
        elif hasattr(W[i], "learner"):
            apprenant_de[i] = W[i].learner
    compteur = {}
    for lien in desc.links:  # le Stacking reçoit ses apprenants
        if lien.sink_channel == "Learners":
            k = compteur.setdefault(lien.sink_node_id, 0)
            W[lien.sink_node_id].insert_learner(k, apprenant_de[lien.source_node_id])
            compteur[lien.sink_node_id] += 1
    for i in compteur:
        W[i].handleNewSignals()
        app.processEvents()
        apprenant_de[i] = W[i].learner

    def texte(nom):  # colonne discrète → ses valeurs en texte (get_column renvoie des numéros)
        var = vt.domain[nom]
        return np.array([var.values[int(v)] for v in vt.get_column(nom)])

    jeu = texte("jeu")
    vrai = np.array([vt.domain.class_var.values[int(v)] for v in vt.Y])
    ordre = [list(train.domain.class_var.values).index(c) for c in CLASSES]

    ts = next(i for i, n in noeuds.items() if n.qualified_name.endswith("OWTestAndScore"))
    apprenants = [(noeuds[l.source_node_id].title, apprenant_de[l.source_node_id])
                  for l in desc.links if l.sink_node_id == ts and l.sink_channel == "Learner"]

    resultats, modeles = [], {}
    for nom, apprenant in apprenants:
        modele = apprenant(train)
        proba = modele(vt, modele.Probs)[:, ordre]
        prevu = np.array(CLASSES)[proba.argmax(axis=1)]
        r = {"algorithme": nom}
        for j in ["validation", "test"]:
            r.update({f"{k}_{j}": v for k, v in scores(vrai[jeu == j], prevu[jeu == j]).items()})
        resultats.append(r)
        modeles[nom] = (modele, proba, prevu)
        print(f"{nom:48s} val rappel {r['rappel_seche_validation']:.2f}  test rappel {r['rappel_seche_test']:.2f}")

    def cle(r):
        return r["precision_seche_validation"] >= 0.5, r["rappel_seche_validation"], r["f1_macro_validation"]

    meilleur = max(resultats, key=cle)["algorithme"]
    modele, proba, prevu = modeles[meilleur]

    sortie = os.path.join("..", "reports", "orange")
    os.makedirs(sortie, exist_ok=True)
    stations, dates = texte("station"), texte("date_decision")
    saisons = [str(int(float(v))) for v in vt.get_column("saison")]
    lignes = ["station,saison,date_decision,jeu,classe,prevu,p_seche,p_normale,p_humide"]
    for i in range(len(vt)):
        lignes.append(",".join([stations[i], saisons[i], dates[i], jeu[i], vrai[i], prevu[i]]
                               + [f"{p:.4f}" for p in proba[i]]))
    with open(os.path.join(sortie, "m1_orange_predictions.csv"), "w") as f:
        f.write("\n".join(lignes) + "\n")
    try:  # un modèle venant d'un Python Script a une classe définie dans le script : cloudpickle l'emporte avec lui
        contenu = pickle.dumps(modele)
    except Exception:  # noqa: BLE001
        import cloudpickle

        contenu = cloudpickle.dumps(modele)
    with open(os.path.join(dossier_m1, "m1_orange_modele.pkcls"), "wb") as f:
        f.write(contenu)
    with open(os.path.join(sortie, "m1_orange.json"), "w") as f:
        json.dump({"meilleur": meilleur, "version_orange": Orange.__version__,
                   "critere": "validation : précision « seche » ≥ 0,50, puis rappel « seche », puis F1 macro",
                   "algorithmes": resultats}, f, indent=2, ensure_ascii=False)
    print("meilleur sur la validation :", meilleur, "→", os.path.abspath(sortie))


if __name__ == "__main__":
    main(os.path.abspath(sys.argv[1]))
