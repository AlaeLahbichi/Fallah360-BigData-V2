"""Étapes 4 et 5 : format des messages du producteur Kafka et ordre du rejeu (sans Kafka ni Spark)."""
from __future__ import annotations

import json
from datetime import date

import numpy as np
import pandas as pd

from src.stream.producteur import message, par_jour, rejouer, une_mesure_par_jour, valeur_json


def test_valeur_json_convertit_numpy_nan_et_dates():
    assert valeur_json(np.float64(1.5)) == 1.5
    assert valeur_json(np.bool_(True)) is True
    assert valeur_json(float("nan")) is None
    assert valeur_json(pd.Timestamp("2026-08-01")) == "2026-08-01"
    assert valeur_json(date(2026, 8, 1)) == "2026-08-01"


def test_message_debit():
    cle, valeur = message("debits", {"lieu": "ait_melloul", "date": date(2026, 8, 1), "debit_m3s": np.float64(0.3),
                                     "crue": np.bool_(False), "qualite": "mesure", "source": "reel"},
                          "2026-12-12T10:00:00+00:00")
    corps = json.loads(valeur)
    assert cle == "ait_melloul"
    assert corps["id"] == "ait_melloul|2026-08-01"
    assert corps["type"] == "debits"
    assert corps["debit_m3s"] == 0.3 and corps["crue"] is False
    assert corps["envoye_le"] == "2026-12-12T10:00:00+00:00"


def test_une_mesure_par_jour_garde_la_reelle():
    df = pd.DataFrame({"lieu": ["a", "a", "a"], "date": [date(2026, 8, 1)] * 2 + [date(2026, 8, 2)],
                       "reserve_mm3": [10.0, 11.0, 12.0], "source": ["simule", "reel", "simule"]})
    res = une_mesure_par_jour(df)
    assert len(res) == 2
    assert res.loc[res["date"] == date(2026, 8, 1), "source"].item() == "reel"


def test_par_jour_dans_l_ordre():
    tables = {
        "debits": pd.DataFrame({"lieu": ["s"] * 2, "date": [date(2026, 8, 2), date(2026, 8, 1)]}),
        "barrages": pd.DataFrame({"lieu": ["b"], "date": [date(2026, 8, 1)]}),
    }
    jours = list(par_jour(tables))
    assert [j for j, _ in jours] == ["2026-08-01", "2026-08-02"]
    assert len(jours[0][1]) == 2 and len(jours[1][1]) == 1


class FauxProducteur:
    def __init__(self):
        self.envois = []

    def produce(self, topic, key, value, on_delivery):
        self.envois.append((topic, key.decode(), json.loads(value)))
        on_delivery(None, None)

    def poll(self, _):
        return 0

    def flush(self, _):
        return 0


def test_rejouer_envoie_chaque_mesure_dans_son_topic():
    tables = {
        "debits": pd.DataFrame({"lieu": ["s"], "date": [date(2026, 8, 1)], "debit_m3s": [1.0], "crue": [False],
                                "qualite": ["mesure"], "source": ["reel"]}),
        "barrages": pd.DataFrame({"lieu": ["b", "b"], "date": [date(2026, 8, 1), date(2026, 8, 2)],
                                  "reserve_mm3": [5.0, 6.0], "taux_remplissage_pct": [50.0, 60.0],
                                  "source": ["reel", "reel"]}),
    }
    p = FauxProducteur()
    bilan = rejouer(tables, {"debits": "debits", "barrages": "barrages"}, vitesse=0, producteur=p)
    assert bilan == {"jours": 2, "debits": 1, "barrages": 2}
    assert [(t, k) for t, k, _ in p.envois] == [("barrages", "b"), ("debits", "s"), ("barrages", "b")]
