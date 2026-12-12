"""Dépôt des fichiers bruts dans la couche bronze du data lake (bucket MinIO « bronze »).

Le bronze est la copie exacte de ce que les sources publient, sans aucune transformation :
  bronze/datagov/<jeu>/<fichier>.xlsx       fichiers data.gov.ma (débits, pluie, barrages)
  bronze/datagov/manifeste.csv              un fichier par ligne : fiche data.gov.ma, URL, sha256…
  bronze/nasa_power/<station>.csv           météo NASA POWER des stations du Souss-Massa
  bronze/nasa_power_tensift/<barrage>.csv   météo NASA POWER des barrages du Tensift
  bronze/sources.csv                        un jeu par ligne : titre, lien vers sa fiche, nombre de fichiers
  bronze/_manifeste.json                    date du dépôt, nombre de fichiers et sha256 de chacun

Les mêmes dossiers locaux (data/raw/…) sont versionnés par DVC (bucket « dvc ») : on retrouve chaque version
du bronze avec `dvc checkout`. Un fichier déjà présent avec le même contenu n'est pas renvoyé ; un fichier
disparu de la source est retiré du bucket.

Usage : python -m src.ingest.bronze [--params params.yaml]
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import logging
import os
from datetime import UTC, datetime
from pathlib import Path

import boto3
import yaml

from src.ingest.datagov import sha256
from src.spark.session import charger_env

log = logging.getLogger("ingest.bronze")


def client_s3():
    charger_env()
    return boto3.client(
        "s3",
        endpoint_url=os.getenv("S3_ENDPOINT", "http://localhost:9000"),
        aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID") or os.getenv("MINIO_ROOT_USER"),
        aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY") or os.getenv("MINIO_ROOT_PASSWORD"),
        region_name="us-east-1",
    )


def cles(s3, bucket: str) -> set[str]:
    """Tout ce qui est déjà dans le bucket."""
    trouvees = set()
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket):
        trouvees |= {o["Key"] for o in page.get("Contents", [])}
    return trouvees


def sources(manifeste: Path) -> list[dict]:
    """Une ligne par jeu data.gov.ma : titre, fiche, nombre de fichiers, dernière modification."""
    jeux: dict[str, dict] = {}
    with manifeste.open(encoding="utf-8") as f:
        for ligne in csv.DictReader(f):
            j = jeux.setdefault(ligne["jeu"], {"jeu": ligne["jeu"], "titre": ligne.get("titre", ""),
                                               "fiche": ligne.get("fiche", ""), "fichiers": 0, "modifie_le": ""})
            j["fichiers"] += 1
            j["modifie_le"] = max(j["modifie_le"], ligne["modifie_le"])
    return sorted(jeux.values(), key=lambda j: j["jeu"])


def deposer(params: dict) -> dict:
    conf = params["bronze"]
    bucket = conf["bucket"]
    s3 = client_s3()
    deja = cles(s3, bucket)
    fichiers: dict[str, dict] = {}
    stats = {"envoyes": 0, "inchanges": 0, "retires": 0}

    for dossier in map(Path, conf["dossiers"]):
        for f in sorted(p for p in dossier.rglob("*") if p.is_file() and not p.name.startswith(".")):
            cle = f"{dossier.name}/{f.relative_to(dossier).as_posix()}"
            empreinte = sha256(f)
            fichiers[cle] = {"taille": f.stat().st_size, "sha256": empreinte}
            tete = s3.head_object(Bucket=bucket, Key=cle) if cle in deja else None
            if tete and tete.get("Metadata", {}).get("sha256") == empreinte:
                stats["inchanges"] += 1
                continue
            s3.upload_file(str(f), bucket, cle, ExtraArgs={"Metadata": {"sha256": empreinte}})
            stats["envoyes"] += 1

    # sources.csv : les fiches data.gov.ma (livrable : « le lien vers la fiche du jeu de données »)
    lignes = sources(Path(params["datagov"]["dossier"]) / "manifeste.csv")
    tampon = io.StringIO()
    w = csv.DictWriter(tampon, fieldnames=["jeu", "titre", "fiche", "fichiers", "modifie_le"])
    w.writeheader()
    w.writerows(lignes)
    s3.put_object(Bucket=bucket, Key="sources.csv", Body=tampon.getvalue().encode("utf-8"))

    # ce qui n'existe plus à la source quitte le bronze (l'ancienne version reste dans DVC)
    gardees = set(fichiers) | {"sources.csv", "_manifeste.json"}
    for cle in sorted(deja - gardees):
        if not cle.startswith("kafka/"):                 # bronze/kafka : écrit par le streaming (étape 5)
            s3.delete_object(Bucket=bucket, Key=cle)
            stats["retires"] += 1

    manifeste = {"depose_le": datetime.now(UTC).isoformat(timespec="seconds"), "fichiers": len(fichiers),
                 "jeux_datagov": lignes, "contenu": fichiers}
    s3.put_object(Bucket=bucket, Key="_manifeste.json",
                  Body=json.dumps(manifeste, ensure_ascii=False, indent=1).encode("utf-8"))
    log.info("bronze : %d fichiers (%s)", len(fichiers), stats)
    return {**stats, "fichiers": len(fichiers)}


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--params", default="params.yaml")
    deposer(yaml.safe_load(Path(ap.parse_args().params).read_text()))


if __name__ == "__main__":
    main()
