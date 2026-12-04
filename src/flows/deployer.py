"""Phase 8 · Déploiement dans Kubernetes (cluster kind « fellah360 », espace de noms « fellah360 »).

- redemarrer_api(raison)  : nouvelles données → les pods de l'API redémarrent un par un (rolling update, aucune
                            coupure : maxUnavailable 0 + readinessProbe) et relisent données et @champion ;
- nouvelle_image(...)     : nouveau @champion → nouvelle image fellah360-api:champ-<date> (étiquette = versions des
                            champions) → chargée dans kind → kubectl set image → rolling update ;
- annuler()               : kubectl rollout undo (retour à l'image précédente).
Chaque opération attend « kubectl rollout status » et laisse une trace (annotation change-cause, visible dans
kubectl rollout history deployment/api -n fellah360). Sans cluster, rien n'est fait (et le flow continue).
"""
from __future__ import annotations

import subprocess
import time
from datetime import datetime

from prefect import flow

from src.flows.commun import RACINE, _journal, envoyer, lancer, sur_echec

CONTEXTE, NS, CLUSTER = "kind-fellah360", "fellah360", "fellah360"
KUBECTL = ["kubectl", "--context", CONTEXTE, "-n", NS]


def cluster_present() -> bool:
    try:
        r = subprocess.run([*KUBECTL, "get", "deployment", "api", "-o", "name"], capture_output=True, text=True,
                           timeout=15, check=False)
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _attendre(raison: str) -> float:
    debut = time.monotonic()
    lancer([*KUBECTL, "annotate", "deployment/api", f"kubernetes.io/change-cause={raison}", "--overwrite"])
    lancer([*KUBECTL, "rollout", "status", "deployment/api", "--timeout=600s"])
    return round(time.monotonic() - debut, 1)


def redemarrer_api(raison: str) -> float | None:
    """Rolling restart : chaque pod relit les tables de facteurs et les @champion. Rend la durée (s)."""
    if not cluster_present():
        _journal().info("pas de cluster Kubernetes : redémarrage de l'API ignoré")
        return None
    lancer([*KUBECTL, "rollout", "restart", "deployment/api"])
    return _attendre(raison)


def champions() -> dict[str, str]:
    from mlflow import MlflowClient

    from api.service import NOMS

    c = MlflowClient()
    return {nom: c.get_model_version_by_alias(nom, "champion").version for nom in NOMS.values()}


@flow(name="deploy_flow", log_prints=True, on_failure=[sur_echec])
def nouvelle_image(raison: str = "nouveau @champion") -> dict:
    """Construit fellah360-api:champ-<date> (étiquette : versions des champions), la charge dans kind et met à
    jour le Deployment api sans coupure."""
    if not cluster_present():
        _journal().info("pas de cluster Kubernetes : déploiement ignoré")
        return {"deploye": False}
    versions = champions()
    etiquette = ",".join(f"{k}=v{v}" for k, v in versions.items())
    image = f"fellah360-api:champ-{datetime.now():%Y%m%d-%H%M%S}"
    lancer(["docker", "build", "-q", "--label", f"fellah360.champions={etiquette}", "-t", image, str(RACINE)])
    lancer(["kind", "load", "docker-image", image, "--name", CLUSTER])
    lancer([*KUBECTL, "set", "image", "deployment/api", f"api={image}"])
    duree = _attendre(f"{raison} : {etiquette}")
    envoyer("deploiement", "info", "Nouvelle version de l'API en service",
            f"{image} déployée sans coupure en {duree:.0f} s ({etiquette}).", "deploy_flow",
            image=image, champions=versions, duree_s=duree)
    return {"deploye": True, "image": image, "champions": versions, "duree_s": duree}


def annuler() -> float | None:
    """kubectl rollout undo : l'image précédente revient (rolling update). Rend la durée (s)."""
    if not cluster_present():
        return None
    debut = time.monotonic()
    lancer([*KUBECTL, "rollout", "undo", "deployment/api"])
    lancer([*KUBECTL, "rollout", "status", "deployment/api", "--timeout=600s"])
    return round(time.monotonic() - debut, 1)
