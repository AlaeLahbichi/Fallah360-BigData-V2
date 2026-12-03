"""M0 : générateur stochastique de pluie journalière (chaîne de Markov + loi gamma), par station et par mois.

Ce qu'il apprend (saisons d'entraînement complètes seulement) :
  p01 = P(pluie aujourd'hui | sec hier)   p11 = P(pluie aujourd'hui | pluie hier)
  loi gamma (forme k, échelle θ) de la quantité tombée un jour de pluie
  (moins de 15 jours de pluie dans un mois → loi gamma de toute la saison de la station)

Ce qu'il produit : à une date de décision, il simule 1 000 fins de saison possibles à partir de la pluie déjà
tombée. La part des simulations sous le tercile bas donne P(saison sèche), etc. C'est une prévision M1
probabiliste, comparée aux autres sur les mêmes lignes de validation et de test.

Usage : python -m src.train.m0 [--sans-mlflow]
"""
from __future__ import annotations

import argparse
import json
import logging
import tempfile
from datetime import date, timedelta
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import yaml
from scipy import stats
from sklearn.metrics import log_loss

from src.train.modele import CLASSES

try:
    import mlflow.pyfunc

    _Base = mlflow.pyfunc.PythonModel
except ImportError:  # pragma: no cover
    _Base = object

log = logging.getLogger("m0")


# ---------------------------------------------------------------- apprentissage

def ajuster(pluie: pd.DataFrame, seuil: float, min_jours: int) -> pd.DataFrame:
    """Paramètres par station et mois, à partir de séries journalières (station, date, pluie_mm)."""
    lignes = []
    for station, g in pluie.sort_values("date").groupby("station"):
        g = g.set_index("date").pluie_mm
        hier = g.shift(1, freq="D").reindex(g.index)
        ok = g.notna() & hier.notna()
        pluvieux, pluvieux_hier = g >= seuil, hier >= seuil
        quantites = g[g >= seuil]
        k_tout, _, theta_tout = stats.gamma.fit(quantites, floc=0)
        for mois in range(1, 13):
            dans = ok & (g.index.month == mois)
            sec_avant, pluie_avant = dans & ~pluvieux_hier, dans & pluvieux_hier
            q = quantites[quantites.index.month == mois]
            if len(q) >= min_jours:
                k, _, theta = stats.gamma.fit(q, floc=0)
            else:
                k, theta = k_tout, theta_tout
            lignes.append({
                "station": station, "mois": mois,
                # lissage (+0,5 / +1) : pas de probabilité exactement nulle en été
                "p01": (pluvieux[sec_avant].sum() + 0.5) / (sec_avant.sum() + 1),
                "p11": (pluvieux[pluie_avant].sum() + 0.5) / (pluie_avant.sum() + 1),
                "k": k, "theta": theta, "n_jours_pluie": len(q), "gamma_du_mois": len(q) >= min_jours,
            })
    return pd.DataFrame(lignes)


# ---------------------------------------------------------------- simulation

def jours_restants(mmjj: str) -> np.ndarray:
    """Mois de chaque jour, de la date de décision au 31 août (année non bissextile de référence)."""
    mois, jour = map(int, mmjj.split("-"))
    debut = date(2001 if mois >= 9 else 2002, mois, jour)
    n = (date(2002, 8, 31) - debut).days + 1
    return np.array([(debut + timedelta(days=i)).month for i in range(n)])


def simuler(par: pd.DataFrame, mois_jours: np.ndarray, pluie_hier: bool, n: int,
            rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """n trajectoires : cumul et nombre de jours de pluie sur la période. `par` = paramètres d'UNE station."""
    p = par.set_index("mois")
    p01, p11 = p.p01.to_numpy(), p.p11.to_numpy()
    k, theta = p.k.to_numpy(), p.theta.to_numpy()
    etat = np.full(n, pluie_hier)
    cumul = np.zeros(n)
    nb = np.zeros(n, dtype=int)
    for m in mois_jours:
        i = m - 1
        etat = rng.random(n) < np.where(etat, p11[i], p01[i])
        cumul += np.where(etat, rng.gamma(k[i], theta[i], n), 0.0)
        nb += etat
    return cumul, nb


def probabilites(par: pd.DataFrame, t33: float, t67: float, mmjj: str, cumul_obs: float, pluie_hier: bool,
                 n: int, graine: int) -> dict:
    sim, _ = simuler(par, jours_restants(mmjj), pluie_hier, n, np.random.default_rng(graine))
    final = cumul_obs + sim
    p_seche, p_humide = np.mean(final <= t33), np.mean(final >= t67)
    q10, q50, q90 = np.percentile(final, [10, 50, 90])
    return {"p_seche": p_seche, "p_normale": 1 - p_seche - p_humide, "p_humide": p_humide,
            "cumul_final_p10": q10, "cumul_final_p50": q50, "cumul_final_p90": q90}


class GenerateurPluie(_Base):
    """Enveloppe MLflow. Entrée : station, date_decision (mm-jj), cumul_mm, pluie_veille_mm.
    Sortie : classe, p_seche, p_normale, p_humide, cumul_final_p10/p50/p90 (mm)."""

    def __init__(self, parametres: pd.DataFrame, terciles: dict, n: int, graine: int, seuil: float):
        self.parametres, self.terciles, self.n, self.graine, self.seuil = parametres, terciles, n, graine, seuil

    def predict(self, context, model_input: pd.DataFrame, params=None) -> pd.DataFrame:
        lignes = []
        for r in model_input.itertuples():
            t33, t67 = self.terciles[r.station]
            lignes.append(probabilites(self.parametres[self.parametres.station == r.station], t33, t67,
                                       r.date_decision, r.cumul_mm, (r.pluie_veille_mm or 0) >= self.seuil,
                                       self.n, self.graine))
        out = pd.DataFrame(lignes, index=model_input.index)
        out.insert(0, "classe", np.array(CLASSES)[out[[f"p_{c}" for c in CLASSES]].to_numpy().argmax(axis=1)])
        return out


# ---------------------------------------------------------------- évaluation

def entrees_m1(features: pd.DataFrame, pluie: pd.DataFrame) -> pd.DataFrame:
    """Lignes M1 étiquetées + pluie de la veille de la date de décision."""
    f = features[features.classe != ""].copy()
    mois = f.date_decision.str[:2].astype(int)
    jour = f.date_decision.str[3:].astype(int)
    veille = pd.to_datetime({"year": f.saison + (mois < 9), "month": mois, "day": jour}) - pd.Timedelta(days=1)
    f["date_veille"] = veille.to_numpy()
    p = pluie[["station", "date", "pluie_mm"]].rename(columns={"date": "date_veille", "pluie_mm": "pluie_veille_mm"})
    return f.merge(p, on=["station", "date_veille"], how="left")


def evaluer(pred: pd.DataFrame) -> dict[str, float]:
    from src.evaluate.reference import scores

    m = {}
    for jeu in ["validation", "test"]:
        g = pred[pred.jeu == jeu]
        p = g[[f"p_{c}" for c in CLASSES]].to_numpy()
        m.update({f"{k}_{jeu}": v for k, v in scores(g.classe, g.prevu).items() if k != "n"})
        m[f"exactitude_{jeu}"] = float(np.mean(g.classe == g.prevu))
        m[f"log_loss_{jeu}"] = log_loss(g.classe, np.clip(p, 1e-6, 1), labels=CLASSES)
        vrai = np.column_stack([(g.classe == c).to_numpy() for c in CLASSES]).astype(float)
        m[f"brier_{jeu}"] = float(np.mean(np.sum((p - vrai) ** 2, axis=1)))
        for d, gd in g.groupby("date_decision"):
            m[f"rappel_seche_{jeu}_{d}"] = scores(gd.classe, gd.prevu)["rappel_seche"]
    return m


def controle_climat(par: pd.DataFrame, saisons: pd.DataFrame, pluie: pd.DataFrame, seuil: float, n: int,
                    graine: int) -> tuple[pd.DataFrame, dict[str, np.ndarray]]:
    """Saisons entières simulées (1er septembre → 31 août) vs saisons observées : le générateur est-il réaliste ?"""
    lignes, simulations = [], {}
    obs_jours = (pluie.assign(p=pluie.pluie_mm >= seuil).groupby(["station", "saison"]).p.sum())
    for station in par.station.unique():
        sim, nb = simuler(par[par.station == station], jours_restants("09-01"), False, n,
                          np.random.default_rng(graine))
        simulations[station] = sim
        for jeu, sel in [("train", ["train"]), ("validation+test", ["validation", "test"])]:
            o = saisons[(saisons.station == station) & saisons.complete & saisons.jeu.isin(sel)]
            lo, hi = np.percentile(sim, [5, 95])
            lignes.append({
                "station": station, "saisons": jeu, "n_observees": len(o),
                "cumul_moyen_observe": o.cumul_mm.mean(), "cumul_moyen_simule": sim.mean(),
                "ecart_type_observe": o.cumul_mm.std(), "ecart_type_simule": sim.std(),
                "jours_pluie_observes": obs_jours.reindex(list(zip(o.station, o.saison))).mean(),
                "jours_pluie_simules": nb.mean(),
                "couverture_90": float(np.mean((o.cumul_mm >= lo) & (o.cumul_mm <= hi))),
            })
    return pd.DataFrame(lignes), simulations


def figure(simulations: dict, saisons: pd.DataFrame, terciles: dict):
    fig, axes = plt.subplots(1, len(simulations), figsize=(5 * len(simulations), 3.6))
    for ax, (station, sim) in zip(np.atleast_1d(axes), simulations.items()):
        o = saisons[(saisons.station == station) & saisons.complete]
        ax.hist(sim, bins=40, density=True, alpha=0.5, label="1 000 saisons simulées")
        ax.hist(o.cumul_mm, bins=15, density=True, alpha=0.6, label="saisons observées")
        for t in terciles[station]:
            ax.axvline(t, ls="--", c="k", lw=0.8)
        ax.set_title(f"{station} : cumul de la saison (mm)")
        ax.legend(fontsize=8)
    fig.tight_layout()
    return fig


# ---------------------------------------------------------------- programme

def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--params", default="params.yaml")
    ap.add_argument("--sans-mlflow", action="store_true")
    args = ap.parse_args()
    params = yaml.safe_load(Path(args.params).read_text())
    conf = params["m0"]

    pluie = pd.read_parquet(Path(params["parse"]["dossier_sortie"]) / "pluie.parquet")
    saisons = pd.read_csv("data/processed/saisons.csv", keep_default_na=False, na_values=[""])
    t = pd.read_csv("data/processed/terciles.csv")
    t = t[t.retenue]
    terciles = {r.station: (r.t33, r.t67) for r in t.itertuples()}
    features = pd.read_parquet("data/processed/m1_features.parquet")

    train = saisons[(saisons.jeu == "train") & saisons.complete & saisons.station.isin(terciles)]
    pluie_train = pluie.merge(train[["station", "saison"]], on=["station", "saison"])
    par = ajuster(pluie_train, conf["seuil_jour_pluie_mm"], conf["min_jours_pluvieux_gamma"])
    modele = GenerateurPluie(par, terciles, conf["n_simulations"], conf["graine"], conf["seuil_jour_pluie_mm"])

    entrees = entrees_m1(features, pluie)
    entrees = entrees[entrees.jeu.isin(["validation", "test"])].reset_index(drop=True)
    sortie = modele.predict(None, entrees[["station", "date_decision", "cumul_mm", "pluie_veille_mm"]])
    pred = pd.concat([entrees[["station", "saison", "date_decision", "jeu", "classe"]],
                      sortie.rename(columns={"classe": "prevu"})], axis=1)
    metriques = evaluer(pred)
    climat, simulations = controle_climat(par, saisons, pluie, conf["seuil_jour_pluie_mm"],
                                          conf["n_simulations"], conf["graine"])

    out = Path("reports/metrics")
    out.mkdir(parents=True, exist_ok=True)
    (out / "m0.json").write_text(json.dumps({"m1": {k: round(v, 4) for k, v in metriques.items()},
                                             "climat": climat.round(3).to_dict(orient="records")},
                                            indent=2, ensure_ascii=False))
    log.info("contrôle du climat simulé :\n%s", climat.round(1).to_string(index=False))
    log.info("M0 comme prévision M1 : rappel sèche val %.2f / test %.2f | précision test %.2f | brier test %.3f",
             metriques["rappel_seche_validation"], metriques["rappel_seche_test"],
             metriques["precision_seche_test"], metriques["brier_test"])
    if args.sans_mlflow:
        return

    import mlflow

    mlflow.set_experiment("m0_generateur")
    with mlflow.start_run(run_name="m0-markov_gamma") as run, tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        mlflow.set_tags({"outil": "statistique", "modele": "m0", "etape": "entrainement",
                         "cycle": str(params["m1"]["entrainement"]["cycle"])})
        mlflow.log_params({**conf, "stations": ",".join(terciles), "n_saisons_train": len(train)})
        mlflow.log_metrics({k: round(float(v), 4) for k, v in metriques.items()})
        for r in climat.itertuples():
            suffixe = f"{r.station}_{'train' if r.saisons == 'train' else 'valtest'}"
            mlflow.log_metrics({f"cumul_moyen_simule_{suffixe}": round(r.cumul_moyen_simule, 1),
                                f"cumul_moyen_observe_{suffixe}": round(r.cumul_moyen_observe, 1),
                                f"couverture_90_{suffixe}": round(r.couverture_90, 3)})
        par.round(4).to_csv(d / "parametres_m0.csv", index=False)
        climat.round(2).to_csv(d / "controle_climat.csv", index=False)
        pred.round(4).to_csv(d / "predictions.csv", index=False)
        pd.DataFrame(simulations).rename_axis("simulation").round(1).to_csv(d / "saisons_simulees_1000.csv")
        for f in d.glob("*.csv"):
            mlflow.log_artifact(str(f))
        mlflow.log_figure(figure(simulations, saisons, terciles), "saisons_simulees_vs_observees.png")
        plt.close("all")
        exemple = entrees[["station", "date_decision", "cumul_mm", "pluie_veille_mm"]].head(3)
        mlflow.pyfunc.log_model(name="modele", python_model=modele, code_paths=["src"], input_example=exemple,
                                pip_requirements=["mlflow", "pandas", "numpy", "scipy", "scikit-learn"])
        log.info("M0 enregistré dans MLflow (run %s)", run.info.run_id)


if __name__ == "__main__":
    main()
