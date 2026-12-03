"""Exécution « Orange » de M3 : rejoue les algorithmes du workflow m3_tous_algorithmes.ows et exporte le meilleur.

À lancer avec le Python de VOTRE Orange (make orange-m3) :
    /opt/anaconda3/bin/python -I orange/executer_m3.py orange

Les apprenants sont reconstruits à partir des réglages enregistrés dans le .ows : changer un réglage dans Orange,
enregistrer le workflow, puis relancer ce script suffit. Chaque algorithme est entraîné sur les saisons
2010/11–2017/18 ; le meilleur est choisi sur la VALIDATION (MAE la plus basse), jamais sur le test.

Sorties (lues ensuite par « python -m src.train.m3 --outil orange ») :
    reports/orange/m3_orange.json                tous les algorithmes et leurs scores, le meilleur
    reports/orange/m3_orange_predictions.csv     écart de rendement prévu par le meilleur (validation + test)
    orange/orange_M3/m3_orange_modele.pkcls      modèle Orange du meilleur, à côté du workflow
"""
import importlib
import json
import os
import pickle
import sys

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from AnyQt.QtWidgets import QApplication

app = QApplication([])

import numpy as np  # noqa: E402  (Qt doit démarrer avant Orange)
import Orange  # noqa: E402
from Orange.data import Table  # noqa: E402
from orangecanvas.scheme import readwrite  # noqa: E402
from orangecanvas.scheme.readwrite import parse_ows_stream  # noqa: E402


def main(dossier):
    dossier_m3 = os.path.join(dossier, "orange_M3")
    with open(os.path.join(dossier_m3, "m3_tous_algorithmes.ows"), "rb") as f:
        desc = parse_ows_stream(f)
    noeuds = {n.id: n for n in desc.nodes}
    os.chdir(dossier)

    complet = Table(os.path.join("donnees", "m3_complet.tab"))
    jeu_var = complet.domain["jeu"]
    jeux = np.array([jeu_var.values[int(v)] for v in complet.get_column("jeu")])
    train = complet[jeux == "train"]
    vt = complet[np.isin(jeux, ["validation", "test"])]
    jeu = jeux[np.isin(jeux, ["validation", "test"])]
    vrai = vt.Y.astype(float)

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
    apprenants = [(noeuds[lk.source_node_id].title, apprenant(noeuds[lk.source_node_id]))
                  for lk in desc.links if lk.sink_node_id == ts and lk.sink_channel == "Learner"]

    resultats, modeles = [], {}
    for nom, a in apprenants:
        modele = a(train)
        p = np.clip(np.asarray(modele(vt), dtype=float), -100, 100)
        r = {"algorithme": nom}
        for j in ["validation", "test"]:
            r[f"mae_{j}"] = round(float(np.mean(np.abs(p[jeu == j] - vrai[jeu == j]))), 3)
        resultats.append(r)
        modeles[nom] = (modele, p)
        print(f"{nom:32s} MAE validation {r['mae_validation']:6.2f}  test {r['mae_test']:6.2f}")

    meilleur = min(resultats, key=lambda r: r["mae_validation"])["algorithme"]
    modele, p = modeles[meilleur]

    sortie = os.path.join("..", "reports", "orange")
    os.makedirs(sortie, exist_ok=True)
    produits = vt.get_column("produit")
    saisons = vt.get_column("saison").astype(int)
    with open(os.path.join(sortie, "m3_orange_predictions.csv"), "w", encoding="utf-8") as f:
        f.write("produit,saison,jeu,ecart_rendement_pct,prevu\n")
        for i in range(len(vt)):
            nom_produit = str(produits[i]).replace('"', "'")
            f.write(f'"{nom_produit}",{saisons[i]},{jeu[i]},{vrai[i]:.2f},{p[i]:.3f}\n')
    try:  # un modèle venant d'un Python Script a une classe définie dans le script : cloudpickle l'emporte
        contenu = pickle.dumps(modele)
    except Exception:  # noqa: BLE001
        import cloudpickle

        contenu = cloudpickle.dumps(modele)
    with open(os.path.join(dossier_m3, "m3_orange_modele.pkcls"), "wb") as f:
        f.write(contenu)
    with open(os.path.join(sortie, "m3_orange.json"), "w") as f:
        json.dump({"meilleur": meilleur, "version_orange": Orange.__version__,
                   "critere": "validation : MAE de l'écart de rendement (points de %)",
                   "algorithmes": resultats}, f, indent=2, ensure_ascii=False)
    print("meilleur sur la validation :", meilleur, "→", os.path.abspath(sortie))


if __name__ == "__main__":
    main(os.path.abspath(sys.argv[1]))
