"""Phase 8 · predict_flow (Prefect, chaque jour à 07:00, et juste après de nouvelles données).

1. recharger (si demandé) : l'API relit les tables de facteurs et les @champion — dans Kubernetes par un
   redémarrage progressif des pods (aucune coupure), dans Docker Compose par POST /modeles/recharger ;
2. prevoir : alertes des modèles (GET /alertes), saison de pluie 2026-2027 à la prochaine date de décision
   (M1, 4 stations) et réserve des barrages à la fin du mois en cours (M4, 5 barrages) ;
3. alerter : chaque alerte NOUVELLE (absente des prévisions précédentes) devient un événement Node-RED
   (alerte_saison, crue, reserve_basse) ; un résumé « previsions » part à chaque exécution.
Sortie : reports/previsions/<date>.json et reports/previsions/dernier.json (l'état « alertes déjà envoyées »).
API : PREDICT_API_URL, sinon l'API du cluster (http://127.0.0.1:18000) si elle répond, sinon Docker Compose
(http://127.0.0.1:8000). Compte « admin » (API_MDP_ADMIN, dans .env).

Lancer une fois : make predict-flow
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from datetime import date

from prefect import flow, get_run_logger, task

from src.flows import deployer
from src.flows.commun import RACINE, envoyer, sur_echec

API_CLUSTER, API_COMPOSE = "http://127.0.0.1:18000", "http://127.0.0.1:8000"
DATES_DECISION = ["11-01", "12-01", "01-01", "02-01", "03-01"]
SEUIL_RESERVE = 0.2
SORTIE = RACINE / "reports" / "previsions"
TYPES = {"secheresse": ("alerte_saison", "alerte", "Saison sèche prévue"),
         "crue": ("crue", "alerte", "Risque de crue demain"),
         "reserve_basse": ("reserve_basse", "attention", "Réserve de barrage basse")}


def appeler(base: str, chemin: str, corps: dict | None = None, jeton: str | None = None, timeout: int = 120):
    req = urllib.request.Request(base + chemin, data=None if corps is None else json.dumps(corps).encode(),
                                 headers={"Content-Type": "application/json",
                                          **({"Authorization": f"Bearer {jeton}"} if jeton else {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def repond(base: str) -> bool:
    try:
        return appeler(base, "/health", timeout=5).get("statut") in ("ok", "degrade")
    except Exception:  # noqa: BLE001
        return False


def choisir_api() -> str:
    if os.environ.get("PREDICT_API_URL"):
        return os.environ["PREDICT_API_URL"].rstrip("/")
    return API_CLUSTER if repond(API_CLUSTER) else API_COMPOSE


def jeton(base: str) -> str:
    return appeler(base, "/token", {"utilisateur": "admin", "mot_de_passe": os.environ["API_MDP_ADMIN"]})["access_token"]


def prochaine_date_decision(aujourdhui: date) -> str:
    """Prochaine date de décision de la saison 2026-2027 (la dernière, 03-01, une fois passée)."""
    for d in DATES_DECISION:
        mois, jour = map(int, d.split("-"))
        if date(2026 if mois >= 9 else 2027, mois, jour) >= aujourdhui:
            return d
    return DATES_DECISION[-1]


def mois_courant(aujourdhui: date) -> int:
    if aujourdhui < date(2026, 9, 1):
        return 9
    return 8 if aujourdhui > date(2027, 8, 31) else aujourdhui.month


def cle_alerte(a: dict) -> str:
    """Même alerte d'un jour à l'autre : même type et même lieu (le message commence par « lieu : »)."""
    return f"{a['type']}:{a['message'].split(' :')[0]}"


def alertes_du_jour(r: dict) -> list[dict]:
    """Alertes de l'API + alertes de la saison 2026-2027 (scénario normal ou météo observée)."""
    out = [a for a in r["alertes"] if a["type"] in TYPES]
    for station, s in r["saison"].items():
        sc = next((x for x in s["scenarios"] if x["scenario"] in ("observe", "normale")), None)
        if sc and sc["classe_prevue"] == "seche":
            out.append({"type": "secheresse", "niveau": "alerte", "modele": s["modele"]["nom"],
                        "message": f"{station} : saison 2026-2027 sèche probable au {s['date_decision']} "
                                   f"(probabilité {sc['probabilites']['seche']:.0%}, {sc['scenario']})"})
    for barrage, b in r["barrages"].items():
        sc = next((x for x in b["scenarios"] if x["scenario"] in ("observe", "normale")), None)
        if sc and sc["taux_remplissage_pct"] < 100 * SEUIL_RESERVE:
            out.append({"type": "reserve_basse", "niveau": "attention", "modele": b["modele"]["nom"],
                        "message": f"{barrage} : réserve prévue à {sc['taux_remplissage_pct']:.0f} % de la capacité "
                                   f"fin {b['date_cible']} ({sc['reserve_mm3']:.1f} Mm³)"})
    uniques: dict[str, dict] = {}            # même lieu, même type (API et saison en cours) : une seule alerte
    for a in out:
        uniques.setdefault(cle_alerte(a), a)
    return list(uniques.values())


@task(name="recharger l'API")
def recharger_api(base: str) -> dict:
    log, out = get_run_logger(), {}
    out["cluster_s"] = deployer.redemarrer_api("nouvelles données : rechargement des facteurs et des @champion")
    if repond(API_COMPOSE):
        try:
            appeler(API_COMPOSE, "/modeles/recharger", {}, jeton(API_COMPOSE), timeout=600)
            out["compose"] = "rechargée"
        except Exception as e:  # noqa: BLE001
            log.warning("API Docker Compose non rechargée : %s", e)
    log.info("rechargement : %s", out)
    return out


@task(name="prevoir", retries=2, retry_delay_seconds=30)
def prevoir(base: str, aujourdhui: date) -> dict:
    log = get_run_logger()
    j = jeton(base)
    catalogue = appeler(base, "/stations", jeton=j)
    d, m = prochaine_date_decision(aujourdhui), mois_courant(aujourdhui)
    r = {"date": aujourdhui.isoformat(), "api": base, "date_decision": d, "mois": m,
         "alertes": appeler(base, "/alertes", jeton=j), "saison": {}, "barrages": {}, "erreurs": []}
    for station in catalogue["saison"]["stations"]:
        try:
            r["saison"][station] = appeler(base, "/predict/saison/saison-en-cours",
                                           {"station": station, "date_decision": d}, j)
        except urllib.error.HTTPError as e:
            r["erreurs"].append(f"saison {station} : HTTP {e.code}")
    for barrage in catalogue["barrages"]["barrages"]:
        try:
            r["barrages"][barrage] = appeler(base, "/predict/barrages/saison-en-cours",
                                             {"barrage": barrage, "mois": m}, j)
        except urllib.error.HTTPError as e:
            r["erreurs"].append(f"barrage {barrage} : HTTP {e.code}")
    log.info("%d alertes API, %d stations, %d barrages, %d erreurs", len(r["alertes"]), len(r["saison"]),
             len(r["barrages"]), len(r["erreurs"]))
    return r


@task(name="alerter (Node-RED)")
def alerter(r: dict, forcer: bool) -> list[str]:
    precedent = SORTIE / "dernier.json"
    deja = set() if forcer or not precedent.exists() else set(json.loads(precedent.read_text())["cles_alertes"])
    alertes = alertes_du_jour(r)
    r["cles_alertes"] = sorted({cle_alerte(a) for a in alertes})
    nouvelles = [a for a in alertes if cle_alerte(a) not in deja]
    for a in nouvelles:
        type_, niveau, titre = TYPES[a["type"]]
        envoyer(type_, niveau, titre, a["message"], "predict_flow", modele=a.get("modele"), echeance=a.get("date"))
    resume_saison = ", ".join(
        f"{s}: {next(x['classe_prevue'] for x in v['scenarios'] if x['scenario'] in ('observe', 'normale'))}"
        for s, v in r["saison"].items())
    envoyer("previsions", "info", "Prévisions du jour",
            f"{len(alertes)} alerte(s) dont {len(nouvelles)} nouvelle(s). Saison 2026-2027 au {r['date_decision']} "
            f"(scénario normal) : {resume_saison or '—'}.", "predict_flow",
            api=r["api"], alertes=len(alertes), nouvelles=len(nouvelles), erreurs=r["erreurs"])
    SORTIE.mkdir(parents=True, exist_ok=True)
    texte = json.dumps(r, indent=2, ensure_ascii=False, default=str)
    (SORTIE / f"{r['date']}.json").write_text(texte)
    precedent.write_text(texte)
    return [a["message"] for a in nouvelles]


@flow(name="predict_flow", log_prints=True, on_failure=[sur_echec])
def predict_flow(recharger: bool = False, forcer_alertes: bool = False) -> dict:
    base = choisir_api()
    if recharger:
        recharger_api(base)
    r = prevoir(base, date.today())
    nouvelles = alerter(r, forcer_alertes)
    return {"api": base, "alertes": r["cles_alertes"], "nouvelles": nouvelles, "erreurs": r["erreurs"]}


if __name__ == "__main__":
    predict_flow(recharger=os.environ.get("RECHARGER") == "1", forcer_alertes=os.environ.get("FORCER") == "1")
