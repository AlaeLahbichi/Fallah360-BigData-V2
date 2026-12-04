"""Phase 8 · Retour arrière en moins de 5 minutes (chronométré).

Deux retours possibles, indépendants :
1. le MODÈLE : l'alias @champion revient sur une version précédente du registre MLflow, puis l'API relit ses
   champions (pods de Kubernetes redémarrés un par un : aucune coupure ; API Docker Compose rechargée) ;
       python -m src.train.rollback --modele m1_saison --version 6     (ou --modele m1, sans --version : la
                                                                       version promue juste avant le champion)
2. l'IMAGE de l'API : kubectl rollout undo deployment/api (l'image précédente revient, rolling update) ;
       python -m src.train.rollback --image
La durée totale est mesurée, écrite dans reports/metrics/retour_arriere.json et envoyée à Node-RED
(événement « retour_arriere »).
"""
from __future__ import annotations

import argparse
import json
import logging
import time
from datetime import UTC, datetime
from pathlib import Path

log = logging.getLogger("rollback")
NOMS = {"m1": "m1_saison", "m2": "m2_debit", "m3": "m3_rendement", "m4": "m4_barrages"}
LIMITE_S = 300


def version_precedente(client, registre: str, champion: str) -> str:
    """La version promue avant le champion actuel (étiquette promu_le), sinon la version de numéro inférieur."""
    versions = client.search_model_versions(f"name='{registre}'")
    promues = sorted((v for v in versions if v.tags.get("promu_le") and v.version != champion),
                     key=lambda v: v.tags["promu_le"])
    if promues:
        return promues[-1].version
    plus_anciennes = sorted((int(v.version) for v in versions if int(v.version) < int(champion)), reverse=True)
    if not plus_anciennes:
        raise SystemExit(f"{registre} : aucune version avant v{champion} : préciser --version")
    return str(plus_anciennes[0])


def recharger_api() -> dict:
    """Kubernetes : redémarrage progressif ; Docker Compose : POST /modeles/recharger (si l'API répond)."""
    from src.flows import deployer
    from src.flows.predict_flow import API_COMPOSE, appeler, jeton, repond

    out = {"kubernetes_s": deployer.redemarrer_api("retour arrière du modèle")}
    if repond(API_COMPOSE):
        appeler(API_COMPOSE, "/modeles/recharger", {}, jeton(API_COMPOSE), timeout=600)
        out["compose"] = "rechargée"
    return out


def retour_modele(modele: str, version: str | None) -> dict:
    from mlflow import MlflowClient

    debut = time.monotonic()
    registre = NOMS.get(modele, modele)
    client = MlflowClient()
    champion = client.get_model_version_by_alias(registre, "champion").version
    cible = version or version_precedente(client, registre, champion)
    client.get_model_version(registre, cible)                       # erreur claire si la version n'existe pas
    client.set_registered_model_alias(registre, "champion", cible)
    client.set_model_version_tag(registre, cible, "retour_arriere_le", datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"))
    client.set_model_version_tag(registre, champion, "retire_par_retour_arriere", f"remplacée par v{cible}")
    log.info("%s : @champion v%s → v%s", registre, champion, cible)
    rechargement = recharger_api()
    return {"type": "modele", "modele": registre, "de": champion, "vers": cible, "rechargement": rechargement,
            "duree_s": round(time.monotonic() - debut, 1)}


def retour_image() -> dict:
    from src.flows import deployer

    debut = time.monotonic()
    if not deployer.cluster_present():
        raise SystemExit("pas de cluster Kubernetes (make k8s-cluster k8s-deployer)")
    deployer.annuler()
    return {"type": "image", "duree_s": round(time.monotonic() - debut, 1)}


def main() -> None:
    from src.flows.commun import envoyer

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--modele", help="m1 … m4 ou nom du registre (m1_saison …)")
    ap.add_argument("--version", help="version cible (par défaut : la précédente)")
    ap.add_argument("--image", action="store_true", help="kubectl rollout undo deployment/api")
    args = ap.parse_args()
    if bool(args.modele) == args.image:
        ap.error("--modele (avec ou sans --version) ou --image")
    res = retour_image() if args.image else retour_modele(args.modele, args.version)
    res["date"] = datetime.now(UTC).isoformat(timespec="seconds")
    res["sous_5_minutes"] = res["duree_s"] < LIMITE_S
    sortie = Path("reports/metrics")
    sortie.mkdir(parents=True, exist_ok=True)
    (sortie / "retour_arriere.json").write_text(json.dumps(res, indent=2, ensure_ascii=False, default=str))
    quoi = (f"{res['modele']} : @champion v{res['de']} → v{res['vers']}" if res["type"] == "modele"
            else "image de l'API : version précédente (kubectl rollout undo)")
    envoyer("retour_arriere", "attention", "Retour arrière effectué",
            f"{quoi}, en {res['duree_s']:.0f} s ({'moins' if res['sous_5_minutes'] else 'PLUS'} de 5 minutes).",
            "rollback", **res)
    log.info("retour arrière en %.1f s (%s)", res["duree_s"], "OK < 5 min" if res["sous_5_minutes"] else "TROP LONG")


if __name__ == "__main__":
    main()
