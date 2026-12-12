"""Étape 7 : outils d'évaluation (bootstrap par blocs, compétence, F-bêta), sans Spark."""
from __future__ import annotations

import numpy as np
import pandas as pd

from src.spark.entrainement import _f, bootstrap, competence


def test_competence():
    assert competence(9.0, 10.0) == 0.1 and competence(11.0, 10.0) == -0.1 and competence(1.0, 0.0) == 0.0


def test_f_beta_favorise_le_rappel():
    y = np.array([1, 1, 0, 0])
    tout_alerter = np.array([True, True, True, True])        # rappel 1, précision 0,5
    assert _f(y, tout_alerter, 2) > _f(y, tout_alerter, 1)


def test_bootstrap_par_blocs():
    rng = np.random.default_rng(0)
    pdf = pd.DataFrame({"bloc": np.repeat(np.arange(40), 10), "erreur_m": rng.normal(0, 1, 400),
                        "erreur_p": rng.normal(0, 1, 400) * 2})
    ic = bootstrap(pdf, "bloc", lambda d: float(np.mean(np.abs(d.erreur_m)) - np.mean(np.abs(d.erreur_p))), 300, 1)
    assert ic["blocs"] == 40 and ic["ic95"][0] <= ic["ecart"] <= ic["ic95"][1] and ic["ic95"][1] < 0
    assert ic["part_tirages_ecart_negatif"] == 1.0
