"""Génère orange/orange_M1/exploration_saisons.ows en faisant tourner les vrais widgets Orange hors écran.

À lancer avec le Python de VOTRE Orange (ex. /opt/anaconda3/bin/python orange/generer_workflow.py orange) :
le format des réglages change entre versions (3.40 : recent_paths, 3.41 : active_path).
"""
import os, sys, io
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from AnyQt.QtWidgets import QApplication
app = QApplication([])

from Orange.data import Table
from Orange.widgets.utils.filedialogs import RecentPath
from Orange.widgets.data.owfile import OWFile
from Orange.widgets.data.owtable import OWTable
from Orange.widgets.visualize.owdistributions import OWDistributions
from Orange.widgets.visualize.owscatterplot import OWScatterPlot
from Orange.widgets.evaluate.owtestandscore import OWTestAndScore
from Orange.widgets.evaluate.owconfusionmatrix import OWConfusionMatrix
from Orange.widgets.model.owtree import OWTreeLearner
from Orange.widgets.model.owrandomforest import OWRandomForest
from Orange.widgets.model.owlogisticregression import OWLogisticRegression
from Orange.canvas.config import Config
from orangecanvas.registry import WidgetRegistry
from orangecanvas.scheme import Scheme, SchemeNode, SchemeLink, SchemeTextAnnotation
from orangecanvas.scheme.readwrite import scheme_to_ows_stream

DOSSIER = sys.argv[1]                       # .../orange
DOSSIER_MODELE = os.path.join(DOSSIER, "orange_M1")   # un dossier par modèle
os.makedirs(DOSSIER_MODELE, exist_ok=True)
SORTIE = os.path.join(DOSSIER_MODELE, "exploration_saisons.ows")
f_train = os.path.join(DOSSIER, "donnees", "saisons_train.tab")
f_test = os.path.join(DOSSIER, "donnees", "saisons_validation_test.tab")
train, test = Table(f_train), Table(f_test)

def pack(w):
    return w.settingsHandler.pack_data(w)

def fichier(chemin):
    rp = RecentPath(chemin, "basedir", os.path.relpath(chemin, DOSSIER_MODELE))  # chemin relatif au .ows
    w = OWFile.__new__(OWFile, stored_settings={"recent_paths": [rp], "source": OWFile.LOCAL_FILE})
    w.__init__()
    app.processEvents()
    assert w.data is not None and len(w.data) > 0, "le widget File n'a pas chargé " + chemin
    print("File OK :", os.path.basename(chemin), len(w.data), "lignes, cible =", w.data.domain.class_var.name)
    return pack(w)

s = {}
s["file_train"] = fichier(f_train)
s["file_test"] = fichier(f_test)

w = OWTable(); s["table"] = pack(w)

w = OWDistributions(); w.set_data(train); w.handleNewSignals() if hasattr(w, "handleNewSignals") else None
w.var = train.domain["dec"]; w.cvar = train.domain["classe"]
s["dist"] = pack(w)

w = OWScatterPlot(); w.set_data(train); w.handleNewSignals()
w.attr_x = train.domain["nov"]; w.attr_y = train.domain["dec"]; w.attr_color = train.domain["classe"]
s["scatter"] = pack(w)

w = OWTestAndScore()
w.set_train_data(train); w.set_test_data(test); w.handleNewSignals()
w.resampling = OWTestAndScore.TestOnTest
w.class_selection = "seche"
s["test"] = pack(w)

w = OWConfusionMatrix(); s["cm"] = pack(w)
w = OWTreeLearner(); s["tree"] = pack(w)
w = OWRandomForest(); s["rf"] = pack(w)
w = OWLogisticRegression(); s["lr"] = pack(w)

reg = WidgetRegistry()
disc = Config.widget_discovery(reg)
disc.run(Config.widgets_entry_points())

def node(cls, titre, pos, cle):
    d = reg.widget(f"{cls.__module__}.{cls.__name__}")
    n = SchemeNode(d, title=titre, position=pos, properties=s[cle])
    sch.add_node(n); return n

sch = Scheme(title="Fellah360 · exploration des saisons",
             description="Projet MLOps Fellah360 · HydroTwin. Données data.gov.ma (licence ODbL). "
                         "Variables : station + pluie de septembre à décembre (ce qu'on sait au 1er janvier).")
n_tr = node(OWFile, "Saisons - entraînement (≤ 2015)", (80, 220), "file_train")
n_te = node(OWFile, "Saisons - validation + test (2016-2023)", (80, 520), "file_test")
n_tab = node(OWTable, "Tableau", (330, 60), "table")
n_dist = node(OWDistributions, "Pluie de décembre par classe", (330, 180), "dist")
n_sc = node(OWScatterPlot, "Novembre vs décembre", (330, 300), "scatter")
n_tree = node(OWTreeLearner, "Arbre", (330, 420), "tree")
n_rf = node(OWRandomForest, "Forêt aléatoire", (330, 520), "rf")
n_lr = node(OWLogisticRegression, "Régression logistique", (330, 620), "lr")
n_ts = node(OWTestAndScore, "Test and Score (rappel « seche »)", (600, 420), "test")
n_cm = node(OWConfusionMatrix, "Matrice de confusion", (850, 420), "cm")

def lien(a, sortie, b, entree):
    sch.add_link(SchemeLink(a, a.output_channel(sortie), b, b.input_channel(entree)))

for dst in (n_tab, n_dist, n_sc):
    lien(n_tr, "Data", dst, "Data")
lien(n_tr, "Data", n_ts, "Data")
lien(n_te, "Data", n_ts, "Test Data")
for l in (n_tree, n_rf, n_lr):
    lien(l, "Learner", n_ts, "Learner")
lien(n_ts, "Evaluation Results", n_cm, "Evaluation Results")

sch.add_annotation(SchemeTextAnnotation(
    (560, 40, 420, 230),
    "Exploration de M1 (phase 1)\n\n"
    "• Cible : classe de la saison (seche / normale / humide), terciles de chaque station.\n"
    "• Variables : station + pluie sep → dec, ce qu'on sait au 1er janvier.\n"
    "• Entraînement : saisons ≤ 2015 ; test : 2016 → 2023 (« Test on test data »).\n"
    "• À regarder : rappel et précision de la classe « seche » dans Test and Score.\n"
    "• Référence à battre au 1er janvier : rappel « seche » = 1,0 sur 5 cas (petit échantillon) ; "
    "toutes dates confondues : 0,64.\n\n"
    "Données régénérées par : make data"))

buf = io.BytesIO()
scheme_to_ows_stream(sch, buf, pretty=True, pickle_fallback=True)
open(SORTIE, "wb").write(buf.getvalue())
print("écrit", SORTIE, len(buf.getvalue()), "octets")
print("test and score:", s["test"].get("resampling"), [c for c in s["test"].get("context_settings", [])][:1])
