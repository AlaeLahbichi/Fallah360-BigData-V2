"""Exécution « Orange » de M4 : rejoue les algorithmes du workflow m4_tous_algorithmes.ows et exporte le meilleur.

À lancer avec le Python de VOTRE Orange (make orange-m4) :
    /opt/anaconda3/bin/python -I orange/executer_m4.py orange

Les apprenants sont reconstruits à partir des réglages enregistrés dans le .ows : changer un réglage dans Orange,
enregistrer le workflow, puis relancer ce script suffit. Chaque algorithme est entraîné sur le réservoir simulé
(1981-2024) + août 2026 réel ; le meilleur est choisi sur la VALIDATION (septembre 2026 réel, MAE la plus basse),
jamais sur le test (octobre 2026 réel).

Sorties (lues ensuite par « python -m src.train.m4 --outil orange ») :
    reports/orange/m4_orange.json                tous les algorithmes et leurs scores, le meilleur
    reports/orange/m4_orange_predictions.csv     variation de réserve à 7 jours prévue (validation + test)
    orange/orange_M4/m4_orange_modele.pkcls      modèle Orange du meilleur, à côté du workflow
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
    dossier_m4 = os.path.join(dossier, "orange_M4")
    with open(os.path.join(dossier_m4, "m4_tous_algorithmes.ows"), "rb") as f:
        desc = parse_ows_stream(f)
    noeuds = {n.id: n for n in desc.nodes}
    os.chdir(dossier)

    complet = Table(os.path.join("donnees", "m4_complet.tab"))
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
        p = np.asarray(modele(vt), dtype=float)
        r = {"algorithme": nom}
        for j in ["validation", "test"]:
            r[f"mae_{j}"] = round(float(np.mean(np.abs(p[jeu == j] - vrai[jeu == j]))), 4)
        resultats.append(r)
        modeles[nom] = (modele, p)
        print(f"{nom:32s} MAE validation {r['mae_validation']:6.3f}  test {r['mae_test']:6.3f} Mm³")

    meilleur = min(resultats, key=lambda r: r["mae_validation"])["algorithme"]
    modele, p = modeles[meilleur]

    sortie = os.path.join("..", "reports", "orange")
    os.makedirs(sortie, exist_ok=True)
    barrage_var = vt.domain["barrage"]
    barrages = [barrage_var.values[int(v)] for v in vt.get_column("barrage")]
    dates = vt.get_column("date")
    with open(os.path.join(sortie, "m4_orange_predictions.csv"), "w", encoding="utf-8") as f:
        f.write("barrage,date,jeu,variation_future_7j,prevu\n")
        for i in range(len(vt)):
            f.write(f"{barrages[i]},{dates[i]},{jeu[i]},{vrai[i]:.4f},{p[i]:.4f}\n")
    try:  # un modèle venant d'un Python Script a une classe définie dans le script : cloudpickle l'emporte
        contenu = pickle.dumps(modele)
    except Exception:  # noqa: BLE001
        import cloudpickle

        contenu = cloudpickle.dumps(modele)
    with open(os.path.join(dossier_m4, "m4_orange_modele.pkcls"), "wb") as f:
        f.write(contenu)
    with open(os.path.join(sortie, "m4_orange.json"), "w") as f:
        json.dump({"meilleur": meilleur, "version_orange": Orange.__version__,
                   "critere": "validation : MAE de la variation de réserve à 7 jours (Mm³)",
                   "algorithmes": resultats}, f, indent=2, ensure_ascii=False)
    print("meilleur sur la validation :", meilleur, "→", os.path.abspath(sortie))


if __name__ == "__main__":
    main(os.path.abspath(sys.argv[1]))
