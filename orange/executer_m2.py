"""Exécution « Orange » de M2 : rejoue les algorithmes du workflow m2_tous_algorithmes.ows et exporte le meilleur.

À lancer avec le Python de VOTRE Orange (make orange-m2) :
    /opt/anaconda3/bin/python -I orange/executer_m2.py orange

Les apprenants sont reconstruits à partir des réglages enregistrés dans le .ows : changer un réglage dans Orange,
enregistrer le workflow, puis relancer ce script suffit. Chaque algorithme est entraîné sur les saisons ≤ 2015 ;
le meilleur est choisi sur la VALIDATION (PR-AUC « crue »), jamais sur le test.

Sorties (lues ensuite par « python -m src.train.m2 --outil orange ») :
    reports/orange/m2_orange.json                tous les algorithmes et leurs scores, le meilleur
    reports/orange/m2_orange_predictions.csv     probabilité de crue du meilleur (validation + test)
    orange/orange_M2/m2_orange_modele.pkcls      modèle Orange du meilleur, à côté du workflow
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


def pr_auc(vrai, score):
    """Précision moyenne (aire sous la courbe précision-rappel), comme scikit-learn."""
    ordre = np.argsort(-score, kind="mergesort")
    y = np.asarray(vrai)[ordre].astype(int)
    if y.sum() == 0:
        return float("nan")
    precision = np.cumsum(y) / np.arange(1, len(y) + 1)
    return round(float((precision * y).sum() / y.sum()), 4)


def main(dossier):
    dossier_m2 = os.path.join(dossier, "orange_M2")
    with open(os.path.join(dossier_m2, "m2_tous_algorithmes.ows"), "rb") as f:
        desc = parse_ows_stream(f)
    noeuds = {n.id: n for n in desc.nodes}
    os.chdir(dossier)

    complet = Table(os.path.join("donnees", "m2_complet.tab"))
    jeu_var = complet.domain["jeu"]
    jeux = np.array([jeu_var.values[int(v)] for v in complet.get_column("jeu")])
    train = complet[jeux == "train"]
    vt = complet[np.isin(jeux, ["validation", "test"])]
    jeu = jeux[np.isin(jeux, ["validation", "test"])]

    def reglages(n):
        return readwrite.loads(n.data.data, n.data.format)

    def apprenant(n):
        if n.qualified_name.endswith("OWPythonScript"):  # exécute le script comme Orange à l'arrivée des données
            espace = {"in_data": None, "in_datas": []}
            exec(reglages(n)["scriptText"], espace)  # noqa: S102 (notre script)
            return espace["out_learner"]
        mod, cls = n.qualified_name.rsplit(".", 1)
        C = getattr(importlib.import_module(mod), cls)
        w = C.__new__(C, stored_settings=reglages(n))
        w.__init__()
        app.processEvents()
        return w.learner

    ts = next(i for i, n in noeuds.items() if n.qualified_name.endswith("OWTestAndScore"))
    apprenants = [(noeuds[l.source_node_id].title, apprenant(noeuds[l.source_node_id]))
                  for l in desc.links if l.sink_node_id == ts and l.sink_channel == "Learner"]

    k = list(train.domain.class_var.values).index("oui")
    vrai = np.array([vt.domain.class_var.values[int(v)] for v in vt.Y]) == "oui"
    resultats, modeles = [], {}
    for nom, a in apprenants:
        modele = a(train)
        p = modele(vt, modele.Probs)[:, k]
        r = {"algorithme": nom}
        for j in ["validation", "test"]:
            r[f"pr_auc_crue_{j}"] = pr_auc(vrai[jeu == j], p[jeu == j])
        resultats.append(r)
        modeles[nom] = (modele, p)
        print(f"{nom:28s} PR-AUC crue validation {r['pr_auc_crue_validation']:.3f}  test {r['pr_auc_crue_test']:.3f}")

    meilleur = max(resultats, key=lambda r: r["pr_auc_crue_validation"])["algorithme"]
    modele, p = modeles[meilleur]

    sortie = os.path.join("..", "reports", "orange")
    os.makedirs(sortie, exist_ok=True)
    stations = [vt.domain["station"].values[int(v)] for v in vt.get_column("station")]
    dates = vt.get_column("date")
    lignes = ["station,date,jeu,crue,p_crue"]
    for i in range(len(vt)):
        lignes.append(f"{stations[i]},{dates[i]},{jeu[i]},{'oui' if vrai[i] else 'non'},{p[i]:.4f}")
    with open(os.path.join(sortie, "m2_orange_predictions.csv"), "w") as f:
        f.write("\n".join(lignes) + "\n")
    try:  # un modèle venant d'un Python Script a une classe définie dans le script : cloudpickle l'emporte
        contenu = pickle.dumps(modele)
    except Exception:  # noqa: BLE001
        import cloudpickle

        contenu = cloudpickle.dumps(modele)
    with open(os.path.join(dossier_m2, "m2_orange_modele.pkcls"), "wb") as f:
        f.write(contenu)
    with open(os.path.join(sortie, "m2_orange.json"), "w") as f:
        json.dump({"meilleur": meilleur, "version_orange": Orange.__version__,
                   "critere": "validation : PR-AUC « crue » (débit de J+1 ≥ 10 m³/s)",
                   "algorithmes": resultats}, f, indent=2, ensure_ascii=False)
    print("meilleur sur la validation :", meilleur, "→", os.path.abspath(sortie))


if __name__ == "__main__":
    main(os.path.abspath(sys.argv[1]))
