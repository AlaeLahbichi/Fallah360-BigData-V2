"""Phase 8 · Outils communs des flows Prefect : lancer une commande du projet, prévenir Node-RED.

Événement envoyé à Node-RED (POST NODERED_URL, par défaut http://localhost:1880/evenement) :
    {"type": "...", "niveau": "info" | "attention" | "alerte", "titre": "...", "message": "...",
     "source": "<flow>", "date": "<ISO>", "details": {...}}
Types : nouvelles_donnees, previsions, alerte_saison, crue, reserve_basse, simulation, derive, reentrainement,
promotion, promotion_refusee, deploiement, retour_arriere, echec_flow.
Node-RED injoignable : l'événement reste dans le journal, le flow continue (une alerte ne doit jamais casser
la chaîne de prévision).
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
PY = sys.executable
BIN = Path(PY).parent
NIVEAUX = ("info", "attention", "alerte")

log = logging.getLogger("flows")


def _journal():
    try:
        from prefect import get_run_logger

        return get_run_logger()
    except Exception:  # noqa: BLE001  (hors d'un flow Prefect)
        return log


def lancer(commande: list[str], *, lignes: int = 40, env: dict | None = None) -> str:
    """Lance une commande dans le dossier du projet ; lève RuntimeError si elle échoue. Rend la sortie."""
    j = _journal()
    j.info("→ %s", " ".join(commande))
    env = {**os.environ, "PATH": f"{BIN}{os.pathsep}{os.environ.get('PATH', '')}", **(env or {})}
    res = subprocess.run(commande, check=False, cwd=RACINE, env=env, capture_output=True, text=True)
    sortie = res.stdout + res.stderr
    for ligne in sortie.splitlines()[-lignes:]:
        j.info(ligne)
    if res.returncode != 0:
        raise RuntimeError(f"échec ({res.returncode}) : {' '.join(commande)}")
    return sortie


def envoyer(type_: str, niveau: str, titre: str, message: str, source: str, **details) -> bool:
    """Envoie un événement à Node-RED. Rend True s'il est arrivé."""
    assert niveau in NIVEAUX, niveau
    corps = {"type": type_, "niveau": niveau, "titre": titre, "message": message, "source": source,
             "date": datetime.now(UTC).isoformat(timespec="seconds"), "details": details}
    url = os.environ.get("NODERED_URL", "http://localhost:1880/evenement")
    _journal().info("événement %s (%s) : %s", type_, niveau, titre)
    if not url:
        return False
    req = urllib.request.Request(url, data=json.dumps(corps, default=str, ensure_ascii=False).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=5)
        return True
    except Exception as exc:  # noqa: BLE001
        _journal().warning("Node-RED injoignable (%s) : événement gardé dans le journal", exc)
        return False


def sur_echec(flow, flow_run, state) -> None:
    """Crochet Prefect (on_failure) : un flow en échec devient un événement « echec_flow »."""
    envoyer("echec_flow", "alerte", f"{flow.name} en échec",
            f"Le flow {flow.name} (exécution {flow_run.name}) s'est arrêté : {state.message}",
            flow.name, execution=flow_run.name)
