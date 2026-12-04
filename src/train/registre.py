"""Registre MLflow de M1 (et M0) : le meilleur modèle de chaque outil devient une version, le meilleur de
tous est PROPOSÉ comme champion (les alias sont posés par src/train/promote.py, après la porte de qualité).

Règles (option B de la feuille de route : on garde une version par outil et par cycle) :
- on ne regarde que les exécutions complètes (pas le mode développement) du cycle en cours, la plus récente
  de chaque réglage ;
- meilleur d'un outil = sur la VALIDATION : précision « sèche » ≥ 0,50 d'abord, puis rappel « sèche », puis F1 ;
- la référence « cumul_normale » est inscrite aussi : c'est le repli si aucun modèle ne fait mieux ;
- @champion = la meilleure version qui bat la référence sur la validation (rappel « sèche » et F1 au moins aussi
  bons) ; @challenger = la suivante. Le test ne sert qu'à rendre compte (étiquette objectif_test_atteint).
Les exécutions Orange n'ont pas de modèle MLflow (modèle Orange .pkcls) : elles sont comparées, pas inscrites.

Sorties : reports/metrics/m1_comparaison.csv, reports/metrics/m1_registre.json
Usage   : python -m src.train.registre
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import pandas as pd
import yaml

log = logging.getLogger("registre")
MODELE_M1, MODELE_M0 = "m1_saison", "m0_generateur"
OUTILS_INSCRITS = ["reference", "flaml", "h2o", "ebm"]


def executions(client, experience: str, cycle: int) -> pd.DataFrame:
    exp = client.get_experiment_by_name(experience)
    if exp is None:
        return pd.DataFrame()
    runs = client.search_runs([exp.experiment_id], filter_string=(
        f"tags.etape = 'entrainement' and tags.cycle = '{cycle}' and attributes.status = 'FINISHED'"),
        max_results=1000)
    lignes = []
    for r in runs:
        if r.data.tags.get("mode") == "developpement":
            continue
        lignes.append({"run_id": r.info.run_id, "execution": r.info.run_name, "debut": r.info.start_time,
                       **{f"tag_{k}": v for k, v in r.data.tags.items() if not k.startswith("mlflow.")},
                       **{f"param_{k}": v for k, v in r.data.params.items()}, **r.data.metrics})
    df = pd.DataFrame(lignes)
    if df.empty:
        return df
    return df.sort_values("debut").groupby("execution").tail(1).reset_index(drop=True)


def cle_selection(df: pd.DataFrame) -> pd.DataFrame:
    return df.assign(_ok=df.precision_seche_validation >= 0.5).sort_values(
        ["_ok", "rappel_seche_validation", "f1_macro_validation", "precision_seche_validation"],
        ascending=False).drop(columns="_ok")


def objectif_atteint(r, objectif: dict) -> bool:
    return bool(r.rappel_seche_test >= objectif["rappel_seche_min"]
                and r.precision_seche_test >= objectif["precision_seche_min"])


def inscrire(client, nom: str, r, cycle: int, objectif: dict | None) -> str:
    """Inscrit le modèle d'une exécution (une seule fois) et renvoie le numéro de version."""
    import mlflow

    try:
        client.get_registered_model(nom)
    except Exception:  # noqa: BLE001
        client.create_registered_model(nom, description=f"Fellah360 · {nom} (une version par outil et par cycle)")
    for v in client.search_model_versions(f"name = '{nom}'"):
        if v.run_id == r.run_id:
            return v.version
    mv = mlflow.register_model(f"runs:/{r.run_id}/modele", nom)
    etiquettes = {"outil": r.tag_outil, "execution": r.execution, "cycle": str(cycle),
                  "donnees_dvc": r.get("tag_donnees_dvc", ""),
                  "rappel_seche_validation": f"{r.rappel_seche_validation:.3f}",
                  "rappel_seche_test": f"{r.rappel_seche_test:.3f}",
                  "precision_seche_test": f"{r.precision_seche_test:.3f}"}
    if objectif:
        etiquettes["objectif_test_atteint"] = "oui" if objectif_atteint(r, objectif) else "non"
    for k, v in etiquettes.items():
        client.set_model_version_tag(nom, mv.version, k, v)
    return mv.version


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("mlflow").setLevel(logging.WARNING)
    from mlflow import MlflowClient

    params = yaml.safe_load(Path("params.yaml").read_text())
    conf = params["m1"]
    cycle = conf["entrainement"]["cycle"]
    client = MlflowClient()

    df = executions(client, "m1_saison", cycle)
    if df.empty:
        raise SystemExit("Aucune exécution complète de M1 : lancer d'abord make m1")
    out = Path("reports/metrics")
    out.mkdir(parents=True, exist_ok=True)
    colonnes = ["execution", "tag_outil", "param_meilleur_algorithme", "rappel_seche_validation",
                "precision_seche_validation", "f1_macro_validation", "rappel_seche_test", "precision_seche_test",
                "f1_macro_test", "exactitude_test", "log_loss_test", "duree_entrainement_s", "run_id"]
    cle_selection(df)[[c for c in colonnes if c in df]].round(4).to_csv(out / "m1_comparaison.csv", index=False)

    inscrits = df[(df.tag_outil.isin(OUTILS_INSCRITS)) & (df.get("tag_modele_journalise") == "oui")]
    inscrits = inscrits[(inscrits.tag_outil != "reference") | (inscrits.param_regle == "cumul_normale")]
    meilleurs = cle_selection(inscrits).groupby("tag_outil").head(1)
    versions = {}
    for _, r in meilleurs.iterrows():
        versions[r.tag_outil] = {"version": inscrire(client, MODELE_M1, r, cycle, conf["objectif"]),
                                 "execution": r.execution, "ligne": r}
        log.info("%-10s → %s v%s (%s)", r.tag_outil, MODELE_M1, versions[r.tag_outil]["version"], r.execution)

    ref = versions["reference"]["ligne"]
    candidats = [v for o, v in versions.items() if o != "reference"
                 and v["ligne"].rappel_seche_validation >= ref.rappel_seche_validation
                 and v["ligne"].f1_macro_validation >= ref.f1_macro_validation]
    ordre = cle_selection(pd.DataFrame([v["ligne"] for v in candidats])) if candidats else pd.DataFrame()
    if ordre.empty:
        champion, challenger = versions["reference"], None
        log.warning("Aucun modèle ne bat la référence sur la validation : @champion = la référence")
    else:
        par_exec = {v["execution"]: v for v in versions.values()}
        champion = par_exec[ordre.iloc[0].execution]
        challenger = par_exec[ordre.iloc[1].execution] if len(ordre) > 1 else versions["reference"]
    # les alias @champion / @challenger ne sont posés que par src/train/promote.py (porte de qualité)

    resume = {"cycle": cycle, "versions": {o: {"version": v["version"], "execution": v["execution"]}
                                           for o, v in versions.items()},
              "champion": {"version": champion["version"], "execution": champion["execution"],
                           "objectif_test_atteint": objectif_atteint(champion["ligne"], conf["objectif"])},
              "challenger": ({"version": challenger["version"], "execution": challenger["execution"]}
                             if challenger else None)}

    m0 = executions(client, "m0_generateur", cycle)
    if not m0.empty:
        r = pd.Series(m0.iloc[-1].to_dict())
        v = inscrire(client, MODELE_M0, r, cycle, None)
        client.set_registered_model_alias(MODELE_M0, "champion", v)
        resume["m0"] = {"version": v, "execution": r.execution}

    (out / "m1_registre.json").write_text(json.dumps(resume, indent=2, ensure_ascii=False))
    log.info("@champion = %s v%s (%s) ; objectif atteint en test : %s", MODELE_M1, champion["version"],
             champion["execution"], resume["champion"]["objectif_test_atteint"])


if __name__ == "__main__":
    main()
