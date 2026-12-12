"""Étape 16 (bonus) : le notebook livrable sur Databricks (Free Edition, calcul serverless).

    make databricks                                  (= python -m src.cloud.databricks)

1. Unity Catalog : catalogue « fellah360 » (repli sur « workspace », celui de Free Edition, si la création échoue), schéma « hydrotwin »,
   Volume « donnees ».
2. Bronze : les fichiers bruts de data/raw (data.gov.ma, NASA POWER) copiés dans <Volume>/bronze/… ; un fichier déjà
   présent avec la même taille n'est pas renvoyé.
3. Code : src/, params.yaml et reports/mllib/metriques.json importés dans /Users/<vous>/fellah360 (fichiers de
   l'espace de travail), le notebook dans /Users/<vous>/fellah360/notebooks/hydrotwin.
4. Exécution : le notebook lancé une fois sur le calcul serverless (paramètre « volume ») ; suivi jusqu'à la fin,
   lien de l'exécution, notebook exécuté exporté en HTML (reports/databricks/) et, en cas d'échec, l'erreur.

Sur Databricks, le notebook n'utilise pas Kafka (absent de Databricks Free) : le flux est un dossier de fichiers JSON
lu par Spark Structured Streaming. Silver et gold sont recalculés à partir du bronze du Volume ; MLflow est celui de
Databricks.

Connexion (.env, jamais commité) : DATABRICKS_HOST (https://<espace>.cloud.databricks.com) et DATABRICKS_TOKEN
(jeton personnel : Settings → Developer → Access tokens).
Options : --sans-donnees, --sans-code, --sans-lancer, --catalogue NOM.
"""
from __future__ import annotations

import argparse
import base64
import io
import os
import re
import sys
import time
import urllib.parse

from databricks.sdk import WorkspaceClient
from databricks.sdk.errors import DatabricksError, NotFound
from databricks.sdk.service import jobs
from databricks.sdk.service.catalog import VolumeType
from databricks.sdk.service.workspace import ImportFormat, Language

from src.spark.session import RACINE, charger_env

SCHEMA, VOLUME = "hydrotwin", "donnees"
DOSSIERS_BRONZE = ("datagov", "nasa_power", "nasa_power_tensift")      # data/raw/<dossier> → <Volume>/bronze/<dossier>
FICHIERS_CODE = ("params.yaml", "reports/mllib/metriques.json")
NOTEBOOK = RACINE / "notebooks" / "hydrotwin.ipynb"


def client() -> WorkspaceClient:
    charger_env()
    if not os.getenv("DATABRICKS_HOST") or not os.getenv("DATABRICKS_TOKEN"):
        sys.exit("DATABRICKS_HOST et DATABRICKS_TOKEN manquent dans .env (voir .env.example)")
    return WorkspaceClient(host=os.environ["DATABRICKS_HOST"], token=os.environ["DATABRICKS_TOKEN"])


# --- 1. Unity Catalog ---------------------------------------------------------------------------------------------
def preparer_volume(w: WorkspaceClient, catalogue: str) -> str:
    """Crée catalogue, schéma et Volume s'ils manquent ; rend le chemin du Volume (/Volumes/…)."""
    try:
        w.catalogs.get(catalogue)
    except NotFound:
        try:
            w.catalogs.create(catalogue, comment="Fellah360 · HydroTwin")
            print(f"catalogue créé : {catalogue}")
        except DatabricksError as e:          # Free Edition : pas de stockage pour un nouveau catalogue par l'API
            print(f"catalogue « {catalogue} » impossible à créer ({type(e).__name__}) : catalogue « workspace » utilisé")
            catalogue = "workspace"
    try:
        w.schemas.get(f"{catalogue}.{SCHEMA}")
    except NotFound:
        w.schemas.create(SCHEMA, catalogue)
        print(f"schéma créé : {catalogue}.{SCHEMA}")
    try:
        w.volumes.read(f"{catalogue}.{SCHEMA}.{VOLUME}")
    except NotFound:
        w.volumes.create(catalogue, SCHEMA, VOLUME, VolumeType.MANAGED)
        print(f"Volume créé : {catalogue}.{SCHEMA}.{VOLUME}")
    return f"/Volumes/{catalogue}/{SCHEMA}/{VOLUME}"


# --- 2. bronze ----------------------------------------------------------------------------------------------------
def deposer_bronze(w: WorkspaceClient, volume: str) -> None:
    envoyes = gardes = 0
    for dossier in DOSSIERS_BRONZE:
        source = RACINE / "data" / "raw" / dossier
        if not source.is_dir():
            sys.exit(f"{source} absent : make ingest (ou dvc pull) d'abord")
        for f in sorted(p for p in source.rglob("*") if p.is_file() and not p.name.startswith(".")):
            cible = f"{volume}/bronze/{dossier}/{f.relative_to(source).as_posix()}"
            try:
                if w.files.get_metadata(cible).content_length == f.stat().st_size:
                    gardes += 1
                    continue
            except NotFound:
                pass
            with f.open("rb") as contenu:
                w.files.upload(cible, contenu, overwrite=True)
            envoyes += 1
    print(f"bronze : {envoyes} fichier(s) envoyé(s), {gardes} déjà présent(s) → {volume}/bronze")


# --- 3. code et notebook ------------------------------------------------------------------------------------------
def importer_code(w: WorkspaceClient, racine: str) -> str:
    fichiers = [p for p in (RACINE / "src").rglob("*")
                if p.is_file() and "__pycache__" not in p.parts and p.suffix in {".py", ".yaml", ".sql"}]
    fichiers += [RACINE / f for f in FICHIERS_CODE if (RACINE / f).exists()]
    dossiers = {f"{racine}/{p.relative_to(RACINE).parent.as_posix()}".rstrip("/.") for p in fichiers}
    for d in sorted(dossiers | {f"{racine}/notebooks"}):
        w.workspace.mkdirs(d)
    for p in fichiers:
        w.workspace.upload(f"{racine}/{p.relative_to(RACINE).as_posix()}", io.BytesIO(p.read_bytes()),
                           format=ImportFormat.AUTO, overwrite=True)
    chemin_nb = f"{racine}/notebooks/hydrotwin"
    w.workspace.upload(chemin_nb, io.BytesIO(NOTEBOOK.read_bytes()), format=ImportFormat.JUPYTER,
                       language=Language.PYTHON, overwrite=True)
    print(f"code : {len(fichiers)} fichiers et le notebook importés → {racine}")
    return chemin_nb


# --- 4. exécution -------------------------------------------------------------------------------------------------
def lancer(w: WorkspaceClient, chemin_nb: str, volume: str) -> bool:
    attente = w.jobs.submit(
        run_name="fellah360-hydrotwin-notebook",
        tasks=[jobs.SubmitTask(task_key="notebook",
                               notebook_task=jobs.NotebookTask(notebook_path=chemin_nb,
                                                               base_parameters={"volume": volume}))])
    run_id = attente.run_id
    print(f"exécution lancée (serverless) : {w.jobs.get_run(run_id).run_page_url}")
    debut, etat = time.time(), None
    while True:
        run = w.jobs.get_run(run_id)
        nouvel_etat = run.status.state.value if run.status and run.status.state else run.state.life_cycle_state.value
        if nouvel_etat != etat:
            etat = nouvel_etat
            print(f"  {int(time.time() - debut):>5} s · {etat}")
        if etat in {"TERMINATED", "SKIPPED", "INTERNAL_ERROR", "BLOCKED"}:
            break
        time.sleep(15)
    termine = run.status.termination_details if run.status else None
    reussi = bool(termine and termine.code and termine.code.value == "SUCCESS")
    print(f"résultat : {termine.code.value if termine and termine.code else etat}"
          f"{' · ' + termine.message if termine and termine.message and not reussi else ''}")
    exporter(w, run)
    if not reussi:
        for tache in run.tasks or []:
            sortie = w.jobs.get_run_output(tache.run_id)
            if sortie.error:
                print(f"\nerreur : {sortie.error}\n{(sortie.error_trace or '')[-3000:]}")
    return reussi


def anonymiser(html: str, utilisateur: str) -> str:
    """Le nom d'utilisateur Databricks (une adresse e-mail) remplacé par « vous » dans l'export : en clair dans la
    page, et dans le modèle du notebook (__DATABRICKS_NOTEBOOK_MODEL : texte encodé façon URL, puis en base64)."""
    if not utilisateur:
        return html
    html = html.replace(utilisateur, "vous")

    def remplacer(m: re.Match) -> str:
        texte = base64.b64decode(m.group(2)).decode()
        texte = texte.replace(urllib.parse.quote(utilisateur, safe=""), "vous").replace(utilisateur, "vous")
        return m.group(1) + base64.b64encode(texte.encode()).decode() + m.group(3)

    return re.sub(r"(__DATABRICKS_NOTEBOOK_MODEL = ')([^']+)(')", remplacer, html)


def exporter(w: WorkspaceClient, run: jobs.Run) -> None:
    """Le notebook exécuté, avec ses sorties, en HTML : reports/databricks/hydrotwin_databricks.html."""
    for tache in run.tasks or []:
        vues = w.jobs.export_run(tache.run_id, views_to_export=jobs.ViewsToExport.CODE).views or []
        if vues and vues[0].content:
            sortie = RACINE / "reports" / "databricks" / "hydrotwin_databricks.html"
            sortie.parent.mkdir(parents=True, exist_ok=True)
            sortie.write_text(anonymiser(vues[0].content, w.current_user.me().user_name or ""), encoding="utf-8")
            print(f"notebook exécuté (avec ses sorties) : {sortie.relative_to(RACINE)}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--catalogue", default=os.getenv("FELLAH_CATALOGUE", "fellah360"))
    p.add_argument("--sans-donnees", action="store_true", help="ne pas (re)déposer le bronze")
    p.add_argument("--sans-code", action="store_true", help="ne pas réimporter le code et le notebook")
    p.add_argument("--sans-lancer", action="store_true", help="préparer sans exécuter le notebook")
    a = p.parse_args()

    w = client()
    moi = w.current_user.me().user_name
    print(f"espace : {w.config.host} · utilisateur : {moi}")
    volume = preparer_volume(w, a.catalogue)
    if not a.sans_donnees:
        deposer_bronze(w, volume)
    racine = f"/Users/{moi}/fellah360"
    chemin_nb = f"{racine}/notebooks/hydrotwin" if a.sans_code else importer_code(w, racine)
    if not a.sans_lancer:
        sys.exit(0 if lancer(w, chemin_nb, volume) else 1)


if __name__ == "__main__":
    main()
