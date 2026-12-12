"""Étape 13 : logique des flows Prefect (sans Kafka, MinIO ni Spark)."""
from __future__ import annotations

from src.flows.flux_flow import periode, retard, statut
from src.flows.modeles_flow import evenements


def test_periode_derniers_jours():
    assert periode(1, None, "2026-12-11") == ("2026-12-11", "2026-12-11")
    assert periode(3, None, "2026-12-11") == ("2026-12-09", "2026-12-11")
    assert periode(3, "2026-10-01", "2026-10-05") == ("2026-10-01", "2026-10-05")


def test_retard_et_statut():
    fin = {"debits": {0: 10, 1: 5}, "barrages": {0: 7}}
    assert retard(fin, {"debits": {"0": 10, "1": 5}, "barrages": {"0": 7}}) == 0
    assert retard(fin, {"debits": {"0": 8}}) == 2 + 5 + 7          # partition absente du checkpoint : tout attend
    assert statut(0, None, 900) == "a_jour"
    assert statut(4, 60, 900) == "en_retard"
    assert statut(4, 1200, 900) == "arrete" and statut(4, None, 900) == "arrete"


def test_evenements_promotion_et_refus():
    res = {"m2_debit": {"version": "6", "promu": True, "porte_qualite": True, "algorithme": "RF",
                        "metriques": {"test": {"rmse": 9.5}},
                        "face_au_champion": {"champion": "5", "valeur_champion": 9.72, "meilleur": True}},
           "m2_crue": {"version": "6", "promu": False, "porte_qualite": True, "algorithme": "RF",
                       "metriques": {"test": {"auc_pr": 0.6}},
                       "face_au_champion": {"champion": "5", "valeur_champion": 0.61, "meilleur": False}},
           "m4_barrages": {"version": "3", "promu": False, "porte_qualite": False, "metriques": {"reel": {"mae": 1}}}}
    evs = {e["modele"]: e for e in evenements(res, ["m2"])}
    assert set(evs) == {"m2_debit", "m2_crue"}                       # m4 non réentraîné : pas d'événement
    assert evs["m2_debit"]["type"] == "promotion" and "9.72" in evs["m2_debit"]["message"]
    assert evs["m2_crue"]["type"] == "promotion_refusee" and "champion en place" in evs["m2_crue"]["message"]
    assert evenements(res, ["m4"])[0]["message"].startswith("porte de qualité non passée")
