"""Ingestion des jeux de données data.gov.ma via l'API CKAN.

Pour chaque jeu listé dans params.yaml, télécharge les fichiers (XLSX, CSV…) dans
data/raw/datagov/<jeu>/ et tient un manifeste : lien de la fiche data.gov.ma, URL du fichier, date de modification,
taille, sha256. Les dossiers des jeux qui ne sont plus suivis sont retirés (ils restent dans l'historique DVC).
Un fichier déjà présent dont la ressource n'a pas changé n'est pas retéléchargé.

Usage : python -m src.ingest.datagov [--params params.yaml]
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import logging
import re
import shutil
import time
from datetime import UTC, datetime
from pathlib import Path

import requests
import yaml
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

log = logging.getLogger("ingest.datagov")

CHAMPS_MANIFESTE = ["jeu", "fiche", "titre", "ressource_id", "nom", "format", "url", "modifie_le", "fichier", "taille", "sha256", "telecharge_le"]


def session_http(methodes: tuple[str, ...] = ("GET",)) -> requests.Session:
    """Session avec nouvelles tentatives automatiques (erreurs réseau, 429, 5xx).

    Ne passer POST que pour des requêtes sans effet de bord (lecture de statistiques, par exemple).
    """
    s = requests.Session()
    retry = Retry(total=5, backoff_factor=1.5, status_forcelist=[429, 500, 502, 503, 504], allowed_methods=list(methodes))
    s.mount("https://", HTTPAdapter(max_retries=retry))
    s.headers["User-Agent"] = "fellah360-ingest/0.1 (projet etudiant MLOps)"
    return s


def nom_fichier_sur(nom: str, ressource_id: str, fmt: str) -> str:
    """Nom de fichier sans caractères à risque ; l'identifiant évite les collisions."""
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(nom).stem).strip("_")[:80] or "fichier"
    ext = fmt.lower() if fmt else "bin"
    return f"{base}__{ressource_id[:8]}.{ext}"


def sha256(chemin: Path) -> str:
    h = hashlib.sha256()
    with chemin.open("rb") as f:
        for bloc in iter(lambda: f.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


def lire_manifeste(chemin: Path) -> dict[str, dict]:
    if not chemin.exists():
        return {}
    with chemin.open(newline="", encoding="utf-8") as f:
        return {ligne["ressource_id"]: ligne for ligne in csv.DictReader(f)}


def ecrire_manifeste(chemin: Path, lignes: list[dict]) -> None:
    lignes = sorted(lignes, key=lambda x: (x["jeu"], x["nom"]))
    tmp = chemin.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CHAMPS_MANIFESTE)
        w.writeheader()
        w.writerows(lignes)
    tmp.replace(chemin)


def telecharger(s: requests.Session, url: str, dest: Path) -> None:
    tmp = dest.with_suffix(dest.suffix + ".part")
    with s.get(url, stream=True, timeout=120) as r:
        r.raise_for_status()
        with tmp.open("wb") as f:
            for bloc in r.iter_content(1 << 16):
                f.write(bloc)
    tmp.replace(dest)


def ingerer(params: dict) -> dict[str, int]:
    api = params["sources"]["datagov_api"].rstrip("/") + "/"
    conf = params["datagov"]
    racine = Path(conf["dossier"])
    racine.mkdir(parents=True, exist_ok=True)
    formats = {f.upper() for f in conf["formats"]}
    manifeste_path = racine / "manifeste.csv"
    ancien = lire_manifeste(manifeste_path)
    s = session_http()
    nouveau, stats = [], {"telecharges": 0, "inchanges": 0, "ignores": 0}

    for jeu in conf["jeux"]:
        r = s.get(api + "package_show", params={"id": jeu}, timeout=60)
        r.raise_for_status()
        paquet = r.json()["result"]
        fiche, titre = conf["fiche"] + jeu, paquet.get("title", jeu)
        dossier = racine / jeu
        dossier.mkdir(exist_ok=True)
        for res in paquet["resources"]:
            fmt = (res.get("format") or "").upper()
            if fmt not in formats:
                stats["ignores"] += 1
                continue
            rid = res["id"]
            modifie = res.get("last_modified") or res.get("metadata_modified") or ""
            dest = dossier / nom_fichier_sur(res.get("name") or rid, rid, fmt)
            prec = ancien.get(rid)
            if prec and prec["modifie_le"] == modifie and dest.exists() and sha256(dest) == prec["sha256"]:
                nouveau.append({**prec, "fiche": fiche, "titre": titre})
                stats["inchanges"] += 1
                continue
            log.info("téléchargement %s / %s", jeu, dest.name)
            telecharger(s, res["url"], dest)
            nouveau.append({
                "jeu": jeu, "fiche": fiche, "titre": titre, "ressource_id": rid, "nom": res.get("name", ""), "format": fmt, "url": res["url"],
                "modifie_le": modifie, "fichier": str(dest.relative_to(racine)), "taille": dest.stat().st_size,
                "sha256": sha256(dest), "telecharge_le": datetime.now(UTC).isoformat(timespec="seconds"),
            })
            stats["telecharges"] += 1
            time.sleep(0.2)  # rester poli avec le serveur public

    # jeux retirés de params.yaml : leur dossier disparaît du bronze (il reste dans l'historique DVC)
    for d in racine.iterdir():
        if d.is_dir() and d.name not in conf["jeux"]:
            log.info("jeu plus suivi, retiré : %s", d.name)
            shutil.rmtree(d)
            stats["retires"] = stats.get("retires", 0) + 1
    # fichiers qui ne sont plus publiés dans un jeu suivi
    gardes = {racine / ligne["fichier"] for ligne in nouveau}
    for f in racine.glob("*/*"):
        if f.is_file() and f not in gardes:
            log.info("fichier plus publié, retiré : %s", f.relative_to(racine))
            f.unlink()

    ecrire_manifeste(manifeste_path, nouveau)
    return stats


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--params", default="params.yaml")
    args = ap.parse_args()
    params = yaml.safe_load(Path(args.params).read_text())
    stats = ingerer(params)
    log.info("terminé : %s", stats)


if __name__ == "__main__":
    main()
