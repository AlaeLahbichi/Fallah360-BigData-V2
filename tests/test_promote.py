"""Phase 5 · porte de qualité : meilleur que le champion, équité (Fairlearn), calibration ; un challenger
volontairement dégradé est refusé avec la raison."""
import numpy as np
import pandas as pd

from src.train.promote import REGLES, calibration, equite, meilleur_que, raisons_echec
from src.train.registre_m4 import cle_selection as cle_m4

CONF = {"jeu_audit": "test", "seuil_equite": 0.15, "effectif_min_groupe": 5, "couverture_cible": 0.80,
        "tolerance_couverture": 0.10, "tolerance_probabilite": 0.10}


def barrages(erreur_petit: float, largeur: float, n: int = 100, graine: int = 0) -> pd.DataFrame:
    """Prédictions M4 factices : 2 groupes de même capacité, erreur choisie par groupe."""
    rng = np.random.default_rng(graine)
    groupe = np.repeat(["grand", "petit"], n)
    obs = rng.uniform(20, 40, 2 * n)
    erreur = np.where(groupe == "grand", 0.5, erreur_petit) * rng.choice([-1, 1], 2 * n)
    prevu = obs + erreur
    return pd.DataFrame({"jeu": "test", "groupe": groupe, "capacite_mm3": 50.0, "reserve_j7": obs,
                         "reserve_prevue": prevu, "reserve_bas": prevu - largeur, "reserve_haut": prevu + largeur})


def test_un_bon_modele_passe_la_porte():
    pred = barrages(erreur_petit=0.5, largeur=0.6)
    e, c = equite(pred, REGLES["m4"], CONF), calibration(pred, REGLES["m4"], CONF)
    assert e["ok"] and e["ecart"] == 0 and not c["ok"]          # fourchette ±0,6 : couvre 100 % (trop large)
    hors = np.r_[[0.0] * 160, [10.0] * 40]                      # 40 fourchettes sur 200 décalées : 80 % couverts
    c = calibration(pred.assign(reserve_bas=pred.reserve_bas + hors, reserve_haut=pred.reserve_haut + hors),
                    REGLES["m4"], CONF)
    assert c["ok"] and c["couverture"] == 0.8
    assert raisons_echec({"meilleur": True, "equite": e, "calibration": c}, CONF) == []


def test_challenger_degrade_refuse_avec_la_raison():
    champion = {"run_id": "a", "mae_validation": 0.68, "rmse_validation": 1.7}
    degrade = {"run_id": "b", "mae_validation": 0.99, "rmse_validation": 2.0}
    pred = barrages(erreur_petit=2.0, largeur=0.1)          # injuste envers les petits barrages, fourchette trop étroite
    controles = {"meilleur": meilleur_que(degrade, champion, cle_m4),
                 "equite": equite(pred, REGLES["m4"], CONF), "calibration": calibration(pred, REGLES["m4"], CONF)}
    raisons = raisons_echec(controles, CONF)
    assert len(raisons) == 3
    assert raisons[0] == "pas meilleur que @champion"
    assert raisons[1].startswith("écart entre groupes") and raisons[2].startswith("couverture 0.00")


def test_a_egalite_le_champion_reste():
    champion = {"run_id": "a", "mae_validation": 0.68, "rmse_validation": 1.7}
    assert not meilleur_que({**champion, "run_id": "b"}, champion, cle_m4)
    assert meilleur_que({"run_id": "c", "mae_validation": 0.60, "rmse_validation": 1.9}, champion, cle_m4)
    assert meilleur_que(champion, None, cle_m4)                 # pas encore de champion


def test_equite_classification_et_groupe_non_mesurable():
    x = pd.DataFrame({"jeu": "test", "station": ["a"] * 10 + ["b"] * 10,
                      "crue": ["oui"] * 8 + ["non"] * 2 + ["oui"] * 6 + ["non"] * 4,
                      "prevu": ["oui"] * 8 + ["non"] * 2 + ["oui"] * 3 + ["non"] * 7})
    e = equite(x, REGLES["m2"], CONF)
    assert e["mesurable"] and np.isclose(e["ecart"], 0.5) and not e["ok"]
    peu = x.assign(crue=["oui"] * 8 + ["non"] * 2 + ["oui"] * 2 + ["non"] * 8)    # 2 crues à « b » : trop peu
    e = equite(peu, REGLES["m2"], CONF)
    assert not e["mesurable"] and e["ok"] and e["ecart"] is None
    assert raisons_echec({"meilleur": True, "equite": e, "calibration": {"type": "fourchette", "ok": True}},
                         CONF) == []


def test_calibration_probabilite_m1():
    x = pd.DataFrame({"jeu": "test", "classe": ["seche"] * 3 + ["normale"] * 7, "p_seche": [0.3] * 10})
    assert calibration(x, REGLES["m1"], CONF)["ok"]
    assert not calibration(x.assign(p_seche=0.9), REGLES["m1"], CONF)["ok"]


def test_le_champion_ne_se_compare_pas_a_lui_meme():
    ok = {"mesurable": True, "ok": True, "ecart": 0.0}
    cal = {"type": "fourchette", "ok": True, "couverture": 0.8}
    assert raisons_echec({"meilleur": False, "equite": ok, "calibration": cal}, CONF, est_champion=True) == []


def test_refus_signale_a_node_red_sans_nodered_url(monkeypatch):
    """Recette phase 10 : sans NODERED_URL dans .env, un refus de promotion n'atteignait pas l'équipe."""
    import json
    import urllib.request

    from src.train import promote

    envois = []
    monkeypatch.delenv("NODERED_URL", raising=False)
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout: envois.append(req))
    promote.alerter("m4_barrages : challenger v2 refusé (écart entre groupes 0.36 > 0.15)", {"outil": "flaml"})
    assert len(envois) == 1 and envois[0].full_url == "http://localhost:1880/evenement"
    corps = json.loads(envois[0].data)
    assert (corps["type"], corps["niveau"], corps["source"]) == ("promotion_refusee", "alerte", "promote")
    assert corps["details"] == {"outil": "flaml"}
