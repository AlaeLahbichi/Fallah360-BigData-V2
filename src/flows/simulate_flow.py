"""Phase 8 · simulate_flow (Prefect, chaque jour à 06:30) : Monte-Carlo de la fin de la saison 2026-2027.

1. preparer : paramètres de M0 (chaîne de Markov + loi gamma, saisons d'entraînement), terciles des stations,
   pluie déjà tombée depuis le 1er septembre 2026 (API : pluie NASA POWER × facteur sol/satellite) ;
2. simuler  : un Job Kubernetes INDEXÉ (un pod par lot, parallelisme et limites mémoire / CPU de params.yaml) ;
   chaque pod tire n fins de saison (src/simulate/monte_carlo.py) et écrit lot_<i>.json dans
   reports/simulations/<id>/ (dossier du projet monté dans le cluster). Sans cluster : calcul sur place ;
3. resumer  : P(sèche / normale / humide) et cumul final p10 / p50 / p90 par station → événement « simulation »
   (niveau « attention » si une saison sèche est plus probable que 50 %).

Lancer une fois : make simulate-flow
"""
from __future__ import annotations

import json
import subprocess
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import yaml
from prefect import flow, get_run_logger, task

from src.flows import deployer
from src.flows.commun import RACINE, envoyer, lancer, sur_echec
from src.simulate.monte_carlo import executer_lot

SORTIE = RACINE / "reports" / "simulations"
FIN_SAISON = date(2027, 8, 31)


def mois_jours(depuis: date, jusqu_au: date = FIN_SAISON) -> list[int]:
    return [(depuis + timedelta(days=i)).month for i in range((jusqu_au - depuis).days + 1)]


def pluie_observee(stations: list[str]) -> dict[str, dict]:
    """Pluie au sol estimée depuis le 1er septembre 2026 (API saison-en-cours) ; vide si l'API ne répond pas."""
    from src.flows.predict_flow import appeler, choisir_api, jeton, prochaine_date_decision

    out = {}
    try:
        base = choisir_api()
        j = jeton(base)
        for s in stations:
            r = appeler(base, "/predict/saison/saison-en-cours",
                        {"station": s, "date_decision": prochaine_date_decision(date.today())}, j)
            c = r["climat"]
            if c.get("pluie_observee_mm") is not None and c.get("observe_jusqu_au"):
                out[s] = {"cumul_mm": round(c["pluie_observee_mm"] * r["etalonnage"]["facteur_sol_nasa"], 1),
                          "jusqu_au": c["observe_jusqu_au"]}
    except Exception as e:  # noqa: BLE001
        get_run_logger().warning("pluie observée indisponible (%s) : simulation depuis le 1er septembre", e)
    return out


@task(name="preparer")
def preparer(ident: str) -> dict:
    from src.train.m0 import ajuster

    params = yaml.safe_load((RACINE / "params.yaml").read_text())
    conf, sim = params["m0"], params["simulation"]
    pluie = pd.read_parquet(RACINE / params["parse"]["dossier_sortie"] / "pluie.parquet")
    saisons = pd.read_csv(RACINE / "data/processed/saisons.csv", keep_default_na=False, na_values=[""])
    t = pd.read_csv(RACINE / "data/processed/terciles.csv")
    terciles = {r.station: (r.t33, r.t67) for r in t[t.retenue].itertuples()}
    train = saisons[(saisons.jeu == "train") & saisons.complete & saisons.station.isin(terciles)]
    par = ajuster(pluie.merge(train[["station", "saison"]], on=["station", "saison"]),
                  conf["seuil_jour_pluie_mm"], conf["min_jours_pluvieux_gamma"])
    observe = pluie_observee(list(terciles))
    lots = []
    for s in terciles:
        p = par[par.station == s].set_index("mois").sort_index()
        o = observe.get(s)
        depuis = date.fromisoformat(o["jusqu_au"]) + timedelta(days=1) if o else date(2026, 9, 1)
        for i in range(sim["lots_par_station"]):
            lots.append({"station": s, "graine": conf["graine"] + 1000 * len(lots), "n": sim["n_par_lot"],
                         "mois_jours": mois_jours(depuis), "pluie_hier": False,
                         "cumul_obs": o["cumul_mm"] if o else 0.0,
                         **{c: p[c].round(6).tolist() for c in ("p01", "p11", "k", "theta")}})
    dossier = SORTIE / ident
    dossier.mkdir(parents=True, exist_ok=True)
    (dossier / "entree.json").write_text(json.dumps({"lots": lots, "terciles": terciles, "observe": observe}))
    return {"dossier": str(dossier), "lots": len(lots), "terciles": terciles, "observe": observe}


def manifeste_job(ident: str, n_lots: int, sim: dict) -> dict:
    """Job indexé : un pod par lot, limites mémoire / CPU (sans elles, des centaines de tirages saturent le nœud)."""
    entree = f"/projet/reports/simulations/{ident}/entree.json"
    return {
        "apiVersion": "batch/v1", "kind": "Job",
        "metadata": {"name": f"monte-carlo-{ident}", "namespace": deployer.NS,
                     "labels": {"app": "monte-carlo", "fellah360/flow": "simulate_flow"}},
        "spec": {
            "completionMode": "Indexed", "completions": n_lots, "parallelism": sim["parallelisme"],
            "backoffLimit": 2, "ttlSecondsAfterFinished": 3600,
            "template": {
                "metadata": {"labels": {"app": "monte-carlo"}},
                "spec": {
                    "restartPolicy": "Never",
                    "containers": [{
                        "name": "lot", "image": sim["image"], "imagePullPolicy": "IfNotPresent",
                        "command": ["python", "-m", "src.simulate.monte_carlo", "--entree", entree],
                        "resources": {"requests": {"cpu": "100m", "memory": "128Mi"},
                                      "limits": {"cpu": sim["cpu"], "memory": sim["memoire"]}},
                        "volumeMounts": [{"name": "simulations", "mountPath": "/projet/reports/simulations"}],
                    }],
                    "volumes": [{"name": "simulations",
                                 "hostPath": {"path": "/projet/reports/simulations", "type": "Directory"}}],
                },
            },
        },
    }


@task(name="simuler (Job Kubernetes)")
def simuler(ident: str, prep: dict) -> str:
    log = get_run_logger()
    sim = yaml.safe_load((RACINE / "params.yaml").read_text())["simulation"]
    dossier = SORTIE / ident
    if deployer.cluster_present():
        job = manifeste_job(ident, prep["lots"], sim)
        subprocess.run([*deployer.KUBECTL, "apply", "-f", "-"], input=json.dumps(job), text=True, check=True,
                       capture_output=True)
        log.info("Job %s : %d pods (%d en parallèle), limite %s / %s", job["metadata"]["name"], prep["lots"],
                 sim["parallelisme"], sim["memoire"], sim["cpu"])
        lancer([*deployer.KUBECTL, "wait", "--for=condition=complete", f"job/{job['metadata']['name']}",
                f"--timeout={sim['attente_s']}s"])
        return "kubernetes"
    log.info("pas de cluster Kubernetes : simulation sur place")
    lots = json.loads((dossier / "entree.json").read_text())["lots"]
    for i, lot in enumerate(lots):
        (dossier / f"lot_{i}.json").write_text(json.dumps(
            {"station": lot["station"], "index": i, "n": lot["n"], "cumuls": executer_lot(lot).round(1).tolist()}))
    return "local"


def resumer_lots(dossier, terciles: dict) -> dict:
    cumuls: dict[str, list] = {}
    for f in sorted(dossier.glob("lot_*.json")):
        lot = json.loads(f.read_text())
        cumuls.setdefault(lot["station"], []).extend(lot["cumuls"])
    out = {}
    for s, v in cumuls.items():
        v = np.asarray(v)
        t33, t67 = terciles[s]
        p_seche, p_humide = float(np.mean(v <= t33)), float(np.mean(v >= t67))
        q10, q50, q90 = np.percentile(v, [10, 50, 90])
        out[s] = {"n": len(v), "p_seche": round(p_seche, 3), "p_normale": round(1 - p_seche - p_humide, 3),
                  "p_humide": round(p_humide, 3), "p10_mm": round(float(q10), 1), "p50_mm": round(float(q50), 1),
                  "p90_mm": round(float(q90), 1), "terciles_mm": [t33, t67]}
    return out


@flow(name="simulate_flow", log_prints=True, on_failure=[sur_echec])
def simulate_flow() -> dict:
    ident = datetime.now().strftime("%Y%m%d-%H%M%S")
    prep = preparer(ident)
    ou = simuler(ident, prep)
    res = resumer_lots(SORTIE / ident, prep["terciles"])
    bilan = {"date": datetime.now().isoformat(timespec="seconds"), "execution": ou, "observe": prep["observe"],
             "stations": res}
    (SORTIE / ident / "resultats.json").write_text(json.dumps(bilan, indent=2, ensure_ascii=False))
    (SORTIE / "dernier.json").write_text(json.dumps(bilan, indent=2, ensure_ascii=False))
    seches = [s for s, r in res.items() if r["p_seche"] >= 0.5]
    texte = " ; ".join(f"{s} : sèche {r['p_seche']:.0%}, normale {r['p_normale']:.0%}, humide {r['p_humide']:.0%} "
                       f"(cumul médian {r['p50_mm']:.0f} mm)" for s, r in res.items())
    envoyer("simulation", "attention" if seches else "info", "Simulation Monte-Carlo de la saison 2026-2027",
            f"{sum(r['n'] for r in res.values())} fins de saison simulées ({ou}). {texte}.", "simulate_flow",
            stations=res, execution=ou)
    return bilan


if __name__ == "__main__":
    simulate_flow()
