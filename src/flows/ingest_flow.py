"""Phase 8 · ingest_flow (Prefect, chaque jour à 06:00) : nouvelles données → DVC → prévisions.

1. depot     : les fichiers posés à la main dans data/depot/<jeu data.gov.ma>/ passent dans data/raw/datagov/<jeu>/
               (puis data/depot/traites/<horodatage>/) ;
2. telecharger : data.gov.ma (seulement les ressources qui ont changé : manifeste + sha256) ; avec complet=True
               (chaque dimanche), aussi NASA POWER (stations et barrages du Tensift) ;
3. versionner : dvc add des dossiers bruts ; on compare les empreintes .dvc avant / après ;
4. si quelque chose a changé : dvc repro (ne recalcule que l'aval du changement), dvc push (MinIO),
   événement « nouvelles_donnees », puis predict_flow (rechargement de l'API + prévisions + alertes).
Le NDVI Sentinel-2 reste manuel (make ingest) : chaque historique coûte des unités du quota gratuit.

Lancer une fois : make ingest-flow   (DEPOT_SEUL=1 : sans téléchargement, seulement le dépôt)
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

import yaml
from prefect import flow, get_run_logger, task

from src.flows.commun import BIN, PY, RACINE, envoyer, lancer, sur_echec

DOSSIERS_BRUTS = ["datagov", "nasa_power", "nasa_power_tensift", "sentinel2_ndvi"]
DEPOT = RACINE / "data" / "depot"
EXTENSIONS = {".xlsx", ".xls", ".csv"}


def empreintes() -> dict[str, str]:
    """md5 de chaque dossier brut, tel que DVC l'a enregistré (data/raw/<dossier>.dvc)."""
    out = {}
    for d in DOSSIERS_BRUTS:
        f = RACINE / "data" / "raw" / f"{d}.dvc"
        if f.exists():
            out[d] = yaml.safe_load(f.read_text())["outs"][0]["md5"]
    return out


def fichiers_deposes(depot: Path = DEPOT) -> list[Path]:
    """Fichiers en attente : data/depot/<jeu>/<fichier> (le dossier « traites » est ignoré)."""
    if not depot.exists():
        return []
    return sorted(p for p in depot.glob("*/*") if p.is_file() and p.suffix.lower() in EXTENSIONS
                  and p.parent.name != "traites" and not p.name.startswith("."))


@task(name="depot (fichiers posés à la main)")
def importer_depot(depot: Path = DEPOT, brut: Path | None = None) -> list[str]:
    brut = brut or RACINE / "data" / "raw" / "datagov"
    jeux = set(yaml.safe_load((RACINE / "params.yaml").read_text())["datagov"]["jeux"])
    log, importes = get_run_logger(), []
    archive = depot / "traites" / datetime.now().strftime("%Y%m%d-%H%M%S")
    for f in fichiers_deposes(depot):
        jeu = f.parent.name
        if jeu not in jeux:
            log.warning("dossier « %s » inconnu (jeux de params.yaml → datagov.jeux) : %s ignoré", jeu, f.name)
            continue
        (brut / jeu).mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, brut / jeu / f.name)
        archive.mkdir(parents=True, exist_ok=True)
        shutil.move(f, archive / f.name)
        importes.append(f"{jeu}/{f.name}")
        log.info("déposé : %s/%s", jeu, f.name)
    return importes


@task(name="telecharger", retries=2, retry_delay_seconds=60)
def telecharger(complet: bool) -> None:
    lancer([PY, "-m", "src.ingest.datagov"])
    if complet:
        lancer([PY, "-m", "src.ingest.nasa_power"])
        lancer([PY, "-m", "src.ingest.nasa_power", "--section", "nasa_power_tensift"])


@task(name="versionner (dvc add)")
def versionner() -> list[str]:
    avant = empreintes()
    lancer([str(BIN / "dvc"), "add", *[f"data/raw/{d}" for d in DOSSIERS_BRUTS if (RACINE / "data/raw" / d).exists()]])
    apres = empreintes()
    return [d for d in apres if apres[d] != avant.get(d)]


@task(name="recalculer (dvc repro)")
def recalculer(pousser: bool) -> None:
    lancer([str(BIN / "dvc"), "repro"])
    if pousser:
        try:
            lancer([str(BIN / "dvc"), "push"])
        except RuntimeError as e:  # le stockage distant peut être arrêté : les données restent dans le cache local
            get_run_logger().warning("dvc push impossible (%s) : à refaire plus tard", e)


@flow(name="ingest_flow", log_prints=True, on_failure=[sur_echec])
def ingest_flow(telecharger_sources: bool = True, complet: bool = False, pousser: bool = True,
                prevoir: bool = True) -> dict:
    importes = importer_depot()
    if telecharger_sources:
        telecharger(complet)
    changes = versionner()
    resume = {"date": datetime.now().isoformat(timespec="seconds"), "deposes": importes, "changes": changes}
    sortie = RACINE / "reports" / "surveillance"
    sortie.mkdir(parents=True, exist_ok=True)
    (sortie / "ingestion.json").write_text(json.dumps(resume, indent=2, ensure_ascii=False))
    if not changes:
        get_run_logger().info("aucune donnée nouvelle : rien à recalculer")
        return resume
    recalculer(pousser)
    envoyer("nouvelles_donnees", "info", "Nouvelles données",
            f"Données mises à jour : {', '.join(changes)}"
            + (f" ({len(importes)} fichier(s) déposé(s) à la main)" if importes else "") + ". Prévisions relancées.",
            "ingest_flow", dossiers=changes, deposes=importes)
    if prevoir:
        from src.flows.predict_flow import predict_flow

        resume["previsions"] = predict_flow(recharger=True)
    return resume


if __name__ == "__main__":
    import os

    ingest_flow(telecharger_sources=os.environ.get("DEPOT_SEUL") != "1")
